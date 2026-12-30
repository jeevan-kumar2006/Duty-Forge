"""Rosters: generate, get, override (hard-gate block vs soft force), candidates, submit/approve/publish, history, explain."""
from __future__ import annotations
from ...services.dispatch import guard_roster

import asyncio
import calendar
from collections import Counter
from dataclasses import replace as dc_replace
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
    DutyRequirement,
    Notification,
    OfficerGenerationSummary,
    Override,
    Roster,
    RosterGenerationRun,
    RosterSlot,
    RosterSlotEvaluation,
    RosterVersion,
    StatusPeriod,
    UnfilledSlot,
)
from ...models.incidents import ACTIVE as ACTIVE_INCIDENT_STATUSES, Incident
from ...models.static import ContinuityPin, DutyTemplate, Personnel, Station
from ...schemas.roster import (
    RosterGenerateRequest,
    RosterOverrideRequest,
    RosterTransitionRequest,
)
from ...services.committer import commit_proposal
from ...services.forensics import embed_reason_local
from ...services.ledger_service import complete_assignment_workload
from ...services.sms_service import enqueue_sms, officer_alert
from ...services.snapshot_builder import build_station_snapshot
from ...core.security import decrypt_pii


def _officer_phone(p: Optional[Personnel]) -> Optional[str]:
    if p is None or not getattr(p, "phone_enc", None):
        return None
    try:
        return decrypt_pii(p.phone_enc)
    except Exception:
        return None

router = APIRouter(tags=["rosters"])
_PUBLISH_LOCKS: Dict[int, asyncio.Lock] = {}


def _station_publish_lock(station_id: int) -> asyncio.Lock:
    lock = _PUBLISH_LOCKS.get(station_id)
    if lock is None:
        lock = asyncio.Lock()
        _PUBLISH_LOCKS[station_id] = lock
    return lock


def _is_dual_charge_pair_allowed(cfg: RuleConfig, tpl_a: str, tpl_b: str) -> bool:
    if not tpl_a or not tpl_b:
        return False
    a, b = tpl_a.upper(), tpl_b.upper()
    for p1, p2 in cfg.dual_charge_pairs:
        s1, s2 = str(p1).upper(), str(p2).upper()
        if (a == s1 and b == s2) or (a == s2 and b == s1):
            return True
    return False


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


FAIRNESS_PRESETS: Dict[str, Dict[str, Any]] = {
    "BALANCED": {
        "label_en": "Balanced Fairness",
        "label_kn": "ಸಮತೋಲಿತ ನ್ಯಾಯ",
        "description_en": "Balances 28-day workload, night shifts, duty variety, and comp-off credits equally.",
        "weights": {"L": 0.30, "N": 0.25, "R": 0.20, "C": 0.15, "K": 0.05, "E": 0.05},
    },
    "MINIMIZE_NIGHTS": {
        "label_en": "Minimize Night Fatigue",
        "label_kn": "ರಾತ್ರಿ ಆಯಾಸ ಕಡಿಮೆ ಮಾಡಿ",
        "description_en": "Prioritizes resting officers who recently worked night shifts and limits consecutive nights.",
        "weights": {"L": 0.20, "N": 0.45, "R": 0.15, "C": 0.10, "K": 0.05, "E": 0.05},
    },
    "STRICT_ROTATION": {
        "label_en": "Strict Duty Rotation",
        "label_kn": "ಕಟ್ಟುನಿಟ್ಟಾದ ಕರ್ತವ್ಯ ಬದಲಾವಣೆ",
        "description_en": "Avoids repeating the same duty post on the same officer across the 14-day window.",
        "weights": {"L": 0.25, "N": 0.20, "R": 0.40, "C": 0.05, "K": 0.05, "E": 0.05},
    },
    "EXPERIENCE_FIRST": {
        "label_en": "Skills & Experience Priority",
        "label_kn": "ಕೌಶಲ್ಯ ಮತ್ತು ಅನುಭವ ಆದ್ಯತೆ",
        "description_en": "Favors specialized skills (Driver, Crime, CCTNS) and seniority on critical posts.",
        "weights": {"L": 0.20, "N": 0.15, "R": 0.15, "C": 0.10, "K": 0.25, "E": 0.15},
    },
}


def _merge_options_into_rule_overrides(options: Any) -> Dict[str, Any]:
    if options is None:
        return {}
    merged: Dict[str, Any] = dict(options.rule_overrides or {})
    preset = FAIRNESS_PRESETS.get(options.fairness_preset or "BALANCED")
    if preset and "weights" not in merged:
        merged["weights"] = dict(preset["weights"])
    return merged


@router.get("/rosters/generation-options")
async def get_generation_options(
    station_id: int = Query(...),
    start_date: date = Query(...),
    period: str = Query(default="WEEKLY"),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP, Role.DYSP, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Return all available options, active duties, rules, presets, and live staff readiness for the Generation Studio Pop-up."""
    assert_station_scope(user, station_id)
    end_d = _compute_period_end(start_date, period.upper())
    st = await db.get(Station, station_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Station not found")

    cfg = RuleConfig.from_dict(st.rule_config_json or {}, version=st.rule_config_version or 1)
    tpls = (
        await db.execute(
            select(DutyTemplate).where(
                (DutyTemplate.station_id == station_id) | (DutyTemplate.station_id.is_(None))
            )
        )
    ).scalars().all()
    tpl_map = {t.id: t for t in tpls}

    reqs = (
        await db.execute(
            select(DutyRequirement).where(
                DutyRequirement.station_id == station_id,
                DutyRequirement.cancelled.is_(False),
                DutyRequirement.start_date <= end_d,
                DutyRequirement.end_date >= start_date,
            )
        )
    ).scalars().all()

    duty_options = []
    seen_tpl: Dict[str, Dict[str, Any]] = {}
    for req in reqs:
        tpl = tpl_map.get(req.template_id)
        if tpl is None:
            continue
        if tpl.code not in seen_tpl:
            entry = {
                "template_id": tpl.id,
                "code": tpl.code,
                "name_en": tpl.name_en,
                "name_kn": tpl.name_kn or tpl.name_en,
                "category": tpl.category,
                "criticality": tpl.criticality,
                "is_night": bool(tpl.is_night),
                "start_t": tpl.start_t.strftime("%H:%M"),
                "end_t": tpl.end_t.strftime("%H:%M"),
                "headcount": int(req.headcount),
                "allowed_ranks": list(req.rank_mix or tpl.allowed_ranks or []),
                "location": req.location or "",
                "enabled": True,
            }
            seen_tpl[tpl.code] = entry
            duty_options.append(entry)
        else:
            seen_tpl[tpl.code]["headcount"] += int(req.headcount)

    # Live officer readiness breakdown for the window
    people = (
        await db.execute(
            select(Personnel).where(Personnel.station_id == station_id, Personnel.active.is_(True))
        )
    ).scalars().all()
    p_ids = [p.id for p in people]
    win_start = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
    win_end = datetime.combine(end_d, datetime.max.time(), tzinfo=timezone.utc)
    sp_rows = (
        (
            await db.execute(
                select(StatusPeriod).where(
                    StatusPeriod.personnel_id.in_(p_ids),
                    StatusPeriod.cancelled.is_(False),
                    StatusPeriod.during_start <= win_end,
                    StatusPeriod.during_end >= win_start,
                )
            )
        ).scalars().all()
        if p_ids
        else []
    )
    sp_by_pid: Dict[str, List[StatusPeriod]] = {}
    for sp in sp_rows:
        sp_by_pid.setdefault(sp.personnel_id, []).append(sp)

    pins = (
        await db.execute(select(ContinuityPin).where(ContinuityPin.station_id == station_id))
    ).scalars().all()
    pin_by_pid = {pn.personnel_id: pn.post_code for pn in pins}

    readiness = []
    counts = {"ready": 0, "on_leave": 0, "training_away": 0, "absent": 0, "home_guard": 0}
    for p in sorted(people, key=lambda x: (x.is_auxiliary, x.rank, x.belt_no)):
        spans = sp_by_pid.get(p.id, [])
        if p.is_auxiliary:
            bucket = "HOME_GUARD"
            counts["home_guard"] += 1
            note = "Auxiliary Home Guard (paired beats / day support)"
        elif any(s.status == "ABSENT" for s in spans):
            bucket = "ABSENT"
            counts["absent"] += 1
            note = "Marked Absent"
        elif any(s.status in {"CL", "EL", "C_OFF", "COM_LEAVE", "W_OFF"} for s in spans):
            bucket = "ON_LEAVE"
            counts["on_leave"] += 1
            s0 = next(s for s in spans if s.status in {"CL", "EL", "C_OFF", "COM_LEAVE", "W_OFF"})
            note = f"{s0.status.replace('_', '/')} ({s0.during_start.date().isoformat()} to {s0.during_end.date().isoformat()})"
        elif any(s.status in {"TRAINING", "OOD", "SPL_DUTY"} for s in spans):
            bucket = "TRAINING_AWAY"
            counts["training_away"] += 1
            s0 = next(s for s in spans if s.status in {"TRAINING", "OOD", "SPL_DUTY"})
            note = f"{s0.status.replace('_', ' ')} — {s0.location or 'Out of station'}"
        else:
            bucket = "READY"
            counts["ready"] += 1
            note = f"Fixed post: {pin_by_pid[p.id]}" if p.id in pin_by_pid else "Available for allocation"

        readiness.append(
            {
                "personnel_id": p.id,
                "label": p.label,
                "name_en": p.name_en,
                "name_kn": p.name_kn,
                "rank": p.rank,
                "is_auxiliary": bool(p.is_auxiliary),
                "pinned_post": pin_by_pid.get(p.id),
                "readiness": bucket,
                "note": note,
            }
        )

    return {
        "station_id": station_id,
        "station_name_en": st.name_en,
        "station_name_kn": st.name_kn,
        "period": period.upper(),
        "start_date": start_date.isoformat(),
        "end_date": end_d.isoformat(),
        "duties": duty_options,
        "presets": [
            {"code": k, **v}
            for k, v in FAIRNESS_PRESETS.items()
        ],
        "current_rules": {
            "min_rest_hours": cfg.min_rest_hours,
            "post_night_rest_hours": cfg.post_night_rest_hours,
            "max_consecutive_nights": cfg.max_consecutive_nights,
            "max_nights_per_week": cfg.max_nights_per_week,
            "anchor_release": cfg.anchor_release,
            "court_scaling": dict(cfg.court_scaling),
            "weights": dict(cfg.weights),
        },
        "readiness_counts": counts,
        "officers": readiness,
    }


@router.post("/rosters/preview")
async def preview_roster(
    body: RosterGenerateRequest,
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SP)),
    db: AsyncSession = Depends(get_db),
):
    """Dry-run simulation for the Roster Generation Studio Pop-up (zero DB writes)."""
    assert_station_scope(user, body.station_id)
    end_d = body.end_date if body.end_date is not None else _compute_period_end(body.start_date, body.period)
    if end_d < body.start_date:
        raise HTTPException(status_code=400, detail="end_date must be >= start_date")

    opts = body.options
    snap = await build_station_snapshot(
        db,
        body.station_id,
        body.start_date,
        end_d,
        holidays=body.holidays,
        include_templates=opts.include_templates if opts else None,
        rule_overrides=_merge_options_into_rule_overrides(opts),
        template_headcount_overrides=opts.template_headcount_overrides if opts else None,
        excluded_officer_ids=opts.excluded_officer_ids if opts else None,
    )
    if not snap.slots:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "EMPTY_REQUIREMENTS",
                "action": "ADD_REQUIREMENTS",
                "message": f"No active duty requirements found for {body.start_date.isoformat()} to {end_d.isoformat()}.",
            },
        )
    t0 = datetime.now(timezone.utc)
    proposal = engine_generate(snap, include_evaluations=False)
    elapsed_ms = round((datetime.now(timezone.utc) - t0).total_seconds() * 1000.0, 1)

    shifts_by_officer: Dict[str, int] = {}
    for a in proposal.assignments:
        shifts_by_officer[a.officer_id] = shifts_by_officer.get(a.officer_id, 0) + 1

    return {
        "ok": True,
        "start_date": body.start_date.isoformat(),
        "end_date": end_d.isoformat(),
        "elapsed_ms": elapsed_ms,
        "total_slots": proposal.metrics.total_slots,
        "filled_slots": proposal.metrics.filled_slots,
        "unfilled_slots": proposal.metrics.unfilled_slots,
        "gini": round(proposal.metrics.gini, 3),
        "max_consec_nights": proposal.metrics.max_consec_nights,
        "officers_assigned": len(shifts_by_officer),
        "total_officers": len(snap.officers),
        "unfilled_warnings": [
            {
                "slot_key": u.slot_id,
                "tpl_code": u.tpl_code,
                "dominant_gate": u.dominant_gate,
                "suggestions": list(u.suggestions),
            }
            for u in proposal.unfilled[:10]
        ],
    }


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

    opts = body.options
    rule_overrides = _merge_options_into_rule_overrides(opts)

    if opts and opts.save_rules_as_default and rule_overrides:
        st = await db.get(Station, body.station_id)
        if st is not None:
            merged_cfg = dict(st.rule_config_json or {})
            merged_cfg.update(rule_overrides)
            st.rule_config_json = merged_cfg
            st.rule_config_version = int(st.rule_config_version or 1) + 1
            await db.flush()

    snap = await build_station_snapshot(
        db,
        body.station_id,
        body.start_date,
        end_d,
        holidays=body.holidays,
        include_templates=opts.include_templates if opts else None,
        rule_overrides=rule_overrides,
        template_headcount_overrides=opts.template_headcount_overrides if opts else None,
        excluded_officer_ids=opts.excluded_officer_ids if opts else None,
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
    proposal = engine_generate(snap, include_evaluations=True)
    roster = await commit_proposal(
        db,
        snap,
        proposal,
        period=body.period,
        start_date=body.start_date,
        end_date=end_d,
        actor=user,
        generation_options=opts.model_dump() if opts else {},
        pool_snapshot={"total_officers": len(snap.officers), "total_slots": len(snap.slots)},
        fairness_preset=(opts.fairness_preset if opts else "BALANCED"),
    )
    return await get_roster(roster.id, user=user, db=db)


@router.get("/rosters/{roster_id}/explanations")
async def get_roster_explanations(
    roster_id: int,
    slot_id: Optional[int] = Query(default=None),
    personnel_id: Optional[str] = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Two-way officer-specific explainability endpoint: by slot, by officer, or station-wide summary."""
    roster = await db.get(Roster, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    if user.role == Role.PERSONNEL.value:
        if personnel_id != user.personnel_id:
            raise HTTPException(status_code=403, detail="Personnel can only view their own roster explanation.")
    else:
        assert_station_scope(user, roster.station_id)

    p_rows = (
        await db.execute(select(Personnel).where(Personnel.station_id == roster.station_id))
    ).scalars().all()
    p_map = {p.id: p for p in p_rows}
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}
    slot_rows = (
        await db.execute(select(RosterSlot).where(RosterSlot.roster_id == roster_id))
    ).scalars().all()
    slot_map = {s.id: s for s in slot_rows}

    def _serialize_eval(ev: RosterSlotEvaluation) -> Dict[str, Any]:
        p = p_map.get(ev.personnel_id)
        rs = slot_map.get(ev.slot_id)
        tpl = tpl_map.get(rs.template_id) if rs else None
        return {
            "id": ev.id,
            "slot_id": ev.slot_id,
            "slot_key": ev.slot_key,
            "tpl_code": tpl.code if tpl else (rs.required or {}).get("tpl_code", "") if rs else "",
            "tpl_name_en": tpl.name_en if tpl else "",
            "tpl_name_kn": (tpl.name_kn or tpl.name_en) if tpl else "",
            "date": rs.during_start.date().isoformat() if rs and rs.during_start else "",
            "is_night": bool(tpl.is_night) if tpl else False,
            "personnel_id": ev.personnel_id,
            "officer_label": p.label if p else ev.personnel_id,
            "officer_name_en": p.name_en if p else ev.personnel_id,
            "officer_name_kn": p.name_kn if p else None,
            "rank": p.rank if p else "",
            "member_role": ev.member_role,
            "verdict": ev.verdict,
            "rank_position": ev.rank_position,
            "total_score": float(ev.total_score) if ev.total_score is not None else None,
            "primary_reason_en": ev.primary_reason_en,
            "primary_reason_kn": ev.primary_reason_kn,
            "failed_hard_gates": ev.failed_hard_gates or [],
            "soft_warnings": ev.soft_warnings or [],
            "score_factors": ev.score_factors or {},
        }

    if slot_id is not None:
        evals = (
            await db.execute(
                select(RosterSlotEvaluation)
                .where(RosterSlotEvaluation.roster_id == roster_id, RosterSlotEvaluation.slot_id == slot_id)
                .order_by(RosterSlotEvaluation.rank_position.asc().nullslast(), RosterSlotEvaluation.id.asc())
            )
        ).scalars().all()
        items = [_serialize_eval(e) for e in evals]
        return {
            "roster_id": roster_id,
            "slot_id": slot_id,
            "selected": [i for i in items if i["verdict"] == "SELECTED"],
            "recommended": [i for i in items if i["verdict"] == "RECOMMENDED"],
            "not_recommended": [i for i in items if i["verdict"] == "NOT_RECOMMENDED"],
            "excluded": [i for i in items if i["verdict"] == "EXCLUDED"],
            "total_evaluated": len(items),
        }

    if personnel_id is not None:
        summary = await db.get(OfficerGenerationSummary, (roster_id, personnel_id))
        evals = (
            await db.execute(
                select(RosterSlotEvaluation)
                .where(
                    RosterSlotEvaluation.roster_id == roster_id,
                    RosterSlotEvaluation.personnel_id == personnel_id,
                )
                .order_by(RosterSlotEvaluation.slot_key.asc())
            )
        ).scalars().all()
        items = [_serialize_eval(e) for e in evals]
        p = p_map.get(personnel_id)
        return {
            "roster_id": roster_id,
            "personnel_id": personnel_id,
            "officer_label": p.label if p else personnel_id,
            "officer_name_en": p.name_en if p else personnel_id,
            "officer_name_kn": p.name_kn if p else None,
            "rank": p.rank if p else "",
            "summary": {
                "availability_status": summary.availability_status if summary else "AVAILABLE",
                "assigned_count": summary.assigned_count if summary else sum(1 for i in items if i["verdict"] == "SELECTED"),
                "recommended_count": summary.recommended_count if summary else sum(1 for i in items if i["verdict"] == "RECOMMENDED"),
                "excluded_count": summary.excluded_count if summary else sum(1 for i in items if i["verdict"] == "EXCLUDED"),
                "scheduled_su": float(summary.scheduled_su) if summary else 0.0,
                "scheduled_nights": summary.scheduled_nights if summary else 0,
                "summary_en": summary.summary_en if summary else "",
                "summary_kn": summary.summary_kn if summary else "",
            },
            "assigned": [i for i in items if i["verdict"] == "SELECTED"],
            "recommended": [i for i in items if i["verdict"] == "RECOMMENDED"],
            "not_recommended": [i for i in items if i["verdict"] == "NOT_RECOMMENDED"],
            "excluded": [i for i in items if i["verdict"] == "EXCLUDED"],
        }

    # Station-wide summary of every officer for this roster
    run = (
        await db.execute(select(RosterGenerationRun).where(RosterGenerationRun.roster_id == roster_id))
    ).scalar_one_or_none()
    summaries = (
        await db.execute(
            select(OfficerGenerationSummary).where(OfficerGenerationSummary.roster_id == roster_id)
        )
    ).scalars().all()
    out = []
    for s in summaries:
        p = p_map.get(s.personnel_id)
        out.append(
            {
                "personnel_id": s.personnel_id,
                "officer_label": p.label if p else s.personnel_id,
                "officer_name_en": p.name_en if p else s.personnel_id,
                "officer_name_kn": p.name_kn if p else None,
                "rank": p.rank if p else "",
                "is_auxiliary": bool(p.is_auxiliary) if p else False,
                "availability_status": s.availability_status,
                "assigned_count": s.assigned_count,
                "recommended_count": s.recommended_count,
                "excluded_count": s.excluded_count,
                "scheduled_su": float(s.scheduled_su),
                "scheduled_nights": s.scheduled_nights,
                "summary_en": s.summary_en,
                "summary_kn": s.summary_kn,
            }
        )
    out.sort(key=lambda x: (-x["assigned_count"], x["is_auxiliary"], x["rank"], x["officer_label"]))
    return {
        "roster_id": roster_id,
        "fairness_preset": run.fairness_preset if run else "BALANCED",
        "options": run.options_json if run else {},
        "officers": out,
    }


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

    # P0-3: Require explicit roster version (If-Match header or body.version) on every override write
    provided_ver: Optional[int] = body.version
    if provided_ver is None and if_match is not None:
        clean_ver = if_match.strip().strip('"').removeprefix("W/")
        if clean_ver.isdigit():
            provided_ver = int(clean_ver)
    if provided_ver is None:
        raise HTTPException(
            status_code=409,
            detail=f"Roster version is required (provide If-Match header or version={roster.version}).",
        )
    if provided_ver != int(roster.version):
        raise HTTPException(
            status_code=409,
            detail=f"Version conflict: expected version {roster.version}, got {provided_ver}. Refresh and retry.",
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
    if spec is None:
        raise HTTPException(
            status_code=409,
            detail=f"Slot '{slot.slot_key}' is missing or its duty requirement was cancelled; cannot modify this slot.",
        )
    off_map = {o.id: o for o in snap.officers}

    gates_violated: List[str] = []
    burden_added = Decimal("0.00")
    burden_removed = Decimal("0.00")

    if body.added_personnel:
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

        # P0-3: dual_charge may ONLY waive G8 (overlap) for explicitly configured dual_charge_pairs.
        # It NEVER waives Leave/Training/Absent (G1), Rank (G2), Skill (G3), Gender (G4), Rest (G5/G6), or HG (G12).
        unwaived_hard = list(validation.hard_violations)
        if body.dual_charge and unwaived_hard:
            overlapping_tpls = [
                ea.tpl_code
                for ea in existing_eng
                if ea.start < spec.end and ea.end > spec.start
            ]
            all_pairs_allowed = bool(overlapping_tpls) and all(
                _is_dual_charge_pair_allowed(cfg, ot, spec.tpl_code) for ot in overlapping_tpls
            )
            if all_pairs_allowed:
                unwaived_hard = [g for g in unwaived_hard if g.gate != "G8"]

        if unwaived_hard:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "HARD_GATE_BLOCKED",
                    "message": "Hard gates cannot be forced (dual_charge only waives configured in-station overlap pairs).",
                    "hard_violations": [
                        {"gate": g.gate, "reason": g.reason, "severity": g.severity}
                        for g in unwaived_hard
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
            dual_charge_reason=(body.dual_charge_reason or body.reason_text) if body.dual_charge else None,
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
                "dual_charge_authorized_by": user.username if body.dual_charge else None,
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
        db.add(
            Notification(
                to_role="SHO",
                station_id=roster.station_id,
                kind="APPROVAL_PENDING",
                payload={
                    "roster_id": roster.id,
                    "version": roster.version,
                    "reason": "approval_invalidated",
                    "message": f"Roster #{roster.id} approval invalidated by edit ({body.reason_code}); re-approval required.",
                },
                created_at=datetime.now(timezone.utc),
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
    exclude_personnel_id: Optional[str] = Query(default=None),
    member_role: Optional[str] = Query(default=None),
    user: UserPrincipal = Depends(require_roles(Role.SHO, Role.ACTING_PSI, Role.SW, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """P1-4: Rank replacement candidates against the saved draft + live availability for the specific seat."""
    slot = await db.get(RosterSlot, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Slot not found")
    roster = await db.get(Roster, slot.roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    assert_station_scope(user, roster.station_id)

    st = await db.get(Station, roster.station_id)
    cfg = RuleConfig.from_dict(st.rule_config_json if st else {}, version=(st.rule_config_version if st else 1))
    snap = await build_station_snapshot(db, roster.station_id, roster.start_date, roster.end_date)
    spec = next((s for s in snap.slots if s.id == slot.slot_key), None)
    if spec is None:
        return {
            "slot_id": slot_id,
            "slot_key": slot.slot_key,
            "candidates": [],
            "excluded_count": len(snap.officers),
            "exclusion_summary": {"CANCELLED_OR_MISSING_SPEC": len(snap.officers)},
        }

    # Load current occupants of this slot to exclude incumbents and keep paired partners intact
    slot_occupants = (
        await db.execute(
            select(Assignment).where(Assignment.slot_id == slot.id, Assignment.voided.is_(False))
        )
    ).scalars().all()
    occupant_ids = {a.personnel_id for a in slot_occupants}
    target_role = member_role
    if not target_role and exclude_personnel_id:
        for a in slot_occupants:
            if a.personnel_id == exclude_personnel_id:
                target_role = a.member_role
                break
    if not target_role and len(slot_occupants) == 1:
        target_role = slot_occupants[0].member_role

    seat_spec = spec
    if spec.composition and target_role:
        matched_comp = next((cm for cm in spec.composition if cm.role == target_role), None)
        if matched_comp is not None:
            seat_spec = dc_replace(
                spec,
                allowed_ranks=matched_comp.ranks,
                skill_req=matched_comp.skill_req or spec.skill_req,
            )

    p_map = {p.id: p for p in (await db.execute(select(Personnel).where(Personnel.station_id == roster.station_id))).scalars().all()}

    effective_rows = (
        await db.execute(
            select(Assignment, RosterSlot)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.voided.is_(False),
                Assignment.slot_id != slot.id,
                (Roster.state == "PUBLISHED") | (Roster.id == roster.id),
            )
        )
    ).all()
    from engine import Assign as EngineAssign

    by_officer: Dict[str, List[EngineAssign]] = {}
    for a, rs in effective_rows:
        by_officer.setdefault(a.personnel_id, []).append(
            EngineAssign(
                slot_id=rs.slot_key,
                officer_id=a.personnel_id,
                block_id=(rs.required or {}).get("block_id", ""),
                start=a.during_start.replace(tzinfo=timezone.utc) if a.during_start.tzinfo is None else a.during_start,
                end=a.during_end.replace(tzinfo=timezone.utc) if a.during_end.tzinfo is None else a.during_end,
                tpl_code=(rs.required or {}).get("tpl_code", ""),
            )
        )

    enriched = []
    exclusion_counts: Counter[str] = Counter()
    for off in snap.officers:
        if off.id in occupant_ids or (exclude_personnel_id and off.id == exclude_personnel_id):
            exclusion_counts["CURRENT_SEAT_OCCUPANT"] += 1
            continue

        role_hard_err: Optional[str] = None
        if spec.composition and target_role:
            matched_comp = next((cm for cm in spec.composition if cm.role == target_role), None)
            if matched_comp is not None:
                if matched_comp.aux and not off.aux:
                    role_hard_err = "G12: Partner seat requires auxiliary HG/WHG officer"
                elif not matched_comp.aux and off.aux:
                    role_hard_err = "G12: Lead seat requires regular PC/HC officer (not HG)"

        val = validate_override(
            off,
            seat_spec,
            cfg,
            member_role=target_role or "SOLO",
            existing_assignments=by_officer.get(off.id, ()),
        )
        hard_v = [f"{g.gate}: {g.reason}" for g in val.hard_violations]
        if role_hard_err:
            hard_v.insert(0, role_hard_err)
        soft_v = [f"{g.gate}: {g.reason}" for g in val.soft_violations]
        is_elig = len(hard_v) == 0
        if not is_elig:
            exclusion_counts[hard_v[0].split(":")[0]] += 1

        p = p_map.get(off.id)
        fair_score = round(max(0.0, 1.0 - (off.history.su_28d / 40.0) - (off.history.nights_28d * 0.03)), 3)
        enriched.append(
            {
                "officer_id": off.id,
                "personnel_id": off.id,
                "label": p.label if p else off.name,
                "name_en": p.name_en if p else off.name,
                "name_kn": p.name_kn if p else None,
                "rank": p.rank if p else off.rank,
                "score": fair_score,
                "su_28d": float(off.history.su_28d),
                "nights_28d": int(off.history.nights_28d),
                "eligible": is_elig,
                "hard_violations": hard_v,
                "soft_violations": soft_v,
                "hard_gate_failed": hard_v[0] if hard_v else None,
                "soft_rule_warning": soft_v[0] if soft_v else None,
            }
        )

    enriched.sort(key=lambda x: (not x["eligible"], -float(x.get("score") or 0.0), x["su_28d"]))
    return {
        "slot_id": slot_id,
        "slot_key": slot.slot_key,
        "member_role": target_role,
        "candidates": enriched,
        "excluded_count": sum(exclusion_counts.values()),
        "exclusion_summary": dict(exclusion_counts),
    }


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
    diff_added_officers: set[str] = set()
    diff_removed_officers: set[str] = set()
    is_revision_publish = False

    if target_state == "PUBLISHED":
        async with _station_publish_lock(roster.station_id):
            # Re-check roster state inside lock so concurrent publish calls cannot double-publish
            await db.refresh(roster)
            if roster.state != "APPROVED":
                raise HTTPException(
                    status_code=409,
                    detail=f"Roster #{roster.id} is already in state '{roster.state}'; cannot publish concurrently.",
                )

            from ...services.availability import ist_day_bounds_utc
            from engine import Assign as EngineAssign

            win_start_utc, _ = ist_day_bounds_utc(roster.start_date)
            _, win_end_utc = ist_day_bounds_utc(roster.end_date)

            # Identify prior PUBLISHED rosters overlapping this window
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
            is_revision_publish = bool(prior_published)

            # Collect assignments from prior published rosters that WILL be superseded/voided
            # (so we exclude them from conflict checks AND use them for P1-5 revision diffing)
            superseded_asn_ids: set[int] = set()
            old_by_seat: Dict[tuple[str, str], set[str]] = {}
            for prev_r in prior_published:
                fully_covered = roster.start_date <= prev_r.start_date and roster.end_date >= prev_r.end_date
                q_prev = (
                    select(Assignment, RosterSlot)
                    .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                    .where(RosterSlot.roster_id == prev_r.id, Assignment.voided.is_(False))
                )
                if not fully_covered:
                    q_prev = q_prev.where(
                        Assignment.during_start >= win_start_utc,
                        Assignment.during_start < win_end_utc,
                    )
                for pa, prs in (await db.execute(q_prev)).all():
                    superseded_asn_ids.add(pa.id)
                    old_by_seat.setdefault((prs.slot_key, pa.member_role or "SOLO"), set()).add(pa.personnel_id)

            # P0-2: Live Publication Revalidation Gate
            st = await db.get(Station, roster.station_id)
            cfg = RuleConfig.from_dict(st.rule_config_json if st else {}, version=(st.rule_config_version if st else 1))
            snap = await build_station_snapshot(db, roster.station_id, roster.start_date, roster.end_date)
            off_map = {o.id: o for o in snap.officers}
            spec_map = {s.id: s for s in snap.slots}

            cur_rows = (
                await db.execute(
                    select(Assignment, RosterSlot)
                    .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                    .where(RosterSlot.roster_id == roster.id, Assignment.voided.is_(False))
                )
            ).all()

            # Load non-superseded active published assignments from OTHER rosters (for cross-roster overlap/rest check)
            other_pub_rows = (
                await db.execute(
                    select(Assignment, RosterSlot)
                    .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                    .join(Roster, Roster.id == RosterSlot.roster_id)
                    .where(
                        Roster.state == "PUBLISHED",
                        Roster.id != roster.id,
                        Assignment.voided.is_(False),
                    )
                )
            ).all()
            other_eng_by_officer: Dict[str, List[EngineAssign]] = {}
            for oa, ors in other_pub_rows:
                if oa.id in superseded_asn_ids:
                    continue
                other_eng_by_officer.setdefault(oa.personnel_id, []).append(
                    EngineAssign(
                        slot_id=ors.slot_key,
                        officer_id=oa.personnel_id,
                        block_id=(ors.required or {}).get("block_id", ""),
                        start=oa.during_start.replace(tzinfo=timezone.utc) if oa.during_start.tzinfo is None else oa.during_start,
                        end=oa.during_end.replace(tzinfo=timezone.utc) if oa.during_end.tzinfo is None else oa.during_end,
                        tpl_code=(ors.required or {}).get("tpl_code", ""),
                    )
                )

            # Check active emergency incidents overlapping this roster
            active_inc_rows = (
                await db.execute(
                    select(Incident).where(
                        Incident.station_id == roster.station_id,
                        Incident.status.in_(tuple(ACTIVE_INCIDENT_STATUSES)),
                        Incident.responder_id.is_not(None),
                    )
                )
            ).scalars().all()
            inc_by_officer: Dict[str, List[Incident]] = {}
            for inc in active_inc_rows:
                if inc.responder_id:
                    inc_by_officer.setdefault(inc.responder_id, []).append(inc)

            # Build intra-roster assignments map so we also catch duplicate/rest conflicts inside this roster
            intra_eng: List[tuple[int, EngineAssign]] = [
                (
                    a.id,
                    EngineAssign(
                        slot_id=rs.slot_key,
                        officer_id=a.personnel_id,
                        block_id=(rs.required or {}).get("block_id", ""),
                        start=a.during_start.replace(tzinfo=timezone.utc) if a.during_start.tzinfo is None else a.during_start,
                        end=a.during_end.replace(tzinfo=timezone.utc) if a.during_end.tzinfo is None else a.during_end,
                        tpl_code=(rs.required or {}).get("tpl_code", ""),
                    ),
                )
                for a, rs in cur_rows
            ]

            publish_conflicts: List[Dict[str, Any]] = []
            for a, rs in cur_rows:
                # Preserve already-completed duties without re-blocking them
                if a.duty_status == "COMPLETED":
                    continue
                off = off_map.get(a.personnel_id)
                spec = spec_map.get(rs.slot_key)
                if off is None:
                    publish_conflicts.append(
                        {
                            "officer_id": a.personnel_id,
                            "officer_label": a.personnel_id,
                            "slot_id": rs.id,
                            "slot_key": rs.slot_key,
                            "post": (rs.required or {}).get("tpl_code", rs.slot_key),
                            "during_start": a.during_start.isoformat() if a.during_start else None,
                            "during_end": a.during_end.isoformat() if a.during_end else None,
                            "reasons": ["Officer is no longer active in this station (transferred or deactivated)."],
                        }
                    )
                    continue
                if spec is None:
                    continue

                seat_spec = spec
                if spec.composition and a.member_role:
                    matched_comp = next((cm for cm in spec.composition if cm.role == a.member_role), None)
                    if matched_comp is not None:
                        seat_spec = dc_replace(
                            spec,
                            allowed_ranks=matched_comp.ranks,
                            skill_req=matched_comp.skill_req or spec.skill_req,
                        )

                existing_for_off = list(other_eng_by_officer.get(a.personnel_id, ()))
                existing_for_off.extend(
                    ea for aid, ea in intra_eng if aid != a.id and ea.officer_id == a.personnel_id
                )

                val = validate_override(
                    off,
                    seat_spec,
                    cfg,
                    member_role=a.member_role or "SOLO",
                    existing_assignments=existing_for_off,
                )
                hard_v = list(val.hard_violations)
                if a.dual_charge and hard_v:
                    overlapping_tpls = [
                        ea.tpl_code for ea in existing_for_off if ea.start < spec.end and ea.end > spec.start
                    ]
                    if overlapping_tpls and all(_is_dual_charge_pair_allowed(cfg, ot, spec.tpl_code) for ot in overlapping_tpls):
                        hard_v = [g for g in hard_v if g.gate != "G8"]

                reasons = [f"{g.gate}: {g.reason}" for g in hard_v]
                # Check active emergency overlap
                a_start = a.during_start.replace(tzinfo=timezone.utc) if a.during_start.tzinfo is None else a.during_start
                a_end = a.during_end.replace(tzinfo=timezone.utc) if a.during_end.tzinfo is None else a.during_end
                for inc in inc_by_officer.get(a.personnel_id, ()):
                    if inc.starts and inc.ends:
                        is_s = inc.starts.replace(tzinfo=timezone.utc) if inc.starts.tzinfo is None else inc.starts
                        is_e = inc.ends.replace(tzinfo=timezone.utc) if inc.ends.tzinfo is None else inc.ends
                        if is_s < a_end and is_e > a_start:
                            reasons.append(f"EMERGENCY: Assigned to active incident {inc.id[:8]} ({inc.category})")

                if reasons:
                    publish_conflicts.append(
                        {
                            "officer_id": a.personnel_id,
                            "officer_label": off.name,
                            "slot_id": rs.id,
                            "slot_key": rs.slot_key,
                            "post": spec.tpl_code,
                            "during_start": a_start.isoformat(),
                            "during_end": a_end.isoformat(),
                            "reasons": reasons,
                        }
                    )

            if publish_conflicts:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error": "PUBLISH_CONFLICT",
                        "message": f"Cannot publish roster: {len(publish_conflicts)} live availability/rule conflict(s) detected.",
                        "conflicts": publish_conflicts,
                    },
                )

            # Supersede / partially supersede prior published rosters now that revalidation passed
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
                        if pa.duty_status != "COMPLETED":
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

            # P1-5: Diff old vs new assignments by stable seat key (slot_key, member_role)
            new_by_seat: Dict[tuple[str, str], set[str]] = {}
            for a, rs in cur_rows:
                new_by_seat.setdefault((rs.slot_key, a.member_role or "SOLO"), set()).add(a.personnel_id)

            if is_revision_publish:
                all_seats = set(old_by_seat.keys()) | set(new_by_seat.keys())
                for seat in all_seats:
                    old_set = old_by_seat.get(seat, set())
                    new_set = new_by_seat.get(seat, set())
                    diff_added_officers.update(new_set - old_set)
                    diff_removed_officers.update(old_set - new_set)

                # Notify ONLY newly assigned or removed officers (1 notice per affected officer)
                affected_pids = diff_added_officers | diff_removed_officers
                p_sms_map = (
                    {
                        p.id: p
                        for p in (
                            await db.execute(select(Personnel).where(Personnel.id.in_(affected_pids)))
                        ).scalars().all()
                    }
                    if affected_pids
                    else {}
                )
                for pid in sorted(diff_added_officers):
                    db.add(
                        Notification(
                            to_personnel=pid,
                            station_id=roster.station_id,
                            kind="DUTY_CHANGED",
                            payload={
                                "roster_id": roster.id,
                                "action": "ASSIGNED",
                                "period": roster.period,
                                "start_date": roster.start_date.isoformat(),
                                "end_date": roster.end_date.isoformat(),
                            },
                            created_at=now,
                        )
                    )
                    await enqueue_sms(
                        db,
                        idempotency_key=f"rev:{roster.id}:v{roster.version}:{pid}:ASSIGNED",
                        phone_raw=_officer_phone(p_sms_map.get(pid)),
                        template_code="DUTY_ASSIGNED",
                        personnel_id=pid,
                        station_id=roster.station_id,
                        ref_entity="roster",
                        ref_id=str(roster.id),
                        params={"start_date": roster.start_date.isoformat()},
                        require_allowlist=True,
                    )
                for pid in sorted(diff_removed_officers - diff_added_officers):
                    db.add(
                        Notification(
                            to_personnel=pid,
                            station_id=roster.station_id,
                            kind="DUTY_CHANGED",
                            payload={
                                "roster_id": roster.id,
                                "action": "REMOVED",
                                "period": roster.period,
                                "start_date": roster.start_date.isoformat(),
                                "end_date": roster.end_date.isoformat(),
                            },
                            created_at=now,
                        )
                    )
                    await enqueue_sms(
                        db,
                        idempotency_key=f"rev:{roster.id}:v{roster.version}:{pid}:REMOVED",
                        phone_raw=_officer_phone(p_sms_map.get(pid)),
                        template_code="DUTY_REMOVED",
                        personnel_id=pid,
                        station_id=roster.station_id,
                        ref_entity="roster",
                        ref_id=str(roster.id),
                        params={"start_date": roster.start_date.isoformat()},
                        require_allowlist=True,
                    )
            else:
                assigned_pids = {a.personnel_id for a, _rs in cur_rows}
                p_sms_map = (
                    {
                        p.id: p
                        for p in (
                            await db.execute(select(Personnel).where(Personnel.id.in_(assigned_pids)))
                        ).scalars().all()
                    }
                    if assigned_pids
                    else {}
                )
                for pid in sorted(assigned_pids):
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
                    # Initial publish SMS ONLY for allowlisted demo numbers
                    await enqueue_sms(
                        db,
                        idempotency_key=f"pub:{roster.id}:v{roster.version}:{pid}",
                        phone_raw=_officer_phone(p_sms_map.get(pid)),
                        template_code="ROSTER_PUBLISHED",
                        personnel_id=pid,
                        station_id=roster.station_id,
                        ref_entity="roster",
                        ref_id=str(roster.id),
                        params={"period": roster.period, "start_date": roster.start_date.isoformat()},
                        require_allowlist=True,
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
                after={
                    "state": target_state,
                    "version": roster.version,
                    "superseded_ids": superseded_ids,
                    "partially_superseded_ids": partially_superseded_ids,
                    "diff_added": sorted(diff_added_officers),
                    "diff_removed": sorted(diff_removed_officers),
                },
                reason=note,
                ip=user.ip,
            )
            await db.commit()
    else:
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
        if target_state == "PROPOSED":
            db.add(
                Notification(
                    to_role="SHO",
                    station_id=roster.station_id,
                    kind="APPROVAL_PENDING",
                    payload={
                        "roster_id": roster.id,
                        "version": roster.version,
                        "period": roster.period,
                        "start_date": roster.start_date.isoformat(),
                        "message": f"Roster #{roster.id} ({roster.period}, {roster.start_date.isoformat()}) submitted for approval.",
                    },
                    created_at=datetime.now(timezone.utc),
                )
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
        "diff_added_count": len(diff_added_officers),
        "diff_removed_count": len(diff_removed_officers),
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
                    acknowledged_at=a.acknowledged_at,
                    duty_status=a.duty_status,
                    actual_start=a.actual_start,
                    actual_end=a.actual_end,
                    actual_hours=a.actual_hours,
                    extended_minutes=a.extended_minutes,
                    extension_reason=a.extension_reason,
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
    if roster.state == "PUBLISHED":
        await officer_alert(db, asn.personnel_id, roster.station_id,
                            f"extension:{asn.id}:{asn.extended_minutes}", "Duty hours updated")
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
