"""Committer: persists engine RosterProposal atomically with audit + SSE events."""
from __future__ import annotations
from .dispatch import guard_roster

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import RosterProposal, StationSnapshot

from ..core.audit import append_audit
from ..core.rbac import UserPrincipal
from ..core.sse import emit_event
from ..models.dynamic import (
    Assignment,
    DayStatus,
    Notification,
    Roster,
    RosterSlot,
    RosterVersion,
    UnfilledSlot,
)
from ..models.static import DutyTemplate


def _serialize_roster_state(assignments: List[Dict[str, Any]], unfilled: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"assignments": assignments, "unfilled": unfilled}


async def commit_proposal(
    db: AsyncSession,
    snap: StationSnapshot,
    proposal: RosterProposal,
    *,
    period: str,
    start_date: date,
    end_date: date,
    actor: UserPrincipal,
) -> Roster:
    """Persist a RosterProposal, its slots, assignments, unfilled funnels, and day_status."""
    tpl_res = await db.execute(
        select(DutyTemplate).where(
            (DutyTemplate.station_id == snap.station_id) | (DutyTemplate.station_id.is_(None))
        )
    )
    tpl_by_code = {t.code: t for t in tpl_res.scalars().all()}

    now = datetime.now(timezone.utc)
    roster = Roster(
        station_id=snap.station_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        state="PROPOSED",
        version=1,
        engine_version=proposal.engine_version,
        rule_config_version=proposal.rule_config_version,
        snapshot_hash=proposal.snapshot_hash or snap.snapshot_hash,
        proposal_hash=proposal.hash,
        metrics_json={
            "gini": proposal.metrics.gini,
            "max_consec_nights": proposal.metrics.max_consec_nights,
            "total_slots": proposal.metrics.total_slots,
            "filled_slots": proposal.metrics.filled_slots,
            "unfilled_slots": proposal.metrics.unfilled_slots,
            "total_su": proposal.metrics.total_su,
            "mean_su": proposal.metrics.mean_su,
        },
        conservation_json={
            "delta": proposal.conservation.delta,
            "ok": proposal.conservation.ok,
            "missing": [list(x) for x in proposal.conservation.missing],
            "double": [list(x) for x in proposal.conservation.double],
            "publishable": proposal.publishable,
        },
        created_by=actor.user_id,
        created_at=now,
    )
    db.add(roster)
    await db.flush()

    slot_rows_by_key: Dict[str, RosterSlot] = {}
    for spec in snap.slots:
        tpl = tpl_by_code.get(spec.tpl_code)
        if tpl is None:
            continue
        rs = RosterSlot(
            roster_id=roster.id,
            template_id=tpl.id,
            slot_key=spec.id,
            slot_ix=spec.slot_index,
            during_start=spec.start,
            during_end=spec.end,
            required={
                "tpl_code": spec.tpl_code,
                "criticality": spec.criticality,
                "allowed_ranks": sorted(spec.allowed_ranks),
                "skill_req": sorted(spec.skill_req),
                "is_night": spec.is_night,
                "block_id": spec.block_id,
            },
        )
        db.add(rs)
        slot_rows_by_key[spec.id] = rs
    await db.flush()

    assigned_summaries: List[Dict[str, Any]] = []
    block_assign_map: Dict[tuple[str, str], tuple[int, str]] = {}
    for a in proposal.assignments:
        rs = slot_rows_by_key.get(a.slot_id)
        if rs is None:
            continue
        await guard_roster(db, a.officer_id, a.start, a.end)
        row = Assignment(
            slot_id=rs.id,
            personnel_id=a.officer_id,
            member_role=a.member_role,
            during_start=a.start,
            during_end=a.end,
            dual_charge=a.dual_charge,
            dual_charge_reason=a.dual_charge_reason,
            source=a.source,
            voided=False,
            explain=dict(a.explain),
        )
        db.add(row)
        await db.flush()
        block_assign_map[(a.officer_id, a.block_id)] = (row.id, a.tpl_code)
        assigned_summaries.append(
            {
                "assignment_id": row.id,
                "slot_id": rs.id,
                "slot_key": a.slot_id,
                "personnel_id": a.officer_id,
                "member_role": a.member_role,
                "tpl_code": a.tpl_code,
                "source": a.source,
            }
        )

    unfilled_summaries: List[Dict[str, Any]] = []
    for u in proposal.unfilled:
        rs = slot_rows_by_key.get(u.slot_id)
        if rs is None:
            continue
        existing_u = await db.get(UnfilledSlot, rs.id)
        rc_payload = {
            **dict(u.root_cause),
            "dominant_gate": u.dominant_gate,
            "suggestions": list(u.suggestions),
            "criticality": u.criticality,
            "tpl_code": u.tpl_code,
            "block_id": u.block_id,
            "member_role": u.member_role,
        }
        if existing_u is None:
            db.add(UnfilledSlot(slot_id=rs.id, root_cause=rc_payload))
        unfilled_summaries.append({"slot_id": rs.id, "slot_key": u.slot_id, "tpl_code": u.tpl_code})

    # Upsert day_status conservation buckets for blocks covered by this roster
    blocks_by_id = {b.id: b for b in snap.blocks}
    if blocks_by_id:
        block_starts = [b.start for b in snap.blocks]
        await db.execute(
            delete(DayStatus).where(
                DayStatus.station_id == snap.station_id,
                DayStatus.block_start.in_(block_starts),
            )
        )
        for (oid, bid), bucket in proposal.buckets.items():
            blk = blocks_by_id.get(bid)
            if blk is None:
                continue
            aid, duty_lbl = block_assign_map.get((oid, bid), (None, None))
            status_val = "ACTIVE_DUTY" if bucket == "ACTIVE" else (
                "POST_NIGHT_REST" if bucket == "REST" else (
                    "ABSENT" if bucket == "ABSENT" else (
                        "W_OFF" if bucket == "LEAVE_WOFF" else (
                            "SPL_DUTY" if bucket == "AWAY" else "AVAILABLE"
                        )
                    )
                )
            )
            db.add(
                DayStatus(
                    station_id=snap.station_id,
                    personnel_id=oid,
                    block_start=blk.start,
                    bucket=bucket,
                    status=status_val,
                    duty_label=duty_lbl,
                    assignment_id=aid,
                )
            )

    # Save version 1 snapshot
    db.add(
        RosterVersion(
            roster_id=roster.id,
            version=1,
            snapshot_json=_serialize_roster_state(assigned_summaries, unfilled_summaries),
            actor=actor.user_id,
            acting_for=actor.acting_for,
            note="Initial engine proposal",
            at=now,
        )
    )

    if unfilled_summaries:
        db.add(
            Notification(
                to_role="SHO",
                station_id=snap.station_id,
                kind="SHORTAGE",
                payload={
                    "roster_id": roster.id,
                    "unfilled_count": len(unfilled_summaries),
                    "slots": unfilled_summaries[:10],
                },
                created_at=now,
            )
        )

    await append_audit(
        db,
        action="ROSTER_GENERATE",
        entity="roster",
        entity_id=str(roster.id),
        actor=actor.user_id,
        actor_role=actor.role,
        acting_for=actor.acting_for,
        station_id=snap.station_id,
        after={
            "proposal_hash": proposal.hash,
            "snapshot_hash": roster.snapshot_hash,
            "filled": proposal.metrics.filled_slots,
            "unfilled": proposal.metrics.unfilled_slots,
            "delta": proposal.conservation.delta,
        },
        ip=actor.ip,
    )
    await db.commit()
    await db.refresh(roster)

    if unfilled_summaries:
        await emit_event(
            "shortage",
            {"roster_id": roster.id, "unfilled_count": len(unfilled_summaries)},
            station_id=snap.station_id,
            db=db,
        )
    await emit_event(
        "board.delta",
        {"station_id": snap.station_id, "roster_id": roster.id, "delta": proposal.conservation.delta},
        station_id=snap.station_id,
        db=db,
    )
    return roster
