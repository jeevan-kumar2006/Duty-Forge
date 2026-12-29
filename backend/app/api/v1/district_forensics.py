"""District dashboard, shortages, equity, and Override Forensics Radar endpoints."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from ...models.incidents import Incident, ACTIVE
from sqlalchemy.ext.asyncio import AsyncSession

from engine import REGULAR_RANKS

from ...core.db import get_db
from ...core.rbac import (
    Role,
    UserPrincipal,
    allowed_station_ids,
    assert_station_scope,
    require_roles,
)
from ...models.dynamic import DriftFlag, Roster, RosterSlot, StatusPeriod, UnfilledSlot
from ...models.static import DutyTemplate, Personnel, Station, StationSanction, Subdivision
from ...services.forensics import (
    compute_burden,
    compute_reason_clusters,
    compute_station_gini,
)

router = APIRouter(tags=["district_forensics"])


@router.get("/dashboard/district")
async def get_district_dashboard(
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    st_q = select(Station, Subdivision.name_en).join(Subdivision).order_by(Station.id.asc())
    if allowed is not None:
        if not allowed:
            return {"stations": [], "totals": {}, "shortage_ranking": []}
        st_q = st_q.where(Station.id.in_(allowed))
    stations = (await db.execute(st_q)).all()
    st_ids = [st.id for st, _ in stations]
    can_map = user.role in ("SP", "DYSP")
    counts = dict((await db.execute(
        select(Incident.station_id, func.count()).where(
            Incident.station_id.in_(st_ids), Incident.status.in_(ACTIVE)
        ).group_by(Incident.station_id)
    )).all()) if can_map else {}
    equity = await compute_station_gini(db, station_ids=set(st_ids))
    gini = {row["station_id"]: row["gini"] for row in equity["stations"]}

    sanc_rows = (
        await db.execute(select(StationSanction).where(StationSanction.station_id.in_(st_ids)))
    ).scalars().all() if st_ids else []
    people = (
        await db.execute(
            select(Personnel).where(Personnel.station_id.in_(st_ids), Personnel.active.is_(True))
        )
    ).scalars().all() if st_ids else []
    unfilled_count_by_st: Dict[int, int] = {sid: 0 for sid in st_ids}
    for _us, _rs, r in (
        await db.execute(
            select(UnfilledSlot, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == UnfilledSlot.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(Roster.station_id.in_(st_ids))
        )
    ).all() if st_ids else []:
        unfilled_count_by_st[r.station_id] = unfilled_count_by_st.get(r.station_id, 0) + 1

    grid = []
    tot_sanc = 0
    tot_act = 0
    tot_vac = 0
    for st, subdivision_name in stations:
        sanc_map = {r: 0 for r in REGULAR_RANKS}
        for sr in sanc_rows:
            if sr.station_id == st.id:
                sanc_map[sr.rank] = int(sr.sanctioned)
        act_map = {r: 0 for r in REGULAR_RANKS}
        hg_n = 0
        for p in people:
            if p.station_id == st.id:
                if p.is_auxiliary or p.rank == "HG":
                    hg_n += 1
                else:
                    act_map[p.rank] = act_map.get(p.rank, 0) + 1
        vac_map = {r: sanc_map[r] - act_map[r] for r in REGULAR_RANKS}
        s_sum = sum(sanc_map.values())
        a_sum = sum(act_map.values())
        v_sum = sum(vac_map.values())
        tot_sanc += s_sum
        tot_act += a_sum
        tot_vac += v_sum
        drifts_open = len(
            (
                await db.execute(
                    select(DriftFlag.id).where(DriftFlag.station_id == st.id, DriftFlag.resolved_by.is_(None))
                )
            ).scalars().all()
        )
        grid.append(
            {
                "station_id": st.id,
                **(dict(latitude=st.latitude, longitude=st.longitude, location_source=st.location_source,
                        open_incident_count=counts.get(st.id, 0)) if can_map else {}),
                "code": st.code,
                "name_en": st.name_en,
                "name_kn": st.name_kn,
                "subdivision_id": st.subdivision_id,
                "subdivision_name": subdivision_name,
                "gini": gini[st.id],
                "by_rank": {
                    r: {"sanctioned": sanc_map[r], "actual": act_map[r], "vacant": vac_map[r]}
                    for r in REGULAR_RANKS
                },
                "sanctioned_total": s_sum,
                "actual_total": a_sum,
                "vacant_total": v_sum,
                "available_total": a_sum,
                "auxiliary_hg": hg_n,
                "unfilled_slots": unfilled_count_by_st.get(st.id, 0),
                "open_drifts": drifts_open,
            }
        )

    shortage_ranking = sorted(grid, key=lambda x: (-x["vacant_total"], -x["unfilled_slots"], x["station_id"]))
    return {
        "ranks": list(REGULAR_RANKS),
        "stations": grid,
        "totals": {"sanctioned": tot_sanc, "actual": tot_act, "vacant": tot_vac},
        "shortage_ranking": shortage_ranking,
    }


@router.get("/dashboard/station/{station_id}")
async def get_station_overview(
    station_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.ASW, Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")
    assert_station_scope(user, station_id, st.subdivision_id)
    people = (
        await db.execute(select(Personnel).where(Personnel.station_id == station_id, Personnel.active.is_(True)))
    ).scalars().all()
    regular_n = sum(1 for p in people if not p.is_auxiliary and p.rank != "HG")
    hg_n = sum(1 for p in people if p.is_auxiliary or p.rank == "HG")
    open_drifts = len(
        (await db.execute(select(DriftFlag.id).where(DriftFlag.station_id == station_id, DriftFlag.resolved_by.is_(None)))).scalars().all()
    )
    latest_roster = (
        await db.execute(select(Roster).where(Roster.station_id == station_id).order_by(Roster.id.desc()).limit(1))
    ).scalar_one_or_none()
    gini_res = await compute_station_gini(db, station_ids={station_id})
    return {
        "station_id": st.id,
        "name_en": st.name_en,
        "name_kn": st.name_kn,
        "actual_regular": regular_n,
        "auxiliary_hg": hg_n,
        "open_drifts": open_drifts,
        "gini": gini_res["stations"][0]["gini"] if gini_res["stations"] else 0.0,
        "latest_roster": (
            {
                "id": latest_roster.id,
                "state": latest_roster.state,
                "version": latest_roster.version,
                "metrics": latest_roster.metrics_json,
            }
            if latest_roster
            else None
        ),
    }


@router.get("/shortages")
async def list_shortages(
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    rows = (
        await db.execute(
            select(UnfilledSlot, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == UnfilledSlot.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
        )
    ).all()
    out = []
    for us, rs, r in rows:
        if allowed is not None and r.station_id not in allowed:
            continue
        st = st_map.get(r.station_id)
        tpl = tpl_map.get(rs.template_id)
        out.append(
            {
                "station_id": r.station_id,
                "station_name": st.name_en if st else str(r.station_id),
                "roster_id": r.id,
                "slot_id": rs.id,
                "slot_key": rs.slot_key,
                "tpl_code": tpl.code if tpl else "",
                "root_cause": us.root_cause,
            }
        )
    return out


@router.get("/analytics/equity")
async def get_equity(
    days: int = Query(default=28, ge=7, le=90),
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await compute_station_gini(db, station_ids=allowed_station_ids(user), days=days)


@router.get("/forensics/burden")
async def forensics_burden(
    days: int = Query(default=60, ge=7, le=180),
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await compute_burden(db, station_ids=allowed_station_ids(user), days=days)


@router.get("/forensics/gini")
async def forensics_gini(
    days: int = Query(default=28, ge=7, le=90),
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await compute_station_gini(db, station_ids=allowed_station_ids(user), days=days)


@router.get("/forensics/reason-clusters")
async def forensics_clusters(
    days: int = Query(default=60, ge=7, le=180),
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    return await compute_reason_clusters(db, station_ids=allowed_station_ids(user), days=days)


@router.get("/forensics/flags")
async def forensics_flags(
    days: int = Query(default=60, ge=7, le=180),
    user: UserPrincipal = Depends(require_roles(Role.SP, Role.DYSP, Role.DCRB, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    allowed = allowed_station_ids(user)
    burden = await compute_burden(db, station_ids=allowed, days=days)
    clusters = await compute_reason_clusters(db, station_ids=allowed, days=days)
    flags = list(burden["flags"])
    for c in clusters["clusters"]:
        if c["label"] == "VAGUE":
            flags.append(
                {
                    "kind": "VAGUE_REASON_CLUSTER",
                    "advisory": True,
                    "metric": c["vague_share"],
                    "detail": f"Cluster #{c['cluster_id']}: {c['count']} overrides ({int(c['vague_share']*100)}% vague) — terms: {', '.join(c['top_terms'])}",
                }
            )
    return {"advisory_only": True, "days": days, "flags": flags}
