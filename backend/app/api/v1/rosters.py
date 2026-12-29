"""Rosters: generate, get, override (hard-gate block vs soft force), candidates, submit/approve/publish, history, explain."""
from __future__ import annotations
from ...services.dispatch import guard_roster

import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import (
    RuleConfig,
    generate as engine_generate,
    replacements as engine_replacements,
    validate_override,
)

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.rbac import (
    Role,
    UserPrincipal,
    allowed_station_ids,
    assert_station_scope,
    get_current_user,
    require_roles,
)
from ...core.sse import emit_event
from ...models.dynamic import (
    Approval,
    Assignment,
    DriftFlag,
    Notification,
    Override,
    Roster,
    RosterSlot,
    RosterVersion,
    UnfilledSlot,
)
from ...models.static import DutyTemplate, Personnel, Station
from ...schemas.roster import (
    RosterGenerateRequest,
    RosterOverrideRequest,
    RosterTransitionRequest,
)
from ...services.committer import commit_proposal
from ...services.forensics import embed_reason_local
from ...services.ledger_service import complete_assignment_workload
from ...services.snapshot_builder import build_station_snapshot

router = APIRouter(tags=["rosters"])


@router.get("/rosters")
async def list_rosters(
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Roster).order_by(Roster.id.desc())
    allowed = allowed_station_ids(user)
    if station_id is not None:
        assert_station_scope(user, station_id)
        q = q.where(Roster.station_id == station_id)
    elif allowed is not None:
        if not allowed:
            return []
        q = q.where(Roster.station_id.in_(allowed))
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id": r.id,
            "station_id": r.station_id,
            "period": r.period,
            "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat(),
            "state": r.state,
            "version": r.version,
            "engine_version": r.engine_version,
            "proposal_hash": r.proposal_hash,
            "metrics": r.metrics_json,
            "conservation": r.conservation_json,
            "published_at": r.published_at.isoformat() if r.published_at else None,
        }
        for r in rows
    ]


def _compute_period_end(start_d: date, period: str) -> date:
    if period == "DAILY":
        return start_d
    if period == "MONTHLY":
        last_day = calendar.monthrange(start_d.year, start_d.month)[1]
        if start_d.day == 1:
            return date(start_d.year, start_d.month, last_day)
        next_y = start_d.year + (1 if start_d.month == 12 else 0)
        next_m = 1 if start_d.month == 12 else start_d.month + 1
        next_last = calendar.monthrange(next_y, next_m)[1]
        return date(next_y, next_m, min(start_d.day, next_last)) - timedelta(days=1)
    return start_d + timedelta(days=6)


@router.post("/rosters/generate", status_code=201)
async def generate_roster(
    body: RosterGenerateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    end_d = body.end_date if body.end_date is not None else _compute_period_end(body.start_date, body.period)
    if end_d < body.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")

    snap = await build_station_snapshot(
        db,
        body.station_id,
        body.start_date,
        end_d,
        holidays=body.holidays,
    )
    if not snap.slots:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "EMPTY_REQUIREMENTS",
                "action": "ADD_REQUIREMENTS",
                "message": f"No active duty requirements found for {body.start_date.isoformat()} to {end_d.isoformat()}. Add requirements before generating a roster.",
            },
        )
    proposal = engine_generate(snap)
    roster = await commit_proposal(
        db,
        snap,
        proposal,
        period=body.period,
        start_date=body.start_date,
        end_date=end_d,
        actor=user,
    )
    return await get_roster(roster.id, user=user, db=db)


@router.get("/rosters/{roster_id}")
async def get_roster(
    roster_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)

    slots = (
        await db.execute(
            select(RosterSlot).where(RosterSlot.roster_id == roster_id).order_by(RosterSlot.during_start, RosterSlot.id)
        )
    ).scalars().all()
    slot_ids = [s.id for s in slots]
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    p_map = {
        p.id: p
        for p in (await db.execute(select(Personnel).where(Personnel.station_id == roster.station_id))).scalars().all()
    }

    assigns = (
        await db.execute(
            select(Assignment).where(Assignment.slot_id.in_(slot_ids), Assignment.voided.is_(False))
        )
    ).scalars().all() if slot_ids else []
    unfilled_rows = (
        await db.execute(select(UnfilledSlot).where(UnfilledSlot.slot_id.in_(slot_ids)))
    ).scalars().all() if slot_ids else []
    unfilled_map = {u.slot_id: u.root_cause for u in unfilled_rows}
    open_drifts = len(
        (
            await db.execute(
                select(DriftFlag.id).where(DriftFlag.station_id == roster.station_id, DriftFlag.resolved_by.is_(None))
            )
        ).scalars().all()
    )
    station_obj = await db.get(Station, roster.station_id)
    versions = (
        await db.execute(select(RosterVersion).where(RosterVersion.roster_id == roster_id).order_by(RosterVersion.version.desc()))
    ).scalars().all()
    approvals = (
        await db.execute(select(Approval).where(Approval.roster_id == roster_id).order_by(Approval.at.desc()))
    ).scalars().all()
    history_items = [
        {
            "version": v.version,
            "at": v.at.isoformat() if v.at else None,
            "actor": v.actor or "system",
            "acting_for": v.acting_for,
            "action": (v.snapshot_json or {}).get("action", "GENERATE"),
            "reason_code": (v.snapshot_json or {}).get("reason_code"),
            "reason_text": v.note,
            "summary": v.note or f"Roster version v{v.version}",
        }
        for v in versions
    ]
    for ap in approvals:
        history_items.append(
            {
                "version": roster.version,
                "at": ap.at.isoformat() if ap.at else None,
                "actor": ap.actor or "system",
                "acting_for": ap.acting_for,
                "action": f"{ap.from_state} -> {ap.to_state}",
                "reason_text": ap.note,
                "summary": ap.note or f"Transitioned {ap.from_state} -> {ap.to_state}",
            }
        )
    history_items.sort(key=lambda x: x.get("at") or "", reverse=True)

    assigns_by_slot: Dict[int, List[Dict[str, Any]]] = {}
    for a in assigns:
        p = p_map.get(a.personnel_id)
        assigns_by_slot.setdefault(a.slot_id, []).append(
            {
                "id": a.id,
                "slot_id": a.slot_id,
                "personnel_id": a.personnel_id,
                "label": p.label if p else a.personnel_id,
                "name_en": p.name_en if p else a.personnel_id,
                "name_kn": p.name_kn if p else None,
                "belt_no": p.belt_no if p else "",
                "rank": p.rank if p else "",
                "gender": p.gender if p else "",
                "cadre": p.cadre if p else "",
                "is_auxiliary": bool(p.is_auxiliary) if p else False,
                "member_role": a.member_role,
                "during_start": a.during_start.isoformat() if a.during_start else None,
                "during_end": a.during_end.isoformat() if a.during_end else None,
                "dual_charge": a.dual_charge,
                "source": a.source,
                "explain": a.explain,
            }
        )

    slot_items = []
    for s in slots:
        tpl = tpl_map.get(s.template_id)
        slot_items.append(
            {
                "id": s.id,
                "slot_key": s.slot_key,
                "slot_ix": s.slot_ix,
                "tpl_code": tpl.code if tpl else "",
                "tpl_name_en": tpl.name_en if tpl else "",
                "tpl_name_kn": tpl.name_kn if tpl else None,
                "category": tpl.category if tpl else "STATION",
                "criticality": tpl.criticality if tpl else "GENERAL",
                "is_night": bool(tpl.is_night) if tpl else False,
                "strain_su": float(tpl.strain_su) if tpl else 1.0,
                "during_start": s.during_start.isoformat(),
                "during_end": s.during_end.isoformat(),
                "required": s.required,
                "assignments": assigns_by_slot.get(s.id, []),
                "unfilled": unfilled_map.get(s.id),
            }
        )

    return {
        "id": roster.id,
        "station_id": roster.station_id,
        "station_name": station_obj.name_en if station_obj else None,
        "period": roster.period,
        "start_date": roster.start_date.isoformat(),
        "end_date": roster.end_date.isoformat(),
        "state": roster.state,
        "version": roster.version,
        "engine_version": roster.engine_version,
        "rule_config_version": roster.rule_config_version,
        "snapshot_hash": roster.snapshot_hash,
        "proposal_hash": roster.proposal_hash,
        "metrics": roster.metrics_json,
        "conservation": roster.conservation_json,
        "open_drifts": open_drifts,
        "published_at": roster.published_at.isoformat() if roster.published_at else None,
        "slots": slot_items,
        "history": history_items,
    }


@router.patch("/rosters/{roster_id}/assignments")
async def override_assignment(
    roster_id: int,
    body: RosterOverrideRequest,
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI)),
    db: AsyncSession = Depends(get_db),
):
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    if roster.state in {"PUBLISHED", "SUPERSEDED"}:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot modify a {roster.state} roster in-place. Create a new revision via /revise first.",
        )
    if if_match is not None:
        clean_ver = if_match.strip().strip('"').removeprefix("W/")
        if clean_ver.isdigit() and int(clean_ver) != roster.version:
            raise HTTPException(
                status_code=412,
                detail=f"Version conflict: expected If-Match={roster.version}, got {clean_ver}",
            )

    st = await db.get(Station, roster.station_id)
    cfg = RuleConfig.from_dict(st.rule_config_json if st else {}, version=(st.rule_config_version if st else 1))
    if len(body.reason_text.strip()) < cfg.override_reason_min_chars:
        raise HTTPException(
            status_code=400,
            detail=f"reason_text must be at least {cfg.override_reason_min_chars} characters",
        )
    if body.reason_code not in cfg.reason_codes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid reason_code '{body.reason_code}'. Allowed: {list(cfg.reason_codes)}",
        )

    slot = await db.get(RosterSlot, body.slot_id)
    if slot is None or slot.roster_id != roster_id:
        raise HTTPException(status_code=404, detail="Roster slot not found")

    tpl = await db.get(DutyTemplate, slot.template_id)
    snap = await build_station_snapshot(db, roster.station_id, roster.start_date, roster.end_date)
    spec = next((s for s in snap.slots if s.id == slot.slot_key), None)
    off_map = {o.id: o for o in snap.officers}

    gates_violated: List[str] = []
    burden_added = Decimal("0.00")
    burden_removed = Decimal("0.00")

    if body.added_personnel and spec is not None:
        cand = off_map.get(body.added_personnel)
        if cand is None:
            raise HTTPException(status_code=404, detail="Candidate officer not found in station")
        # Build existing effective assignments (only PUBLISHED rosters or current editable roster)
        existing_rows = (
            await db.execute(
                select(Assignment, RosterSlot)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .join(Roster, Roster.id == RosterSlot.roster_id)
                .where(
                    Assignment.personnel_id == cand.id,
                    Assignment.voided.is_(False),
                    Assignment.slot_id != slot.id,
                    (Roster.state == "PUBLISHED") | (Roster.id == roster.id),
                )
            )
        ).all()
        from engine import Assign as EngineAssign

        existing_eng = [
            EngineAssign(
                slot_id=rs.slot_key,
                officer_id=a.personnel_id,
                block_id=(rs.required or {}).get("block_id", ""),
                start=a.during_start.replace(tzinfo=timezone.utc) if a.during_start.tzinfo is None else a.during_start,
                end=a.during_end.replace(tzinfo=timezone.utc) if a.during_end.tzinfo is None else a.during_end,
                tpl_code=(rs.required or {}).get("tpl_code", ""),
            )
            for a, rs in existing_rows
        ]
        validation = validate_override(
            cand,
            spec,
            cfg,
            existing_assignments=existing_eng,
        )
        burden_added = Decimal(str(round(validation.burden_su_added, 2)))
        if validation.hard_violations and not body.dual_charge:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "HARD_GATE_BLOCKED",
                    "message": "Hard gates cannot be forced",
                    "hard_violations": [
                        {"gate": g.gate, "reason": g.reason, "severity": g.severity}
                        for g in validation.hard_violations
                    ],
                },
            )
        if validation.soft_violations:
            gates_violated = [g.gate for g in validation.soft_violations]
            if not body.force_soft and body.action != "FORCE_SOFT":
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": "SOFT_GATE_CONFIRM_REQUIRED",
                        "forceable": True,
                        "soft_violations": [
                            {"gate": g.gate, "reason": g.reason, "severity": g.severity}
                            for g in validation.soft_violations
                        ],
                    },
                )

    preserved_member_role = "SOLO"
    if body.removed_personnel:
        old_asns = (
            await db.execute(
                select(Assignment).where(
                    Assignment.slot_id == slot.id,
                    Assignment.personnel_id == body.removed_personnel,
                    Assignment.voided.is_(False),
                )
            )
        ).scalars().all()
        for oa in old_asns:
            preserved_member_role = oa.member_role or "SOLO"
            oa.voided = True
        if tpl:
            burden_removed = Decimal(str(round(float(tpl.strain_su) * (1.25 if tpl.is_night else 1.0), 2)))

    if body.added_personnel:
        await guard_roster(db, body.added_personnel, slot.during_start, slot.during_end)
        new_assign = Assignment(
            slot_id=slot.id,
            personnel_id=body.added_personnel,
            member_role=preserved_member_role,
            during_start=slot.during_start,
            during_end=slot.during_end,
            dual_charge=body.dual_charge,
            dual_charge_reason=body.dual_charge_reason if body.dual_charge else None,
            source="OVERRIDE",
            voided=False,
            explain={
                "v": 1,
                "source": "OVERRIDE",
                "reason_code": body.reason_code,
                "reason_text": body.reason_text,
                "gates_violated": gates_violated,
                "actor": user.username,
                "acting_for": user.acting_for,
            },
        )
        db.add(new_assign)
        # Clear unfilled flag if slot now covered
        uf = await db.get(UnfilledSlot, slot.id)
        if uf:
            await db.delete(uf)

    # Bump roster version & persist override record with local embedding vector
    roster.version = int(roster.version) + 1
    ov = Override(
        roster_id=roster.id,
        station_id=roster.station_id,
        roster_version=roster.version,
        action=body.action,
        slot_id=slot.id,
        removed_personnel=body.removed_personnel,
        added_personnel=body.added_personnel,
        actor=user.user_id,
        acting_for=user.acting_for,
        reason_code=body.reason_code,
        reason_text=body.reason_text.strip(),
        burden_su_added=burden_added,
        burden_su_removed=burden_removed,
        gates_violated=gates_violated,
        reason_vec=embed_reason_local(body.reason_text),
        at=datetime.now(timezone.utc),
    )
    db.add(ov)
    db.add(
        RosterVersion(
            roster_id=roster.id,
            version=roster.version,
            snapshot_json={
                "action": body.action,
                "slot_id": slot.id,
                "removed": body.removed_personnel,
                "added": body.added_personnel,
                "reason_code": body.reason_code,
                "gates_violated": gates_violated,
            },
            actor=user.user_id,
            acting_for=user.acting_for,
            note=body.reason_text,
            at=datetime.now(timezone.utc),
        )
    )
    approval_invalidated = False
    if roster.state == "APPROVED":
        roster.state = "PROPOSED"
        approval_invalidated = True
        db.add(
            Approval(
                roster_id=roster.id,
                from_state="APPROVED",
                to_state="PROPOSED",
                actor=user.user_id,
                acting_for=user.acting_for,
                at=datetime.now(timezone.utc),
                note=f"Approval invalidated by material assignment edit [{body.reason_code}]",
            )
        )
    if body.added_personnel:
        db.add(
            Notification(
                to_personnel=body.added_personnel,
                station_id=roster.station_id,
                kind="DUTY_CHANGED",
                payload={"roster_id": roster.id, "slot_key": slot.slot_key, "action": body.action},
            )
        )
    if body.removed_personnel and body.removed_personnel != body.added_personnel:
        db.add(
            Notification(
                to_personnel=body.removed_personnel,
                station_id=roster.station_id,
                kind="DUTY_CHANGED",
                payload={"roster_id": roster.id, "slot_key": slot.slot_key, "action": "REMOVED"},
            )
        )
    await append_audit(
        db,
        action=f"ROSTER_OVERRIDE_{body.action}",
        entity="roster",
        entity_id=str(roster.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=roster.station_id,
        after={
            "version": roster.version,
            "state": roster.state,
            "approval_invalidated": approval_invalidated,
            "slot_id": slot.id,
            "removed": body.removed_personnel,
            "added": body.added_personnel,
            "gates_violated": gates_violated,
        },
        reason=f"[{body.reason_code}] {body.reason_text}",
        ip=user.ip,
    )
    await db.commit()
    await emit_event(
        "assignment.changed",
        {"roster_id": roster.id, "slot_id": slot.id, "version": roster.version, "state": roster.state},
        station_id=roster.station_id,
        db=db,
    )
    if approval_invalidated:
        await emit_event(
            "approval.pending",
            {"roster_id": roster.id, "station_id": roster.station_id, "reason": "approval_invalidated"},
            station_id=roster.station_id,
            db=db,
        )
    return {
        "ok": True,
        "roster_id": roster.id,
        "state": roster.state,
        "approval_invalidated": approval_invalidated,
        "version": roster.version,
        "override_id": ov.id,
        "gates_violated": gates_violated,
    }


@router.get("/slots/{slot_id}/candidates")
async def get_slot_candidates(
    slot_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    slot = await db.get(RosterSlot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Slot not found")
    roster = await db.get(Roster, slot.roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)

    snap = await build_station_snapshot(db, roster.station_id, roster.start_date, roster.end_date)
    proposal = engine_generate(snap)
    cands = engine_replacements(snap, proposal, slot.slot_key)
    p_map = {p.id: p for p in (await db.execute(select(Personnel).where(Personnel.station_id == roster.station_id))).scalars().all()}
    off_map = {o.id: o for o in snap.officers}

    # Check actual effective DB assignments overlapping this slot (only PUBLISHED rosters or this roster)
    busy_pids = set(
        (
            await db.execute(
                select(Assignment.personnel_id)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .join(Roster, Roster.id == RosterSlot.roster_id)
                .where(
                    Assignment.voided.is_(False),
                    Assignment.slot_id != slot.id,
                    (Roster.state == "PUBLISHED") | (Roster.id == roster.id),
                    Assignment.during_start < slot.during_end,
                    Assignment.during_end > slot.during_start,
                )
            )
        ).scalars().all()
    )

    enriched = []
    for c in cands:
        oid = c.get("officer_id") or c.get("personnel_id") or c.get("id")
        p = p_map.get(oid)
        off = off_map.get(oid)
        hard_v = list(c.get("hard_violations") or [])
        if oid in busy_pids:
            hard_v.append("G8: already assigned to an overlapping duty")
        soft_v = list(c.get("soft_violations") or [])
        is_elig = bool(c.get("eligible", True)) and len(hard_v) == 0
        enriched.append(
            {
                **c,
                "officer_id": oid,
                "personnel_id": oid,
                "label": p.label if p else c.get("label", oid),
                "name_en": p.name_en if p else c.get("name_en", ""),
                "name_kn": p.name_kn if p else None,
                "rank": p.rank if p else c.get("rank", "PC"),
                "su_28d": float(off.history.su_28d) if off else float(c.get("su_28d", 0.0)),
                "nights_28d": int(off.history.nights_28d) if off else int(c.get("nights_28d", 0)),
                "eligible": is_elig,
                "hard_gate_failed": c.get("hard_gate_failed") or (hard_v[0] if hard_v else None),
                "soft_rule_warning": c.get("soft_rule_warning") or (soft_v[0] if soft_v else None),
            }
        )
    # Sort eligible candidates first, then by descending score
    enriched.sort(key=lambda x: (not x["eligible"], -float(x.get("score") or 0.0)))
    return {"slot_id": slot_id, "slot_key": slot.slot_key, "candidates": enriched}


ALLOWED_ROSTER_TRANSITIONS: Dict[str, set[str]] = {
    "DRAFT": {"PROPOSED"},
    "PROPOSED": {"APPROVED"},
    "APPROVED": {"PUBLISHED"},
}


async def _transition_roster(
    db: AsyncSession,
    roster_id: int,
    target_state: str,
    user: UserPrincipal,
    note: Optional[str] = None,
    if_match: Optional[str] = None,
) -> Dict[str, Any]:
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)

    if if_match is not None:
        clean_ver = if_match.strip().strip('"').removeprefix("W/")
        if clean_ver.isdigit() and int(clean_ver) != roster.version:
            raise HTTPException(
                status_code=412,
                detail=f"Version conflict: expected If-Match={roster.version}, got {clean_ver}",
            )

    allowed_targets = ALLOWED_ROSTER_TRANSITIONS.get(roster.state, set())
    if target_state not in allowed_targets:
        raise HTTPException(
            status_code=409,
            detail=f"Invalid transition {roster.state} -> {target_state}. Allowed from {roster.state}: {sorted(allowed_targets)}",
        )

    # Publish guard (mirrors PG trg_guard_roster_publish)
    if target_state == "PUBLISHED":
        open_drifts = (
            await db.execute(
                select(DriftFlag).where(DriftFlag.station_id == roster.station_id, DriftFlag.resolved_by.is_(None))
            )
        ).scalars().all()
        if open_drifts:
            codes = [d.code or d.kind for d in open_drifts]
            raise HTTPException(
                status_code=409,
                detail=f"Cannot publish roster: {len(open_drifts)} unresolved drift flag(s): {codes}",
            )
        delta_val = int((roster.conservation_json or {}).get("delta", 0))
        if delta_val != 0:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot publish roster: conservation delta={delta_val} (must be 0)",
            )

    prev_state = roster.state
    now = datetime.now(timezone.utc)
    superseded_ids: List[int] = []
    partially_superseded_ids: List[int] = []
    if target_state == "PUBLISHED":
        # Handle prior PUBLISHED rosters overlapping this station/window without wiping unaffected duties
        prior_published = (
            await db.execute(
                select(Roster).where(
                    Roster.station_id == roster.station_id,
                    Roster.id != roster.id,
                    Roster.state == "PUBLISHED",
                    Roster.start_date <= roster.end_date,
                    Roster.end_date >= roster.start_date,
                )
            )
        ).scalars().all()
        from ...services.availability import ist_day_bounds_utc

        win_start_utc, _ = ist_day_bounds_utc(roster.start_date)
        _, win_end_utc = ist_day_bounds_utc(roster.end_date)

        for prev_r in prior_published:
            fully_covered = roster.start_date <= prev_r.start_date and roster.end_date >= prev_r.end_date
            if fully_covered:
                prev_r.state = "SUPERSEDED"
                superseded_ids.append(prev_r.id)
                db.add(
                    Approval(
                        roster_id=prev_r.id,
                        from_state="PUBLISHED",
                        to_state="SUPERSEDED",
                        actor=user.user_id,
                        acting_for=user.acting_for,
                        at=now,
                        note=f"Superseded by roster #{roster.id} v{roster.version}",
                    )
                )
            else:
                # Partial overlap (e.g., daily roster published inside a weekly/monthly roster):
                # void ONLY assignments whose shift starts inside the new roster's date window.
                prev_asns = (
                    await db.execute(
                        select(Assignment)
                        .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                        .where(
                            RosterSlot.roster_id == prev_r.id,
                            Assignment.voided.is_(False),
                            Assignment.during_start >= win_start_utc,
                            Assignment.during_start < win_end_utc,
                        )
                    )
                ).scalars().all()
                for pa in prev_asns:
                    pa.voided = True
                    pa.duty_status = "VOIDED"
                partially_superseded_ids.append(prev_r.id)
                db.add(
                    RosterVersion(
                        roster_id=prev_r.id,
                        version=int(prev_r.version),
                        snapshot_json={
                            "action": "PARTIAL_SUPERSEDE",
                            "by_roster_id": roster.id,
                            "window": [roster.start_date.isoformat(), roster.end_date.isoformat()],
                            "voided_assignments": len(prev_asns),
                        },
                        actor=user.user_id,
                        acting_for=user.acting_for,
                        note=f"Dates {roster.start_date}..{roster.end_date} superseded by roster #{roster.id}; unaffected duties preserved.",
                        at=now,
                    )
                )
        roster.published_at = now
        # Notify all officers assigned on the newly published roster
        pub_asns = (
            await db.execute(
                select(Assignment.personnel_id)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .where(RosterSlot.roster_id == roster.id, Assignment.voided.is_(False))
            )
        ).scalars().all()
        for pid in set(pub_asns):
            db.add(
                Notification(
                    to_personnel=pid,
                    station_id=roster.station_id,
                    kind="ROSTER_PUBLISHED",
                    payload={
                        "roster_id": roster.id,
                        "period": roster.period,
                        "start_date": roster.start_date.isoformat(),
                        "end_date": roster.end_date.isoformat(),
                    },
                    created_at=now,
                )
            )

    roster.state = target_state
    roster.version = int(roster.version) + 1
    db.add(
        Approval(
            roster_id=roster.id,
            from_state=prev_state,
            to_state=target_state,
            actor=user.user_id,
            acting_for=user.acting_for,
            at=now,
            note=note,
        )
    )
    await append_audit(
        db,
        action=f"ROSTER_{target_state}",
        entity="roster",
        entity_id=str(roster.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=roster.station_id,
        before={"state": prev_state},
        after={"state": target_state, "version": roster.version, "superseded_ids": superseded_ids},
        reason=note,
        ip=user.ip,
    )
    await db.commit()
    if target_state == "PUBLISHED":
        await emit_event(
            "roster.published",
            {"roster_id": roster.id, "station_id": roster.station_id, "version": roster.version},
            station_id=roster.station_id,
            db=db,
        )
    elif target_state == "PROPOSED":
        await emit_event(
            "approval.pending",
            {"roster_id": roster.id, "station_id": roster.station_id},
            station_id=roster.station_id,
            db=db,
        )
    return {
        "ok": True,
        "roster_id": roster.id,
        "from_state": prev_state,
        "state": target_state,
        "version": roster.version,
        "superseded_ids": superseded_ids,
        "partially_superseded_ids": partially_superseded_ids,
    }


@router.post("/rosters/{roster_id}/revise", status_code=201)
async def revise_published_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    """Clone a PUBLISHED roster into a new editable PROPOSED revision while keeping prior published history intact."""
    orig = await db.get(Roster, roster_id)
    if orig is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, orig.station_id)
    if orig.state != "PUBLISHED":
        raise HTTPException(status_code=409, detail="Only PUBLISHED rosters need /revise")

    now = datetime.now(timezone.utc)
    rev = Roster(
        station_id=orig.station_id,
        period=orig.period,
        start_date=orig.start_date,
        end_date=orig.end_date,
        state="PROPOSED",
        version=int(orig.version) + 1,
        parent_roster_id=orig.id,
        engine_version=orig.engine_version,
        rule_config_version=orig.rule_config_version,
        snapshot_hash=orig.snapshot_hash,
        proposal_hash=orig.proposal_hash,
        metrics_json=dict(orig.metrics_json or {}),
        conservation_json=dict(orig.conservation_json or {}),
        created_by=user.user_id,
        created_at=now,
    )
    db.add(rev)
    await db.flush()

    orig_slots = (await db.execute(select(RosterSlot).where(RosterSlot.roster_id == orig.id))).scalars().all()
    slot_map: Dict[int, RosterSlot] = {}
    for s in orig_slots:
        ns = RosterSlot(
            roster_id=rev.id,
            template_id=s.template_id,
            slot_key=s.slot_key,
            slot_ix=s.slot_ix,
            during_start=s.during_start,
            during_end=s.during_end,
            required=dict(s.required or {}) if s.required else None,
        )
        db.add(ns)
        await db.flush()
        slot_map[s.id] = ns

    if slot_map:
        orig_asns = (
            await db.execute(
                select(Assignment).where(Assignment.slot_id.in_(slot_map.keys()), Assignment.voided.is_(False))
            )
        ).scalars().all()
        for a in orig_asns:
            db.add(
                Assignment(
                    slot_id=slot_map[a.slot_id].id,
                    personnel_id=a.personnel_id,
                    member_role=a.member_role,
                    during_start=a.during_start,
                    during_end=a.during_end,
                    dual_charge=a.dual_charge,
                    dual_charge_reason=a.dual_charge_reason,
                    source=a.source,
                    voided=False,
                    explain=dict(a.explain or {}),
                )
            )
        orig_unf = (
            await db.execute(select(UnfilledSlot).where(UnfilledSlot.slot_id.in_(slot_map.keys())))
        ).scalars().all()
        for u in orig_unf:
            db.add(UnfilledSlot(slot_id=slot_map[u.slot_id].id, root_cause=dict(u.root_cause or {})))

    db.add(
        RosterVersion(
            roster_id=rev.id,
            version=rev.version,
            snapshot_json={"action": "REVISE", "parent_roster_id": orig.id},
            actor=user.user_id,
            acting_for=user.acting_for,
            note=body.note or f"Revision forked from published roster #{orig.id}",
            at=now,
        )
    )
    await append_audit(
        db,
        action="ROSTER_REVISE",
        entity="roster",
        entity_id=str(rev.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=rev.station_id,
        after={"parent_roster_id": orig.id, "version": rev.version},
        reason=body.note,
        ip=user.ip,
    )
    await db.commit()
    return await get_roster(rev.id, user=user, db=db)


@router.post("/rosters/{roster_id}/submit")
async def submit_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "PROPOSED", user, body.note, if_match=if_match)


@router.post("/rosters/{roster_id}/approve")
async def approve_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "APPROVED", user, body.note, if_match=if_match)


@router.post("/rosters/{roster_id}/publish")
async def publish_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "PUBLISHED", user, body.note, if_match=if_match)


@router.get("/rosters/{roster_id}/history")
async def get_roster_history(
    roster_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    versions = (
        await db.execute(select(RosterVersion).where(RosterVersion.roster_id == roster_id).order_by(RosterVersion.version.desc()))
    ).scalars().all()
    approvals = (
        await db.execute(select(Approval).where(Approval.roster_id == roster_id).order_by(Approval.at.desc()))
    ).scalars().all()
    return {
        "roster_id": roster_id,
        "versions": [
            {
                "version": v.version,
                "actor": v.actor,
                "acting_for": v.acting_for,
                "note": v.note,
                "at": v.at.isoformat() if v.at else None,
                "snapshot": v.snapshot_json,
            }
            for v in versions
        ],
        "approvals": [
            {
                "from_state": a.from_state,
                "to_state": a.to_state,
                "actor": a.actor,
                "acting_for": a.acting_for,
                "note": a.note,
                "at": a.at.isoformat() if a.at else None,
            }
            for a in approvals
        ],
    }


@router.post("/rosters/{roster_id}/assignments/{assignment_id}/start")
async def start_roster_assignment(
    roster_id: int,
    assignment_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a published duty assignment as STARTED and capture actual_start."""
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    asn = await db.get(Assignment, assignment_id)
    if asn is None or asn.voided:
        raise HTTPException(status_code=404, detail="Active assignment not found")
    if user.role == Role.PERSONNEL.value:
        if user.personnel_id != asn.personnel_id:
            raise HTTPException(status_code=403, detail="Cannot start another officer's duty")
    else:
        assert_station_scope(user, roster.station_id)
    if roster.state != "PUBLISHED":
        raise HTTPException(status_code=409, detail="Only PUBLISHED roster duties can be started")

    now = datetime.now(timezone.utc)
    if asn.actual_start is None:
        asn.actual_start = now
    if asn.acknowledged_at is None:
        asn.acknowledged_at = now
    asn.duty_status = "STARTED"
    await append_audit(
        db,
        action="DUTY_START",
        entity="assignment",
        entity_id=str(assignment_id),
        actor=user.user_id,
        actor_role=user.role,
        station_id=roster.station_id,
        after={"duty_status": asn.duty_status, "actual_start": asn.actual_start.isoformat()},
        ip=user.ip,
    )
    await db.commit()
    await emit_event(
        "assignment.changed",
        {"roster_id": roster.id, "assignment_id": asn.id, "duty_status": asn.duty_status},
        station_id=roster.station_id,
        db=db,
    )
    return {"ok": True, "assignment_id": asn.id, "duty_status": asn.duty_status, "actual_start": asn.actual_start.isoformat()}


@router.post("/rosters/{roster_id}/assignments/{assignment_id}/extend")
async def extend_roster_assignment(
    roster_id: int,
    assignment_id: int,
    body: Dict[str, Any],
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    """Extend a published duty by N minutes with mandatory reason (actual hours separated from scheduled)."""
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    asn = await db.get(Assignment, assignment_id)
    if asn is None or asn.voided:
        raise HTTPException(status_code=404, detail="Active assignment not found")
    extra_min = int(body.get("extra_minutes", 0))
    reason = str(body.get("reason", "")).strip()
    if extra_min <= 0 or extra_min > 720:
        raise HTTPException(status_code=400, detail="extra_minutes must be between 1 and 720")
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="Extension reason must be at least 5 characters")

    asn.extended_minutes = int(asn.extended_minutes or 0) + extra_min
    asn.extension_reason = reason
    if asn.duty_status != "COMPLETED":
        asn.duty_status = "EXTENDED"
    db.add(
        Notification(
            to_personnel=asn.personnel_id,
            station_id=roster.station_id,
            kind="DUTY_CHANGED",
            payload={"assignment_id": asn.id, "action": "EXTENDED", "extra_minutes": extra_min, "reason": reason},
        )
    )
    await append_audit(
        db,
        action="DUTY_EXTEND",
        entity="assignment",
        entity_id=str(assignment_id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=roster.station_id,
        after={"extended_minutes": asn.extended_minutes, "reason": reason},
        reason=reason,
        ip=user.ip,
    )
    await db.commit()
    await emit_event(
        "assignment.changed",
        {"roster_id": roster.id, "assignment_id": asn.id, "duty_status": asn.duty_status, "extended_minutes": asn.extended_minutes},
        station_id=roster.station_id,
        db=db,
    )
    return {"ok": True, "assignment_id": asn.id, "duty_status": asn.duty_status, "extended_minutes": asn.extended_minutes}


@router.post("/rosters/{roster_id}/assignments/{assignment_id}/complete")
async def complete_roster_assignment(
    roster_id: int,
    assignment_id: int,
    body: Optional[Dict[str, Any]] = None,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    """Idempotently record completed duty workload (using actual hours when provided) into StrainLedger."""
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    actual_hours_val = None
    if body and body.get("actual_hours") is not None:
        actual_hours_val = float(body["actual_hours"])
    try:
        res = await complete_assignment_workload(db, assignment_id, actual_hours=actual_hours_val)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if res["recorded"]:
        await append_audit(
            db,
            action="WORKLOAD_COMPLETE",
            entity="assignment",
            entity_id=str(assignment_id),
            actor=user.user_id,
            actor_role=user.role,
            acting_for=user.acting_for,
            station_id=roster.station_id,
            after=res,
            ip=user.ip,
        )
    await db.commit()
    await emit_event(
        "assignment.changed",
        {"roster_id": roster.id, "assignment_id": assignment_id, "duty_status": "COMPLETED"},
        station_id=roster.station_id,
        db=db,
    )
    return {"ok": True, **res}


@router.get("/rosters/{roster_id}/explain/{assignment_id}")
async def get_assignment_explain(
    roster_id: int,
    assignment_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    assign = await db.get(Assignment, assignment_id)
    if assign is None:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return {"assignment_id": assign.id, "personnel_id": assign.personnel_id, "source": assign.source, "explain": assign.explain}
