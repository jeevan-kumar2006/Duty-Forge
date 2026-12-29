"""Rosters: generate, get, override (hard-gate block vs soft force), candidates, submit/approve/publish, history, explain."""
from __future__ import annotations
from ...services.dispatch import guard_roster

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


@router.post("/rosters/generate", status_code=201)
async def generate_roster(
    body: RosterGenerateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    if body.end_date is not None:
        end_d = body.end_date
    elif body.period == "DAILY":
        end_d = body.start_date
    elif body.period == "MONTHLY":
        end_d = body.start_date + timedelta(days=27)
    else:
        end_d = body.start_date + timedelta(days=6)

    snap = await build_station_snapshot(
        db,
        body.station_id,
        body.start_date,
        end_d,
        holidays=body.holidays,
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
    assigns_by_slot: Dict[int, List[Dict[str, Any]]] = {}
    for a in assigns:
        p = p_map.get(a.personnel_id)
        assigns_by_slot.setdefault(a.slot_id, []).append(
            {
                "id": a.id,
                "slot_id": a.slot_id,
                "personnel_id": a.personnel_id,
                "label": p.label if p else a.personnel_id,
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
        "published_at": roster.published_at.isoformat() if roster.published_at else None,
        "slots": slot_items,
    }


@router.patch("/rosters/{roster_id}/assignments")
async def override_assignment(
    roster_id: int,
    body: RosterOverrideRequest,
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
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
        # Build existing assignments for candidate during roster window
        existing_rows = (
            await db.execute(
                select(Assignment, RosterSlot)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .where(
                    Assignment.personnel_id == cand.id,
                    Assignment.voided.is_(False),
                    Assignment.slot_id != slot.id,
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
            oa.voided = True
        if tpl:
            burden_removed = Decimal(str(round(float(tpl.strain_su) * (1.25 if tpl.is_night else 1.0), 2)))

    if body.added_personnel:
        await guard_roster(db, body.added_personnel, slot.during_start, slot.during_end)
        new_assign = Assignment(
            slot_id=slot.id,
            personnel_id=body.added_personnel,
            member_role="SOLO",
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
    if body.added_personnel:
        db.add(
            Notification(
                to_personnel=body.added_personnel,
                station_id=roster.station_id,
                kind="DUTY_CHANGED",
                payload={"roster_id": roster.id, "slot_key": slot.slot_key, "action": body.action},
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
        {"roster_id": roster.id, "slot_id": slot.id, "version": roster.version},
        station_id=roster.station_id,
        db=db,
    )
    return {"ok": True, "roster_id": roster.id, "version": roster.version, "override_id": ov.id, "gates_violated": gates_violated}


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
    for c in cands:
        oid = c.get("officer_id") or c.get("id")
        if oid in p_map:
            c["label"] = p_map[oid].label
            c["name_en"] = p_map[oid].name_en
    return {"slot_id": slot_id, "slot_key": slot.slot_key, "candidates": cands}


async def _transition_roster(
    db: AsyncSession,
    roster_id: int,
    target_state: str,
    user: UserPrincipal,
    note: Optional[str] = None,
) -> Dict[str, Any]:
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)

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
    roster.state = target_state
    now = datetime.now(timezone.utc)
    if target_state == "PUBLISHED":
        roster.published_at = now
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
        after={"state": target_state, "version": roster.version},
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
    return {"ok": True, "roster_id": roster.id, "from_state": prev_state, "state": target_state, "version": roster.version}


@router.post("/rosters/{roster_id}/submit")
async def submit_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "PROPOSED", user, body.note)


@router.post("/rosters/{roster_id}/approve")
async def approve_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "APPROVED", user, body.note)


@router.post("/rosters/{roster_id}/publish")
async def publish_roster(
    roster_id: int,
    body: RosterTransitionRequest = RosterTransitionRequest(),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await _transition_roster(db, roster_id, "PUBLISHED", user, body.note)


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
