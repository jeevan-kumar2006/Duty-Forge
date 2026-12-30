"""Stations, strength, cases, rules (+JSON Schema), charge, pins, and board."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import REGULAR_RANKS

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.sse import emit_event
from ...core.rbac import (
    Role,
    UserPrincipal,
    allowed_station_ids,
    assert_station_scope,
    get_current_user,
    require_roles,
)
from ...models.static import (
    CaseHeadCount,
    ContinuityPin,
    DutyTemplate,
    Personnel,
    Station,
    StationCharge,
    StationSanction,
)
from ...schemas.roster import PinsUpdate, StationCaseUpdate, StationChargeUpdate
from ...schemas.rules import RuleConfigSchema, default_rule_config_dict
from ...services.availability import IST
from ...services.board_service import build_station_board

router = APIRouter(prefix="/stations", tags=["stations"])


@router.get("")
async def list_stations(
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Station).order_by(Station.id.asc())
    allowed = allowed_station_ids(user)
    if allowed is not None:
        if not allowed:
            return []
        q = q.where(Station.id.in_(allowed))
    stations = (await db.execute(q)).scalars().all()
    defaults = default_rule_config_dict()
    return [
        {
            "id": s.id,
            "code": s.code,
            "name_en": s.name_en,
            "name_kn": s.name_kn,
            "subdivision_id": s.subdivision_id,
            "rule_config_version": s.rule_config_version,
            "rule_config_json": {**defaults, **(s.rule_config_json or {})},
        }
        for s in stations
    ]


@router.get("/{station_id}/strength")
async def get_station_strength(
    station_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")
    assert_station_scope(user, station_id, st.subdivision_id)

    sanc = {
        s.rank: int(s.sanctioned)
        for s in (await db.execute(select(StationSanction).where(StationSanction.station_id == station_id))).scalars().all()
    }
    people = (
        await db.execute(select(Personnel).where(Personnel.station_id == station_id, Personnel.active.is_(True)))
    ).scalars().all()
    actual = {r: 0 for r in REGULAR_RANKS}
    aux_count = 0
    for p in people:
        if p.is_auxiliary or p.rank == "HG":
            aux_count += 1
        else:
            actual[p.rank] = actual.get(p.rank, 0) + 1
    rows = [
        {
            "rank": r,
            "sanctioned": sanc.get(r, 0),
            "actual": actual.get(r, 0),
            "vacant": sanc.get(r, 0) - actual.get(r, 0),
        }
        for r in REGULAR_RANKS
    ]
    return {
        "station_id": st.id,
        "station_code": st.code,
        "name_en": st.name_en,
        "name_kn": st.name_kn,
        "rows": rows,
        "sanctioned_total": sum(r["sanctioned"] for r in rows),
        "actual_total": sum(r["actual"] for r in rows),
        "vacant_total": sum(r["vacant"] for r in rows),
        "auxiliary_hg_count": aux_count,
    }


@router.get("/{station_id}/cases")
async def get_station_cases(
    station_id: int,
    on_date: Optional[date] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    target = on_date or datetime.now(IST).date()
    rows = (
        await db.execute(
            select(CaseHeadCount).where(CaseHeadCount.station_id == station_id, CaseHeadCount.on_date == target)
        )
    ).scalars().all()
    counts = {"FIR": 0, "UDR": 0, "KP_ACT": 0, "DP": 0, "FA": 0}
    for r in rows:
        counts[r.head] = int(r.n)
    return {"station_id": station_id, "on_date": target.isoformat(), "counts": counts}


@router.put("/{station_id}/cases")
async def update_station_cases(
    station_id: int,
    body: StationCaseUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    for head, val in body.counts.items():
        if head not in {"FIR", "UDR", "KP_ACT", "DP", "FA"}:
            continue
        existing = await db.get(CaseHeadCount, (station_id, body.on_date, head))
        if existing:
            existing.n = max(0, int(val))
        else:
            db.add(CaseHeadCount(station_id=station_id, on_date=body.on_date, head=head, n=max(0, int(val))))
    await db.commit()
    await emit_event("board.delta", {"station_id": station_id, "on_date": body.on_date.isoformat(), "cases_updated": True}, station_id=station_id, db=db)
    return {"ok": True, "station_id": station_id, "on_date": body.on_date.isoformat(), "counts": body.counts}


@router.get("/{station_id}/rules/schema")
async def get_rules_schema(station_id: int):
    return RuleConfigSchema.model_json_schema()


@router.get("/{station_id}/rules")
async def get_station_rules(
    station_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")
    assert_station_scope(user, station_id, st.subdivision_id)
    merged = {**default_rule_config_dict(), **(st.rule_config_json or {})}
    return {
        "station_id": st.id,
        "version": st.rule_config_version,
        "rules": merged,
    }


@router.put("/{station_id}/rules")
async def update_station_rules(
    station_id: int,
    body: RuleConfigSchema,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")
    assert_station_scope(user, station_id, st.subdivision_id)
    before = {"version": st.rule_config_version, "court_scaling": (st.rule_config_json or {}).get("court_scaling")}
    new_dict = body.model_dump()
    st.rule_config_json = new_dict
    st.rule_config_version = int(st.rule_config_version or 1) + 1
    await append_audit(
        db,
        action="RULES_UPDATE",
        entity="station",
        entity_id=str(station_id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=station_id,
        before=before,
        after={"version": st.rule_config_version, "court_scaling": new_dict.get("court_scaling")},
        ip=user.ip,
    )
    await db.commit()
    return {"station_id": station_id, "version": st.rule_config_version, "rules": new_dict}


@router.put("/{station_id}/charge")
async def update_station_charge(
    station_id: int,
    body: StationChargeUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    ch = StationCharge(
        station_id=station_id,
        personnel_id=body.personnel_id,
        acting=body.acting,
        during_start=body.during_start,
        during_end=body.during_end,
        note=body.note,
    )
    db.add(ch)
    await append_audit(
        db,
        action="STATION_CHARGE_UPDATE",
        entity="station_charge",
        entity_id=str(station_id),
        actor=user.user_id,
        actor_role=user.role,
        station_id=station_id,
        after=body.model_dump(mode="json"),
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(ch)
    return {"id": ch.id, "station_id": station_id, "personnel_id": ch.personnel_id, "acting": ch.acting}


@router.get("/{station_id}/pins")
async def get_station_pins(
    station_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    pins = (await db.execute(select(ContinuityPin).where(ContinuityPin.station_id == station_id))).scalars().all()
    p_map = {p.id: p for p in (await db.execute(select(Personnel).where(Personnel.station_id == station_id))).scalars().all()}
    t_map = {
        t.code: t.name_en
        for t in (
            await db.execute(
                select(DutyTemplate).where(
                    (DutyTemplate.station_id == station_id) | (DutyTemplate.station_id.is_(None))
                )
            )
        ).scalars().all()
    }
    return [
        {
            "station_id": station_id,
            "post_code": pin.post_code,
            "post_label": t_map.get(pin.post_code, pin.post_code.replace("_", " ")),
            "personnel_id": pin.personnel_id,
            "label": p_map[pin.personnel_id].label if pin.personnel_id in p_map else pin.personnel_id,
            "officer_label": (
                f"{p_map[pin.personnel_id].label} — {p_map[pin.personnel_id].name_en}"
                if pin.personnel_id in p_map
                else pin.personnel_id
            ),
            "role": pin.role,
            "ord": pin.ord,
        }
        for pin in pins
    ]


@router.put("/{station_id}/pins")
async def update_station_pins(
    station_id: int,
    body: PinsUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    await db.execute(delete(ContinuityPin).where(ContinuityPin.station_id == station_id))
    for pin in body.pins:
        db.add(
            ContinuityPin(
                station_id=station_id,
                post_code=pin.post_code,
                personnel_id=pin.personnel_id,
                role=pin.role,
                ord=pin.ord,
            )
        )
    await append_audit(
        db,
        action="PINS_UPDATE",
        entity="continuity_pin",
        entity_id=str(station_id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=station_id,
        after={"count": len(body.pins)},
        ip=user.ip,
    )
    await db.commit()
    return {"ok": True, "count": len(body.pins)}


@router.get("/{station_id}/board")
async def get_station_board(
    station_id: int,
    on_date: Optional[date] = Query(default=None, alias="date"),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")
    assert_station_scope(user, station_id, st.subdivision_id)
    target = on_date or datetime.now(IST).date()
    return await build_station_board(db, station_id, target)
