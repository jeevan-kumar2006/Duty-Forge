"""Committer: persists engine RosterProposal atomically with audit + SSE events."""
from __future__ import annotations
from .dispatch import guard_roster

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import RosterProposal, StationSnapshot

from ..core.audit import append_audit
from ..core.rbac import UserPrincipal
from ..core.sse import emit_event
from ..models.dynamic import (
    Assignment,
    DayStatus,
    Notification,
    OfficerGenerationSummary,
    Roster,
    RosterGenerationRun,
    RosterSlot,
    RosterSlotEvaluation,
    RosterVersion,
    UnfilledSlot,
)
from ..core.security import decrypt_pii
from ..models.static import DutyTemplate, Personnel
from ..models.auth import AppUser
from .sms_service import enqueue_sms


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
    generation_options: Optional[Dict[str, Any]] = None,
    pool_snapshot: Optional[Dict[str, Any]] = None,
    fairness_preset: str = "BALANCED",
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

    # Validate slot key uniqueness BEFORE writing any slots
    seen_keys: set[str] = set()
    for spec in snap.slots:
        if spec.id in seen_keys:
            raise ValueError(f"Duplicate slot_key '{spec.id}' in roster proposal for station {snap.station_id}")
        seen_keys.add(spec.id)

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
                "requirement_id": spec.requirement_id,
                "location": spec.location,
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
        unfilled_summaries.append(
            {
                "slot_id": rs.id,
                "slot_key": u.slot_id,
                "tpl_code": u.tpl_code,
                "criticality": u.criticality,
            }
        )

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

    # Persist Generation Studio Run metadata + Per-Officer × Per-Slot Evaluations + Officer Weekly Summaries
    db.add(
        RosterGenerationRun(
            roster_id=roster.id,
            fairness_preset=fairness_preset or "BALANCED",
            options_json=dict(generation_options or {}),
            pool_snapshot_json=dict(pool_snapshot or {}),
            created_by=actor.user_id,
            created_at=now,
        )
    )

    if proposal.evaluations:
        eval_rows: List[RosterSlotEvaluation] = []
        stats: Dict[str, Dict[str, Any]] = {
            o.id: {
                "assigned": 0,
                "recommended": 0,
                "excluded": 0,
                "su": 0.0,
                "nights": 0,
                "status_reasons": set(),
            }
            for o in snap.officers
        }
        for a in proposal.assignments:
            st_row = stats.get(a.officer_id)
            if st_row is not None:
                st_row["su"] += float(a.strain_su or 0.0)
                if a.is_night:
                    st_row["nights"] += 1

        eval_dicts: List[Dict[str, Any]] = []
        for ev in proposal.evaluations:
            rs = slot_rows_by_key.get(ev.slot_id)
            if rs is None:
                continue
            eval_dicts.append(
                {
                    "roster_id": roster.id,
                    "slot_id": rs.id,
                    "slot_key": ev.slot_id,
                    "personnel_id": ev.officer_id,
                    "member_role": ev.member_role,
                    "verdict": ev.verdict,
                    "rank_position": ev.rank_position,
                    "total_score": Decimal(str(round(ev.total_score, 4))) if ev.total_score is not None else None,
                    "primary_reason_en": ev.primary_reason_en,
                    "primary_reason_kn": ev.primary_reason_kn,
                    "failed_hard_gates": [dict(g) for g in ev.failed_hard_gates],
                    "soft_warnings": [dict(g) for g in ev.soft_warnings],
                    "score_factors": dict(ev.score_factors),
                }
            )
            st_row = stats.get(ev.officer_id)
            if st_row is not None:
                if ev.verdict == "SELECTED":
                    st_row["assigned"] += 1
                elif ev.verdict == "RECOMMENDED":
                    st_row["recommended"] += 1
                elif ev.verdict == "EXCLUDED":
                    st_row["excluded"] += 1
                    for g in ev.failed_hard_gates:
                        if g.get("gate") == "G1":
                            st_row["status_reasons"].add(str(g.get("detail", "Unavailable")))

        if eval_dicts:
            await db.execute(insert(RosterSlotEvaluation), eval_dicts)

        for o in snap.officers:
            sr = stats[o.id]
            if sr["assigned"] > 0:
                avail_st = "ASSIGNED" if not sr["status_reasons"] else "PARTIAL_AVAILABILITY"
                s_en = f"Assigned {sr['assigned']} shift(s) ({sr['su']:.1f} load, {sr['nights']} night); backup for {sr['recommended']} other slot(s)."
                s_kn = f"{sr['assigned']} ಪಾಳಿಗಳಿಗೆ ನಿಯೋಜಿಸಲಾಗಿದೆ ({sr['su']:.1f} ಕಾರ್ಯಭಾರ, {sr['nights']} ರಾತ್ರಿ); {sr['recommended']} ಪಾಳಿಗಳಿಗೆ ಬದಲಿ."
            elif sr["status_reasons"]:
                top_r = sorted(sr["status_reasons"])[0]
                avail_st = "UNAVAILABLE"
                s_en = f"0 shifts assigned — unavailable during this window ({top_r})."
                s_kn = f"0 ಪಾಳಿಗಳು — ಈ ಅವಧಿಯಲ್ಲಿ ಲಭ್ಯವಿಲ್ಲ ({top_r})."
            else:
                avail_st = "RESERVE"
                s_en = f"0 shifts assigned — kept in reserve (recommended backup on {sr['recommended']} slot(s))."
                s_kn = f"0 ಪಾಳಿಗಳು — ಮೀಸಲು ಪಟ್ಟಿಯಲ್ಲಿ ಇರಿಸಲಾಗಿದೆ ({sr['recommended']} ಪಾಳಿಗಳಿಗೆ ಬದಲಿ)."

            db.add(
                OfficerGenerationSummary(
                    roster_id=roster.id,
                    personnel_id=o.id,
                    availability_status=avail_st,
                    assigned_count=sr["assigned"],
                    recommended_count=sr["recommended"],
                    excluded_count=sr["excluded"],
                    scheduled_su=Decimal(str(round(sr["su"], 2))),
                    scheduled_nights=sr["nights"],
                    summary_en=s_en,
                    summary_kn=s_kn,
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
        critical_unfilled = [
            u for u in unfilled_summaries if u.get("criticality") in {"CRITICAL_HANDOVER", "STATUTORY"}
        ]
        if critical_unfilled:
            sho_p = (
                await db.execute(
                    select(Personnel).join(AppUser, AppUser.personnel_id == Personnel.id).where(
                        Personnel.station_id == snap.station_id,
                        AppUser.role == "SHO", AppUser.disabled.is_(False),
                        Personnel.active.is_(True),
                    ).limit(1)
                )
            ).scalars().first()
            if sho_p and sho_p.phone_enc:
                try:
                    sho_phone = decrypt_pii(sho_p.phone_enc)
                except Exception:
                    sho_phone = None
                await enqueue_sms(
                    db,
                    idempotency_key=f"shortage:{roster.id}:v{roster.version}",
                    phone_raw=sho_phone,
                    template_code="CRITICAL_SHORTAGE",
                    require_allowlist=True,
                    personnel_id=sho_p.id,
                    station_id=snap.station_id,
                    ref_entity="roster",
                    ref_id=str(roster.id),
                    params={"count": len(critical_unfilled), "station": snap.station_name or f"Station {snap.station_id}"},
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
