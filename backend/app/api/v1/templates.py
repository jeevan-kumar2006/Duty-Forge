"""Duty template and requirement CRUD endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.db import get_db
from ...core.rbac import Role, UserPrincipal, assert_station_scope, get_current_user, require_roles
from ...models.dynamic import DutyRequirement
from ...models.static import DutyTemplate
from ...schemas.roster import DutyRequirementIn, DutyTemplateIn

router = APIRouter(tags=["templates"])


@router.get("/templates")
async def list_templates(
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(DutyTemplate)
    if station_id is not None:
        q = q.where((DutyTemplate.station_id == station_id) | (DutyTemplate.station_id.is_(None)))
    rows = (await db.execute(q.order_by(DutyTemplate.priority.desc(), DutyTemplate.code.asc()))).scalars().all()
    return [
        {
            "id": t.id,
            "station_id": t.station_id,
            "code": t.code,
            "name_en": t.name_en,
            "name_kn": t.name_kn,
            "category": t.category,
            "criticality": t.criticality,
            "start_t": t.start_t.strftime("%H:%M"),
            "end_t": t.end_t.strftime("%H:%M"),
            "is_night": t.is_night,
            "strain_su": float(t.strain_su),
            "allowed_ranks": t.allowed_ranks,
            "skill_req": t.skill_req,
            "gender_req": t.gender_req,
            "composition": t.composition,
            "court_scaling": t.court_scaling,
            "handover_chain": t.handover_chain,
            "priority": t.priority,
        }
        for t in rows
    ]


@router.post("/templates", status_code=201)
async def create_template(
    body: DutyTemplateIn,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    if body.station_id is not None:
        assert_station_scope(user, body.station_id)
    t = DutyTemplate(
        **body.model_dump(exclude={"strain_su"}),
        strain_su=Decimal(str(body.strain_su)),
    )
    db.add(t)
    await db.commit()
    await db.refresh(t)
    return {"id": t.id, "code": t.code}


@router.delete("/templates/{tpl_id}")
async def delete_template(
    tpl_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.SP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    t = await db.get(DutyTemplate, tpl_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Template not found")
    await db.delete(t)
    await db.commit()
    return {"ok": True}


@router.get("/requirements")
async def list_requirements(
    station_id: Optional[int] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(DutyRequirement)
    if station_id is not None:
        assert_station_scope(user, station_id)
        q = q.where(DutyRequirement.station_id == station_id)
    reqs = (await db.execute(q.order_by(DutyRequirement.priority.desc()))).scalars().all()
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    return [
        {
            "id": r.id,
            "station_id": r.station_id,
            "template_id": r.template_id,
            "template_code": tpl_map[r.template_id].code if r.template_id in tpl_map else None,
            "template_name_en": tpl_map[r.template_id].name_en if r.template_id in tpl_map else None,
            "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat(),
            "dow": r.dow,
            "headcount": r.headcount,
            "priority": r.priority,
        }
        for r in reqs
    ]


@router.post("/requirements", status_code=201)
async def create_requirement(
    body: DutyRequirementIn,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    req = DutyRequirement(**body.model_dump())
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return {"id": req.id, "station_id": req.station_id, "headcount": req.headcount}


@router.delete("/requirements/{req_id}")
async def delete_requirement(
    req_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(DutyRequirement, req_id)
    if req is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    assert_station_scope(user, req.station_id)
    await db.delete(req)
    await db.commit()
    return {"ok": True}
