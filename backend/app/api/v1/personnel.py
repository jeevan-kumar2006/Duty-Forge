"""Personnel CRUD, CSV import, service events, skills, and strain/C-OFF ledger."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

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
from ...core.security import decrypt_pii, encrypt_pii, mask_address, mask_phone
from ...services.availability import IST
from ...models.dynamic import Assignment, CoffCredit, LeaveBalance, Roster, RosterSlot, StrainLedger, WorkloadReceipt
from ...models.static import DutyTemplate, Personnel, PersonnelSkill, ServiceEvent, Station
from ...schemas.personnel import (
    PersonnelCreate,
    PersonnelOut,
    PersonnelUpdate,
    ServiceEventCreate,
    SkillsUpdate,
)

router = APIRouter(prefix="/personnel", tags=["personnel"])
me_router = APIRouter(prefix="/me", tags=["me"])


@me_router.get("/duties")
async def get_my_duties(
    days: int = Query(default=7, ge=1, le=30),
    start_date: Optional[date] = None,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the logged-in officer's upcoming duties with partner label."""
    if not user.personnel_id:
        return []
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    st_map = {s.id: s for s in (await db.execute(select(Station))).scalars().all()}
    p = await db.get(Personnel, user.personnel_id)
    station_name = st_map[p.station_id].name_en if (p and p.station_id in st_map) else ""

    # Only expose upcoming duties from PUBLISHED rosters (from start_date or today IST onward)
    first_day = start_date or datetime.now(IST).date()
    start = datetime.combine(first_day, datetime.min.time(), tzinfo=IST).astimezone(timezone.utc)
    end = start + timedelta(days=days)
    q = (
        select(Assignment, RosterSlot, Roster)
        .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
        .join(Roster, Roster.id == RosterSlot.roster_id)
        .where(
            Assignment.personnel_id == user.personnel_id,
            Assignment.voided.is_(False),
            Roster.state == "PUBLISHED",
            Assignment.during_end > start,
        )
        .order_by(Assignment.during_start.asc())
    )
    if start_date is not None:
        q = q.where(Assignment.during_start < end)
    else:
        q = q.limit(days * 2)
    as_rows = (await db.execute(q)).all()

    duties: List[Dict[str, Any]] = []
    for a, rs, r in as_rows:
        tpl = tpl_map.get(rs.template_id)
        partner_row = (
            await db.execute(
                select(Personnel)
                .join(Assignment, Assignment.personnel_id == Personnel.id)
                .where(
                    Assignment.slot_id == rs.id,
                    Assignment.personnel_id != user.personnel_id,
                    Assignment.voided.is_(False),
                )
            )
        ).scalars().first()
        # SQLite drops the UTC offset from stored timestamps.
        st_dt = (a.during_start if a.during_start.tzinfo else a.during_start.replace(tzinfo=timezone.utc)).astimezone(IST)
        en_dt = (a.during_end if a.during_end.tzinfo else a.during_end.replace(tzinfo=timezone.utc)).astimezone(IST)
        window_str = (
            f"{st_dt.strftime('%H:%M')}-{en_dt.strftime('%H:%M')}"
            if (st_dt and en_dt)
            else ""
        )
        duties.append(
            {
                "id": a.id,
                "assignment_id": a.id,
                "roster_id": r.id,
                "roster_version": r.version,
                "slot_id": rs.id,
                "date": st_dt.date().isoformat() if st_dt else "",
                "tpl_code": tpl.code if tpl else "",
                "title_en": tpl.name_en if tpl else "Duty",
                "title_kn": tpl.name_kn if tpl else None,
                "window": window_str,
                "location": station_name,
                "is_night": bool(tpl.is_night) if tpl else False,
                "partner": partner_row.label if partner_row else None,
                "status": "PUBLISHED",
                "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
            }
        )
    return duties


@me_router.post("/duties/{assignment_id}/acknowledge")
async def acknowledge_my_duty(
    assignment_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Allow an officer to acknowledge a published personal duty assignment."""
    if not user.personnel_id:
        raise HTTPException(status_code=403, detail="No personnel profile linked to this account")
    row = (
        await db.execute(
            select(Assignment, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.id == assignment_id,
                Assignment.personnel_id == user.personnel_id,
                Assignment.voided.is_(False),
                Roster.state == "PUBLISHED",
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Published duty assignment not found")
    asn, _rs, roster = row
    if asn.acknowledged_at is None:
        asn.acknowledged_at = datetime.now(timezone.utc)
        if asn.duty_status == "SCHEDULED":
            asn.duty_status = "ACKNOWLEDGED"
        await append_audit(
            db,
            action="DUTY_ACKNOWLEDGE",
            entity="assignment",
            entity_id=str(asn.id),
            actor=user.user_id,
            actor_role=user.role,
            station_id=roster.station_id,
            after={"acknowledged_at": asn.acknowledged_at.isoformat(), "duty_status": asn.duty_status, "roster_id": roster.id},
            ip=user.ip,
        )
        await db.commit()
        from ...core.sse import emit_event

        await emit_event(
            "assignment.changed",
            {"roster_id": roster.id, "assignment_id": asn.id, "duty_status": asn.duty_status},
            station_id=roster.station_id,
            db=db,
        )
    return {
        "ok": True,
        "assignment_id": asn.id,
        "roster_id": roster.id,
        "duty_status": asn.duty_status,
        "acknowledged_at": asn.acknowledged_at.isoformat(),
    }


def _serialize_personnel(
    p: Personnel,
    skills: List[str],
    user: UserPrincipal,
    subdivision_id: Optional[int] = None,
) -> PersonnelOut:
    can_pii = user.can_view_pii(p.id, p.station_id, subdivision_id)
    phone_raw = decrypt_pii(p.phone_enc)
    addr_raw = decrypt_pii(p.address_enc)
    return PersonnelOut(
        id=p.id,
        station_id=p.station_id,
        belt_no=p.belt_no,
        official_id=p.official_id,
        name_en=p.name_en,
        name_kn=p.name_kn,
        rank=p.rank,
        gender=p.gender,
        cadre=p.cadre,
        label=p.label,
        is_auxiliary=bool(p.is_auxiliary or p.rank == "HG"),
        doj=p.doj,
        phone=phone_raw if can_pii else mask_phone(phone_raw),
        address=addr_raw if can_pii else mask_address(addr_raw),
        active=p.active,
        skills=sorted(skills),
        pii_masked=not can_pii,
    )


@router.get("", response_model=List[PersonnelOut])
async def list_personnel(
    station_id: Optional[int] = Query(default=None),
    rank: Optional[str] = Query(default=None),
    include_aux: bool = Query(default=True),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(Personnel).where(Personnel.active.is_(True))
    allowed = allowed_station_ids(user)
    if station_id is not None:
        if user.role == Role.PERSONNEL.value:
            raise HTTPException(status_code=403, detail="Personnel may only view their own profile")
        assert_station_scope(user, station_id)
        q = q.where(Personnel.station_id == station_id)
    elif user.role == Role.PERSONNEL.value:
        q = q.where(Personnel.id == user.personnel_id)
    elif allowed is not None:
        if not allowed:
            return []
        q = q.where(Personnel.station_id.in_(allowed))

    if rank:
        q = q.where(Personnel.rank == rank.upper())
    if not include_aux:
        q = q.where(Personnel.is_auxiliary.is_(False))

    people = list((await db.execute(q.order_by(Personnel.station_id, Personnel.rank, Personnel.belt_no))).scalars().all())
    p_ids = [p.id for p in people]
    sk_map: Dict[str, List[str]] = {}
    if p_ids:
        for sk in (await db.execute(select(PersonnelSkill).where(PersonnelSkill.personnel_id.in_(p_ids)))).scalars().all():
            sk_map.setdefault(sk.personnel_id, []).append(sk.skill)
    st_map = {s.id: s.subdivision_id for s in (await db.execute(select(Station))).scalars().all()}
    return [_serialize_personnel(p, sk_map.get(p.id, []), user, st_map.get(p.station_id)) for p in people]


@router.post("", response_model=PersonnelOut, status_code=status.HTTP_201_CREATED)
async def create_personnel(
    body: PersonnelCreate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, body.station_id)
    p = Personnel(
        station_id=body.station_id,
        belt_no=body.belt_no,
        official_id=body.official_id,
        name_en=body.name_en,
        name_kn=body.name_kn,
        rank=body.rank,
        gender=body.gender,
        cadre=body.cadre,
        is_auxiliary=(body.rank == "HG"),
        doj=body.doj,
        phone_enc=encrypt_pii(body.phone),
        address_enc=encrypt_pii(body.address),
        active=True,
        display_label=body.display_label,
    )
    db.add(p)
    await db.flush()
    for sk in set(body.skills):
        if sk in {"CCTNS", "DRIVER", "CRIME", "SW", "SB", "COMPUTER", "LO"}:
            db.add(PersonnelSkill(personnel_id=p.id, skill=sk))
    db.add(LeaveBalance(personnel_id=p.id, year=datetime.now(timezone.utc).year, kind="CL", credit=15.0, used=0.0))
    await append_audit(
        db,
        action="PERSONNEL_CREATE",
        entity="personnel",
        entity_id=p.id,
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        after={"official_id": p.official_id, "rank": p.rank, "belt_no": p.belt_no},
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(p)
    return _serialize_personnel(p, list(set(body.skills)), user)


@router.get("/{personnel_id}", response_model=PersonnelOut)
async def get_personnel(
    personnel_id: str,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value and user.personnel_id != p.id:
        await append_audit(
            db,
            action="PII_ACCESS_DENIED",
            entity="personnel",
            entity_id=personnel_id,
            actor=user.user_id,
            actor_role=user.role,
            reason="PERSONNEL attempted to view another officer profile",
            ip=user.ip,
        )
        await db.commit()
        raise HTTPException(status_code=403, detail="Access denied: cannot view another officer's profile")
    st = await db.get(Station, p.station_id)
    if user.role != Role.PERSONNEL.value:
        assert_station_scope(user, p.station_id, st.subdivision_id if st else None)
    sks = [s.skill for s in (await db.execute(select(PersonnelSkill).where(PersonnelSkill.personnel_id == p.id))).scalars().all()]
    return _serialize_personnel(p, sks, user, st.subdivision_id if st else None)


@router.patch("/{personnel_id}", response_model=PersonnelOut)
async def update_personnel(
    personnel_id: str,
    body: PersonnelUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)
    before = {"rank": p.rank, "belt_no": p.belt_no, "active": p.active}
    data = body.model_dump(exclude_unset=True)
    if "phone" in data:
        p.phone_enc = encrypt_pii(data.pop("phone"))
    if "address" in data:
        p.address_enc = encrypt_pii(data.pop("address"))
    for k, v in data.items():
        setattr(p, k, v)
    if p.rank == "HG":
        p.is_auxiliary = True
    await append_audit(
        db,
        action="PERSONNEL_UPDATE",
        entity="personnel",
        entity_id=p.id,
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        before=before,
        after={"rank": p.rank, "belt_no": p.belt_no, "active": p.active},
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(p)
    sks = [s.skill for s in (await db.execute(select(PersonnelSkill).where(PersonnelSkill.personnel_id == p.id))).scalars().all()]
    return _serialize_personnel(p, sks, user)


@router.post("/import")
async def import_personnel_csv(
    file: UploadFile = File(...),
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    raw = (await file.read()).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    created = 0
    errors: List[str] = []
    for i, row in enumerate(reader, start=2):
        try:
            sid = int(row["station_id"])
            assert_station_scope(user, sid)
            rank = row["rank"].strip().upper()
            p = Personnel(
                station_id=sid,
                belt_no=row["belt_no"].strip(),
                official_id=row["official_id"].strip(),
                name_en=row["name_en"].strip(),
                name_kn=(row.get("name_kn") or "").strip() or None,
                rank=rank,
                gender=(row.get("gender") or "M").strip().upper(),
                cadre=(row.get("cadre") or ("AUX" if rank == "HG" else "CIVIL")).strip().upper(),
                is_auxiliary=(rank == "HG"),
                doj=date.fromisoformat(row.get("doj", "2020-01-01").strip()),
                active=True,
            )
            db.add(p)
            await db.flush()
            created += 1
        except Exception as exc:
            errors.append(f"Row {i}: {exc}")
    await db.commit()
    return {"created": created, "errors": errors}


@router.get("/{personnel_id}/events")
async def list_service_events(
    personnel_id: str,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value and user.personnel_id != p.id:
        raise HTTPException(status_code=403, detail="Access denied")
    events = (
        await db.execute(
            select(ServiceEvent).where(ServiceEvent.personnel_id == personnel_id).order_by(ServiceEvent.effective_start.desc())
        )
    ).scalars().all()
    return [
        {
            "id": e.id,
            "kind": e.kind,
            "from_station": e.from_station,
            "to_station": e.to_station,
            "from_rank": e.from_rank,
            "to_rank": e.to_rank,
            "effective_start": e.effective_start.isoformat(),
            "effective_end": e.effective_end.isoformat() if e.effective_end else None,
            "order_ref": e.order_ref,
        }
        for e in events
    ]


@router.post("/{personnel_id}/events", status_code=201)
async def add_service_event(
    personnel_id: str,
    body: ServiceEventCreate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)
    ev = ServiceEvent(
        personnel_id=personnel_id,
        kind=body.kind,
        from_station=body.from_station or p.station_id,
        to_station=body.to_station,
        from_rank=body.from_rank or p.rank,
        to_rank=body.to_rank,
        effective_start=body.effective_start,
        effective_end=body.effective_end,
        order_ref=body.order_ref,
        created_by=user.user_id,
    )
    db.add(ev)
    # Only apply immediate posting/rank mutation when effective_start <= today;
    # future-dated transfers/promotions are applied on their effective dates by availability & snapshot_builder.
    if body.effective_start <= date.today():
        if body.kind == "TRANSFER" and body.to_station:
            p.station_id = body.to_station
        if body.kind == "PROMOTION" and body.to_rank:
            p.rank = body.to_rank
    await append_audit(
        db,
        action=f"SERVICE_EVENT_{body.kind}",
        entity="service_event",
        entity_id=personnel_id,
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        after=body.model_dump(mode="json"),
        ip=user.ip,
    )
    await db.commit()
    await db.refresh(ev)
    return {"id": ev.id, "kind": ev.kind, "ok": True}


@router.get("/{personnel_id}/skills")
async def get_skills(
    personnel_id: str,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value and user.personnel_id != p.id:
        raise HTTPException(status_code=403, detail="Access denied")
    sks = [s.skill for s in (await db.execute(select(PersonnelSkill).where(PersonnelSkill.personnel_id == personnel_id))).scalars().all()]
    return {"personnel_id": personnel_id, "skills": sorted(sks)}


@router.post("/{personnel_id}/skills")
async def set_skills(
    personnel_id: str,
    body: SkillsUpdate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)
    await db.execute(delete(PersonnelSkill).where(PersonnelSkill.personnel_id == personnel_id))
    for sk in sorted(set(body.skills)):
        db.add(PersonnelSkill(personnel_id=personnel_id, skill=sk))
    await db.commit()
    return {"personnel_id": personnel_id, "skills": sorted(set(body.skills))}


@router.get("/{personnel_id}/ledger")
async def get_ledger(
    personnel_id: str,
    days: int = Query(default=28, ge=7, le=90),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    if user.role == Role.PERSONNEL.value and user.personnel_id != p.id:
        raise HTTPException(status_code=403, detail="Access denied")
    if user.role != Role.PERSONNEL.value:
        assert_station_scope(user, p.station_id)

    today = date.today()
    since = today - timedelta(days=days)
    sl_rows = (
        await db.execute(
            select(StrainLedger)
            .where(StrainLedger.personnel_id == personnel_id, StrainLedger.on_date >= since)
            .order_by(StrainLedger.on_date.asc())
        )
    ).scalars().all()
    if not sl_rows:
        sl_rows = (
            await db.execute(
                select(StrainLedger)
                .where(StrainLedger.personnel_id == personnel_id)
                .order_by(StrainLedger.on_date.desc())
                .limit(days)
            )
        ).scalars().all()
        sl_rows = list(reversed(sl_rows))

    coff_rows = (
        await db.execute(select(CoffCredit).where(CoffCredit.personnel_id == personnel_id).order_by(CoffCredit.earned_on.desc()))
    ).scalars().all()

    # Station median 28d SU
    st_people = (
        await db.execute(select(Personnel.id).where(Personnel.station_id == p.station_id, Personnel.is_auxiliary.is_(False)))
    ).scalars().all()
    all_sl = (
        await db.execute(select(StrainLedger).where(StrainLedger.personnel_id.in_(st_people)))
    ).scalars().all() if st_people else []
    su_by_p: Dict[str, float] = {pid: 0.0 for pid in st_people}
    for r in all_sl:
        su_by_p[r.personnel_id] = su_by_p.get(r.personnel_id, 0.0) + float(r.su or 0)
    vals = sorted(su_by_p.values())
    median_su = vals[len(vals) // 2] if vals else 0.0

    # Upcoming 7d duties (from today IST onward)
    today_start_utc = datetime.combine(datetime.now(IST).date(), time.min, tzinfo=IST).astimezone(timezone.utc)
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    as_rows = (
        await db.execute(
            select(Assignment, RosterSlot)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.personnel_id == personnel_id,
                Assignment.voided.is_(False),
                Roster.state == "PUBLISHED",
                Assignment.during_end >= today_start_utc,
            )
            .order_by(Assignment.during_start.asc())
            .limit(14)
        )
    ).all()
    duties = []
    for a, rs in as_rows:
        tpl = tpl_map.get(rs.template_id)
        partner_res = (
            await db.execute(
                select(Personnel)
                .join(Assignment, Assignment.personnel_id == Personnel.id)
                .where(Assignment.slot_id == rs.id, Assignment.personnel_id != personnel_id, Assignment.voided.is_(False))
            )
        ).scalars().first()
        duties.append(
            {
                "assignment_id": a.id,
                "tpl_code": tpl.code if tpl else "",
                "tpl_name_en": tpl.name_en if tpl else "",
                "tpl_name_kn": tpl.name_kn if tpl else None,
                "start": a.during_start.isoformat() if a.during_start else None,
                "end": a.during_end.isoformat() if a.during_end else None,
                "member_role": a.member_role,
                "partner": {"id": partner_res.id, "label": partner_res.label} if partner_res else None,
            }
        )

    receipts = (
        await db.execute(
            select(WorkloadReceipt)
            .where(WorkloadReceipt.personnel_id == personnel_id)
            .order_by(WorkloadReceipt.on_date.desc())
        )
    ).scalars().all()
    completed_su = round(sum(float(r.su or 0) for r in receipts if r.source_kind == "COMPLETED_DUTY"), 2)
    emergency_su = round(sum(float(r.su or 0) for r in receipts if r.source_kind == "EMERGENCY_WORK"), 2)
    cancelled_count = sum(1 for r in receipts if r.source_kind == "CANCELLED_DUTY")

    # Compute actual / scheduled duty hours over the ledger window from real Assignment rows
    since_dt_utc = datetime.combine(since, time.min, tzinfo=IST).astimezone(timezone.utc)
    hist_asns = (
        await db.execute(
            select(Assignment)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.personnel_id == personnel_id,
                Assignment.voided.is_(False),
                Roster.state == "PUBLISHED",
                Assignment.during_start >= since_dt_utc,
            )
        )
    ).scalars().all()
    hours_28d = 0.0
    for ha in hist_asns:
        if ha.actual_hours is not None and float(ha.actual_hours) > 0:
            hours_28d += float(ha.actual_hours)
        elif ha.scheduled_hours is not None and float(ha.scheduled_hours) > 0:
            hours_28d += float(ha.scheduled_hours)
        elif ha.during_start and ha.during_end:
            hours_28d += max(0.0, (ha.during_end - ha.during_start).total_seconds() / 3600.0)

    total_su = round(sum(float(r.su or 0) for r in sl_rows), 2)
    nights = sum(int(r.nights or 0) for r in sl_rows)
    return {
        "personnel_id": personnel_id,
        "label": p.label,
        "su_28d": total_su,
        "hours_28d": round(hours_28d, 1),
        "nights_28d": nights,
        "station_median_su": round(median_su, 2),
        "workload_breakdown": {
            "planned_count": len(duties),
            "completed_su": completed_su,
            "emergency_su": emergency_su,
            "cancelled_count": cancelled_count,
            "completed_count": sum(1 for r in receipts if r.source_kind == "COMPLETED_DUTY"),
            "emergency_count": sum(1 for r in receipts if r.source_kind == "EMERGENCY_WORK"),
        },
        "coff_escrow_count": sum(1 for c in coff_rows if c.state == "ESCROW"),
        "coff_credits": [
            {
                "id": c.id,
                "earned_on": c.earned_on.isoformat(),
                "expires_on": c.expires_on.isoformat(),
                "state": c.state,
            }
            for c in coff_rows
        ],
        "strain_series": [
            {"date": r.on_date.isoformat(), "su": float(r.su), "nights": int(r.nights), "decayed": float(r.decayed)}
            for r in sl_rows
        ],
        "upcoming_duties": duties,
    }
