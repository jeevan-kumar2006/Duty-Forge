"""Domino (2-hop augmenting path), Simulate (shockwave/harvest), and Bandobast endpoints."""
from __future__ import annotations
from ...services.dispatch import guard_roster

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import (
    HarvestEvent,
    HarvestQuotaItem,
    StatusDelta,
    generate as engine_generate,
    plan_harvest,
    run_shockwave,
    solve_domino,
)

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.rbac import Role, UserPrincipal, allowed_station_ids, assert_station_scope, get_current_user, require_roles
from ...core.sse import emit_event
from ...models.dynamic import (
    Assignment,
    BandobastEvent,
    DominoPlan as DominoPlanModel,
    HarvestDraw as HarvestDrawModel,
    Notification,
    Roster,
    RosterSlot,
)
from ...models.static import Personnel, Station
from ...schemas.roster import (
    BandobastCreate,
    DominoPlanRequest,
    HarvestSimulateRequest,
    ShockwaveSimulateRequest,
)
from ...services.snapshot_builder import build_station_snapshot

from ...services.sms_service import officer_alert

router = APIRouter(tags=["domino_simulate"])


@router.post("/domino/plan")
async def create_domino_plan(
    body: DominoPlanRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    roster = await db.get(Roster, body.roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    slot = await db.get(RosterSlot, body.slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Slot not found")

    snap = await build_station_snapshot(db, roster.station_id, roster.start_date, roster.end_date)
    proposal = engine_generate(snap)
    plan = solve_domino(snap, proposal, slot.slot_key, body.absent_personnel_id)
    if plan is None:
        return {"ok": False, "hops": 0, "moves": [], "reason": "No augmenting path found"}

    p_map = {p.id: p.label for p in (await db.execute(select(Personnel).where(Personnel.station_id == roster.station_id))).scalars().all()}
    chain = [
        {
            "officer_id": m.officer_id,
            "label": p_map.get(m.officer_id, m.officer_id),
            "from_slot_id": m.from_slot_id,
            "to_slot_id": m.to_slot_id,
            "action": m.action,
            "disruption_cost": m.disruption_cost,
            "delta_su": m.delta_su,
            "detail": m.detail,
        }
        for m in plan.moves
    ]
    rec = DominoPlanModel(
        roster_id=roster.id,
        trigger_assignment=None,
        absent_personnel_id=body.absent_personnel_id,
        hops=plan.hops,
        chain=chain,
        cost=Decimal(str(round(plan.cost, 3))),
        state="PROPOSED",
        created_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    await db.commit()
    await db.refresh(rec)
    return {
        "id": rec.id,
        "ok": plan.ok,
        "hops": plan.hops,
        "cost": round(plan.cost, 3),
        "reason": plan.reason,
        "chain": chain,
        "dropped_slots": list(plan.dropped_slots),
    }


@router.post("/domino/{plan_id}/commit")
async def commit_domino_plan(
    plan_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    rec = await db.get(DominoPlanModel, plan_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Domino plan not found")
    roster = await db.get(Roster, rec.roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)
    if rec.state == "COMMITTED":
        return {"ok": True, "already_committed": True}

    slots = (await db.execute(select(RosterSlot).where(RosterSlot.roster_id == roster.id))).scalars().all()
    slot_by_key = {s.slot_key: s for s in slots}

    # Atomically apply moves (void old, insert new with source=DOMINO)
    for m in rec.chain or []:
        oid = m.get("officer_id")
        from_key = m.get("from_slot_id")
        to_key = m.get("to_slot_id")
        if from_key and from_key in slot_by_key:
            old_slot = slot_by_key[from_key]
            olds = (
                await db.execute(
                    select(Assignment).where(
                        Assignment.slot_id == old_slot.id,
                        Assignment.personnel_id == oid,
                        Assignment.voided.is_(False),
                    )
                )
            ).scalars().all()
            for oa in olds:
                oa.voided = True
        if to_key and to_key in slot_by_key:
            new_slot = slot_by_key[to_key]
            await guard_roster(db, oid, new_slot.during_start, new_slot.during_end)
            db.add(
                Assignment(
                    slot_id=new_slot.id,
                    personnel_id=oid,
                    member_role="SOLO",
                    during_start=new_slot.during_start,
                    during_end=new_slot.during_end,
                    source="DOMINO",
                    voided=False,
                    explain={"v": 1, "source": "DOMINO", "domino_plan_id": rec.id, "cost": m.get("disruption_cost", 0)},
                )
            )
            db.add(
                Notification(
                    to_personnel=oid,
                    station_id=roster.station_id,
                    kind="DUTY_CHANGED",
                    payload={"source": "DOMINO", "to_slot": to_key, "plan_id": rec.id},
                )
            )

            if roster.state == "PUBLISHED":
                await officer_alert(db, oid, roster.station_id, f"domino:{rec.id}:{oid}", "Duty schedule updated")
    rec.state = "COMMITTED"
    rec.committed_by = user.user_id
    roster.version = int(roster.version) + 1
    await append_audit(
        db,
        action="DOMINO_COMMIT",
        entity="domino_plan",
        entity_id=str(rec.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=roster.station_id,
        after={"hops": rec.hops, "moves": len(rec.chain or []), "roster_version": roster.version},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("assignment.changed", {"roster_id": roster.id, "source": "DOMINO", "plan_id": rec.id}, station_id=roster.station_id, db=db)
    await emit_event("board.delta", {"station_id": roster.station_id, "domino_committed": rec.id}, station_id=roster.station_id, db=db)
    return {"ok": True, "plan_id": rec.id, "roster_version": roster.version, "state": "COMMITTED"}


@router.post("/simulate/shockwave")
async def simulate_shockwave(
    body: ShockwaveSimulateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.DYSP, Role.SP, Role.SW, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    horizon_days = max(1, (body.horizon_hours + 23) // 24)
    snap = await build_station_snapshot(
        db,
        body.station_id,
        body.start_date,
        body.start_date + timedelta(days=horizon_days),
        as_of=datetime.combine(body.start_date, time(8, 0), tzinfo=timezone.utc),
    )
    delta = StatusDelta(
        officer_id=body.personnel_id,
        status=body.status,
        start=datetime.combine(body.start_date, time(0, 0), tzinfo=timezone.utc),
        end=datetime.combine(body.end_date, time(23, 59), tzinfo=timezone.utc),
    )
    rep = run_shockwave(snap, [delta], horizon_hours=body.horizon_hours)
    return {
        "ok": rep.ok,
        "horizon_hours": rep.horizon_hours,
        "elapsed_ms": round(rep.elapsed_ms, 3),
        "cliffs": [
            {
                "block_id": c.block_id,
                "tpl_code": c.tpl_code,
                "base_slack": c.base_slack,
                "new_slack": c.new_slack,
                "required": c.required,
                "eligible_free": c.eligible_free,
                "criticality": c.criticality,
                "cause": c.cause,
            }
            for c in rep.cliffs
        ],
        "suggestions": list(rep.suggestions),
    }


@router.post("/simulate/harvest")
async def simulate_harvest(
    body: HarvestSimulateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    q = select(Station)
    if allowed is not None:
        q = q.where(Station.id.in_(allowed))
    if body.station_ids:
        q = q.where(Station.id.in_(body.station_ids))
    stations = list((await db.execute(q)).scalars().all())
    start_d = body.during_start.date()
    end_d = body.during_end.date()
    snaps = [await build_station_snapshot(db, s.id, start_d, end_d) for s in stations]
    st_names = {s.id: s.name_en for s in stations}

    event = HarvestEvent(
        name=body.name,
        start=body.during_start.replace(tzinfo=timezone.utc) if body.during_start.tzinfo is None else body.during_start,
        end=body.during_end.replace(tzinfo=timezone.utc) if body.during_end.tzinfo is None else body.during_end,
        quota=tuple(HarvestQuotaItem(rank=r.upper(), count=int(n)) for r, n in body.quota.items() if int(n) > 0),
        transit_hours=body.transit_hours,
    )
    plan = plan_harvest(snaps, event)

    officer_ids = [d.officer_id for d in plan.draws]
    officer_map: Dict[str, Personnel] = {}
    if officer_ids:
        p_rows = (await db.execute(select(Personnel).where(Personnel.id.in_(officer_ids)))).scalars().all()
        officer_map = {p.id: p for p in p_rows}

    def _officer_label(p: Optional[Personnel], fallback: str, rank: str) -> str:
        if p is None:
            return fallback
        return f"{p.rank}-{p.belt_no}" if p.belt_no else f"{rank}-{p.id[:6]}"

    return {
        "ok": plan.ok,
        "elapsed_ms": round(plan.elapsed_ms, 3),
        "draws": [
            {
                "station_id": d.station_id,
                "station_name": st_names.get(d.station_id, str(d.station_id)),
                "officer_id": d.officer_id,
                "label": _officer_label(officer_map.get(d.officer_id), d.officer_id, d.rank),
                "name_en": officer_map[d.officer_id].name_en if d.officer_id in officer_map else d.officer_id,
                "rank": d.rank,
                "su_28d": d.su_28d,
                "reason": d.reason,
            }
            for d in plan.draws
        ],
        "unmet": dict(plan.unmet),
        "unmet_reasons": dict(plan.unmet_reasons),
        "station_slack": [
            {
                "station_id": ss.station_id,
                "station_name": st_names.get(ss.station_id, str(ss.station_id)),
                "actual": ss.actual,
                "free_before": ss.free_before,
                "drawn": ss.drawn,
                "skeleton_required": ss.skeleton_required,
                "floor_reserved": ss.floor_reserved,
                "surplus_before": ss.surplus_before,
                "surplus_after": ss.surplus_after,
                "skeleton_ok": ss.skeleton_ok,
            }
            for ss in plan.station_slack
        ],
        "skeleton_proof": {str(k): dict(v) for k, v in plan.skeleton_proof.items()},
    }


@router.get("/bandobast")
async def list_bandobast(
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(BandobastEvent).order_by(BandobastEvent.id.desc()))).scalars().all()
    if not rows:
        return []
    event_ids = [e.id for e in rows]
    draw_rows = (
        await db.execute(select(HarvestDrawModel).where(HarvestDrawModel.event_id.in_(event_ids)))
    ).scalars().all()
    draws_by_event: Dict[int, List[HarvestDrawModel]] = {}
    for dr in draw_rows:
        draws_by_event.setdefault(dr.event_id, []).append(dr)
    allowed = allowed_station_ids(user)
    out = []
    for e in rows:
        ev_draws = draws_by_event.get(e.id, [])
        if allowed is not None and ev_draws:
            ev_draws = [dr for dr in ev_draws if dr.station_id in allowed]
        out.append({
            "id": e.id,
            "name": e.name,
            "during_start": e.during_start.isoformat(),
            "during_end": e.during_end.isoformat(),
            "location": e.location,
            "transit_hours": e.transit_hours,
            "quota": e.quota,
            "created_by": e.created_by,
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "committed": len(ev_draws) > 0,
            "draws_count": len(ev_draws),
            "drawn_officers": [
                {
                    "personnel_id": dr.personnel_id,
                    "station_id": dr.station_id,
                    "label": dr.explain.get("label", dr.personnel_id) if isinstance(dr.explain, dict) else dr.personnel_id,
                    "name_en": dr.explain.get("name_en", dr.personnel_id) if isinstance(dr.explain, dict) else dr.personnel_id,
                    "rank": dr.explain.get("rank", "PC") if isinstance(dr.explain, dict) else "PC",
                    "su_28d": dr.explain.get("su_28d", 0) if isinstance(dr.explain, dict) else 0,
                }
                for dr in ev_draws
            ],
        })
    return out


@router.post("/bandobast", status_code=201)
async def create_bandobast(
    body: BandobastCreate,
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    ev = BandobastEvent(
        name=body.name,
        during_start=body.during_start,
        during_end=body.during_end,
        location=body.location,
        transit_hours=body.transit_hours,
        quota=body.quota,
        created_by=user.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(ev)
    await db.commit()
    await db.refresh(ev)
    await emit_event(
        "station.changed",
        {"entity": "special_deployment", "action": "created", "event_id": ev.id, "name": ev.name},
        db=db,
    )
    return {"id": ev.id, "name": ev.name}


@router.post("/bandobast/{event_id}/commit-harvest")
async def commit_bandobast_harvest(
    event_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    ev = await db.get(BandobastEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Special deployment event not found")
    sim = await simulate_harvest(
        HarvestSimulateRequest(
            name=ev.name,
            during_start=ev.during_start,
            during_end=ev.during_end,
            transit_hours=ev.transit_hours,
            quota=ev.quota,
        ),
        user=user,
        db=db,
    )
    affected_stations: set[int] = set()
    for d in sim["draws"]:
        affected_stations.add(int(d["station_id"]))
        existing = await db.get(HarvestDrawModel, (ev.id, d["officer_id"]))
        if not existing:
            await officer_alert(db, d["officer_id"], int(d["station_id"]),
                                f"deploy:{ev.id}:{d['officer_id']}", "New deployment")
            db.add(HarvestDrawModel(event_id=ev.id, personnel_id=d["officer_id"], station_id=d["station_id"], explain=d))
            db.add(
                Notification(
                    to_personnel=d["officer_id"],
                    station_id=int(d["station_id"]),
                    kind="DUTY_CHANGED",
                    payload={
                        "title": f"Special Deployment: {ev.name}",
                        "body": f"Assigned to {ev.location} ({ev.during_start.strftime('%Y-%m-%d %H:%M')} to {ev.during_end.strftime('%Y-%m-%d %H:%M')}).",
                        "event_id": ev.id,
                    },
                    created_at=datetime.now(timezone.utc),
                )
            )
    await append_audit(
        db,
        action="BANDOBAST_HARVEST_COMMIT",
        entity="bandobast_event",
        entity_id=str(ev.id),
        actor=user.user_id,
        actor_role=user.role,
        after={"drawn": len(sim["draws"]), "unmet": sim["unmet"]},
        ip=user.ip,
    )
    await db.commit()
    for sid in affected_stations:
        await emit_event(
            "assignment.changed",
            {"entity": "special_deployment", "action": "committed", "event_id": ev.id, "station_id": sid},
            station_id=sid,
            db=db,
        )
    await emit_event(
        "station.changed",
        {"entity": "special_deployment", "action": "committed", "event_id": ev.id, "name": ev.name},
        db=db,
    )
    return {"ok": True, "event_id": ev.id, **sim}


@router.delete("/bandobast/{event_id}")
async def delete_bandobast(
    event_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    ev = await db.get(BandobastEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Special deployment event not found")
    name = ev.name
    await db.delete(ev)
    await append_audit(
        db,
        action="BANDOBAST_DELETE",
        entity="bandobast_event",
        entity_id=str(event_id),
        actor=user.user_id,
        actor_role=user.role,
        before={"name": name},
        ip=user.ip,
    )
    await db.commit()
    await emit_event(
        "station.changed",
        {"entity": "special_deployment", "action": "deleted", "event_id": event_id, "name": name},
        db=db,
    )
    return {"ok": True, "id": event_id}
