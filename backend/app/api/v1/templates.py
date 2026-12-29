"""Duty template and requirement CRUD endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.rbac import Role, UserPrincipal, allowed_station_ids, assert_station_scope, get_current_user, require_roles
from ...models.dynamic import DutyRequirement
from ...models.static import DutyTemplate
from ...schemas.roster import (
    DutyRequirementDuplicate,
    DutyRequirementIn,
    DutyRequirementUpdate,
    DutyTemplateIn,
)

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


def _serialize_requirement(r: DutyRequirement, tpl: Optional[DutyTemplate]) -> dict:
    return {
        "id": r.id,
        "station_id": r.station_id,
        "template_id": r.template_id,
        "template_code": tpl.code if tpl else None,
        "template_name_en": tpl.name_en if tpl else None,
        "template_name_kn": tpl.name_kn if tpl else None,
        "is_night": bool(tpl.is_night) if tpl else False,
        "start_date": r.start_date.isoformat(),
        "end_date": r.end_date.isoformat(),
        "dow": r.dow,
        "headcount": r.headcount,
        "priority": r.priority,
        "location": r.location,
        "rank_mix": r.rank_mix,
        "skill_overrides": r.skill_overrides,
        "holidays": r.holidays or [],
        "cancelled": bool(r.cancelled),
    }


@router.get("/requirements")
async def list_requirements(
    station_id: Optional[int] = Query(default=None),
    include_cancelled: bool = Query(default=False),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(DutyRequirement)
    if not include_cancelled:
        q = q.where(DutyRequirement.cancelled.is_(False))
    allowed = allowed_station_ids(user)
    if station_id is not None:
        assert_station_scope(user, station_id)
        q = q.where(DutyRequirement.station_id == station_id)
    elif allowed is not None:
        if not allowed:
            return []
        q = q.where(DutyRequirement.station_id.in_(allowed))
    reqs = (await db.execute(q.order_by(DutyRequirement.priority.desc(), DutyRequirement.id.desc()))).scalars().all()
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    return [_serialize_requirement(r, tpl_map.get(r.template_id)) for r in reqs]


@router.post("/requirements", status_code=201)
async def create_requirement(
    body: DutyRequirementIn,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")
    tpl = await db.get(DutyTemplate, body.template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Duty template not found")
    req = DutyRequirement(**body.model_dump())
    db.add(req)
    await db.flush()
    await append_audit(
        db,
        action="REQUIREMENT_CREATE",
        entity="duty_requirement",
        entity_id=str(req.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=req.station_id,
        after=body.model_dump(mode="json"),
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(req)
    return _serialize_requirement(req, tpl)


@router.patch("/requirements/{req_id}")
async def update_requirement(
    req_id: int,
    body: DutyRequirementUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(DutyRequirement, req_id)
    if req is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    assert_station_scope(user, req.station_id)
    before = {"headcount": req.headcount, "start_date": req.start_date.isoformat(), "end_date": req.end_date.isoformat(), "cancelled": req.cancelled}
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(req, k, v)
    if req.end_date < req.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")
    await append_audit(
        db,
        action="REQUIREMENT_UPDATE",
        entity="duty_requirement",
        entity_id=str(req.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=req.station_id,
        before=before,
        after=data,
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(req)
    tpl = await db.get(DutyTemplate, req.template_id)
    return _serialize_requirement(req, tpl)


@router.post("/requirements/{req_id}/duplicate", status_code=201)
async def duplicate_requirement(
    req_id: int,
    body: DutyRequirementDuplicate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    orig = await db.get(DutyRequirement, req_id)
    if orig is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    assert_station_scope(user, orig.station_id)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")
    copy_req = DutyRequirement(
        station_id=orig.station_id,
        template_id=orig.template_id,
        start_date=body.start_date,
        end_date=body.end_date,
        dow=list(orig.dow or [0, 1, 2, 3, 4, 5, 6]),
        headcount=orig.headcount,
        priority=orig.priority,
        location=orig.location,
        rank_mix=list(orig.rank_mix) if orig.rank_mix else None,
        skill_overrides=list(orig.skill_overrides) if orig.skill_overrides else None,
        holidays=list(orig.holidays) if orig.holidays else None,
        cancelled=False,
    )
    db.add(copy_req)
    await db.flush()
    await append_audit(
        db,
        action="REQUIREMENT_DUPLICATE",
        entity="duty_requirement",
        entity_id=str(copy_req.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=copy_req.station_id,
        after={"from_id": orig.id, "start_date": body.start_date.isoformat(), "end_date": body.end_date.isoformat()},
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(copy_req)
    tpl = await db.get(DutyTemplate, copy_req.template_id)
    return _serialize_requirement(copy_req, tpl)


@router.post("/requirements/{req_id}/cancel")
async def cancel_requirement(
    req_id: int,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    req = await db.get(DutyRequirement, req_id)
    if req is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    assert_station_scope(user, req.station_id)
    req.cancelled = True
    await append_audit(
        db,
        action="REQUIREMENT_CANCEL",
        entity="duty_requirement",
        entity_id=str(req.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=req.station_id,
        after={"cancelled": True},
        ip=user.ip,
    )
    await db.commit()
    return {"ok": True, "id": req.id, "cancelled": True}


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
