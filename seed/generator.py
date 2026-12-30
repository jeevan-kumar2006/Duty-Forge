"""Deterministic 4-station synthetic seed generator for Duty Forge PS 1.

Usage:
    python -m seed.generator --apply
    python -m seed.generator --reset --apply
"""
from __future__ import annotations

import argparse
import asyncio
import random
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.audit import append_audit
from backend.app.core.config import settings
from backend.app.core.db import SessionLocal, engine
from backend.app.core.security import encrypt_pii, hash_password
from backend.app.models import (
    AppUser,
    Approval,
    Assignment,
    Attendance,
    AuditLog,
    BandobastEvent,
    Base,
    Broadcast,
    CaseHeadCount,
    CoffCredit,
    ContinuityPin,
    DayStatus,
    District,
    DominoPlan,
    DriftFlag,
    DutyRequirement,
    DutyTemplate,
    HarvestDraw,
    LeaveBalance,
    LeaveRequest,
    Notification,
    Override,
    Personnel,
    PersonnelSkill,
    ReportJob,
    Roster,
    RosterSlot,
    RosterVersion,
    ServiceEvent,
    Station,
    StationCharge,
    StationSanction,
    StatusPeriod,
    StrainLedger,
    Subdivision,
    UnfilledSlot,
    UserScope,
)
from backend.app.schemas.rules import default_rule_config_dict
from backend.app.services.forensics import embed_reason_local

SEED_DIR = Path(__file__).resolve().parent
DEMO_PASSWORD = settings.seed_default_password

FIRST_NAMES_M = [
    ("Ramesh", "ರಮೇಶ್"), ("Suresh", "ಸುರೇಶ್"), ("Mahesh", "ಮಹೇಶ್"), ("Ganesh", "ಗಣೇಶ್"),
    ("Kiran", "ಕಿರಣ್"), ("Prakash", "ಪ್ರಕಾಶ್"), ("Santosh", "ಸಂತೋಷ್"), ("Vinod", "ವಿನೋದ್"),
    ("Manjunath", "ಮಂಜುನಾಥ್"), ("Basavaraj", "ಬಸವರಾಜ್"), ("Naveen", "ನವೀನ್"), ("Arun", "ಅರುಣ್"),
    ("Deepak", "ದೀಪಕ್"), ("Girish", "ಗಿರೀಶ್"), ("Harish", "ಹರೀಶ್"), ("Shankar", "ಶಂಕರ್"),
    ("Chethan", "ಚೇತನ್"), ("Darshan", "ದರ್ಶನ್"), ("Yogesh", "ಯೋಗೇಶ್"), ("Pradeep", "ಪ್ರದೀಪ್"),
]
FIRST_NAMES_F = [
    ("Kavitha", "ಕವಿತಾ"), ("Sunitha", "ಸುನೀತಾ"), ("Anitha", "ಅನಿತಾ"), ("Rekha", "ರೇಖಾ"),
    ("Meghana", "ಮೇಘನಾ"), ("Lakshmi", "ಲಕ್ಷ್ಮಿ"), ("Divya", "ದಿವ್ಯಾ"), ("Swathi", "ಸ್ವಾತಿ"),
]
LAST_NAMES = [
    ("Gowda", "ಗೌಡ"), ("Naik", "ನಾಯಕ್"), ("Shetty", "ಶೆಟ್ಟಿ"), ("Hegde", "ಹೆಗ್ಡೆ"),
    ("Kulkarni", "ಕುಲಕರ್ಣಿ"), ("Bhat", "ಭಟ್"), ("Rao", "ರಾವ್"), ("Patil", "ಪಾಟೀಲ್"),
    ("Acharya", "ಆಚಾರ್ಯ"), ("Joshi", "ಜೋಶಿ"), ("Nair", "ನಾಯರ್"), ("Poojary", "ಪೂಜಾರಿ"),
]

# Standard Duty Templates aligned with Page 6 & engine RuleConfig
DUTY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "code": "SHO_D", "name_en": "Day SHO", "name_kn": "ಹಗಲು ಠಾಣಾಧಿಕಾರಿ",
        "category": "STATION", "criticality": "CRITICAL_HANDOVER",
        "start_t": time(8, 0), "end_t": time(20, 0), "is_night": False, "strain_su": 1.2,
        "allowed_ranks": ["PI", "PSI", "ASI", "HC"], "skill_req": [], "handover_chain": "SHO", "priority": 95,
    },
    {
        "code": "SHO_N", "name_en": "Night SHO", "name_kn": "ರಾತ್ರಿ ಠಾಣಾಧಿಕಾರಿ",
        "category": "STATION", "criticality": "CRITICAL_HANDOVER",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 2.0,
        "allowed_ranks": ["PSI", "ASI", "HC"], "skill_req": [], "handover_chain": "SHO", "priority": 95,
    },
    {
        "code": "SENTRY_D", "name_en": "Day Sentry", "name_kn": "ಹಗಲು ಸೆಂಟ್ರಿ",
        "category": "STATION", "criticality": "CRITICAL_HANDOVER",
        "start_t": time(8, 0), "end_t": time(20, 0), "is_night": False, "strain_su": 1.5,
        "allowed_ranks": ["PC"], "skill_req": [], "handover_chain": "SENTRY", "priority": 92,
    },
    {
        "code": "SENTRY_N", "name_en": "Night Sentry", "name_kn": "ರಾತ್ರಿ ಸೆಂಟ್ರಿ",
        "category": "STATION", "criticality": "CRITICAL_HANDOVER",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 2.5,
        "allowed_ranks": ["PC"], "skill_req": [], "handover_chain": "SENTRY", "priority": 92,
    },
    {
        "code": "ERSS", "name_en": "ERSS-112 Patrol", "name_kn": "ERSS-112 ಗಸ್ತು",
        "category": "BEAT_PATROL", "criticality": "CRITICAL_HANDOVER",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 2.5,
        "allowed_ranks": ["PC", "HC"], "skill_req": ["DRIVER"], "handover_chain": "ERSS", "priority": 90,
        "composition": {
            "members": [
                {"role": "LEAD", "ranks": ["PC", "HC"], "skills": ["DRIVER"]},
                {"role": "PARTNER", "ranks": ["HC", "PC"]},
            ]
        },
    },
    {
        "code": "NB1", "name_en": "Night Beat 1 & 2", "name_kn": "ರಾತ್ರಿ ಬೀಟ್ 1 & 2",
        "category": "BEAT_PATROL", "criticality": "PAIRED",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 3.0,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "priority": 80,
        "composition": {
            "members": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ]
        },
    },
    {
        "code": "NB3", "name_en": "Night Beat 3 & 4", "name_kn": "ರಾತ್ರಿ ಬೀಟ್ 3 & 4",
        "category": "BEAT_PATROL", "criticality": "PAIRED",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 3.0,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "priority": 80,
        "composition": {
            "members": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ]
        },
    },
    {
        "code": "NB4", "name_en": "Night Beat 4", "name_kn": "ರಾತ್ರಿ ಬೀಟ್ 4",
        "category": "BEAT_PATROL", "criticality": "PAIRED",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 3.0,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "priority": 78,
        "composition": {
            "members": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ]
        },
    },
    {
        "code": "COURT", "name_en": "Court Duty", "name_kn": "ನ್ಯಾಯಾಲಯ ಕರ್ತವ್ಯ",
        "category": "COURT", "criticality": "STATUTORY",
        "start_t": time(9, 0), "end_t": time(17, 0), "is_night": False, "strain_su": 1.0,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "court_scaling": True, "priority": 85,
    },
    {
        "code": "PROCESS", "name_en": "Process / Summons", "name_kn": "ಪ್ರೋಸೆಸ್ / ಸಮನ್ಸ್",
        "category": "COURT", "criticality": "STATUTORY",
        "start_t": time(8, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 1.0,
        "allowed_ranks": ["HC", "PC"], "skill_req": [], "priority": 75,
    },
    {
        "code": "TRAFFIC_CTRL", "name_en": "Traffic Junction Control", "name_kn": "ಸಂಚಾರ ನಿಯಂತ್ರಣ",
        "category": "TRAFFIC", "criticality": "GENERAL",
        "start_t": time(8, 0), "end_t": time(16, 0), "is_night": False, "strain_su": 1.2,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "priority": 62,
    },
    {
        "code": "TRAINING_DRILL", "name_en": "Station Training / Parade", "name_kn": "ತರಬೇತಿ / ಪರೇಡ್",
        "category": "TRAINING", "criticality": "GENERAL",
        "start_t": time(7, 0), "end_t": time(13, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["PC", "HC", "ASI"], "skill_req": [], "priority": 55,
    },
    {
        "code": "VIP_BANDOBAST", "name_en": "Special / VIP Bandobast", "name_kn": "ವಿಶೇಷ ಬಂದೋಬಸ್ತ್",
        "category": "SPL_EMERGENCY", "criticality": "STATUTORY",
        "start_t": time(6, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 2.0,
        "allowed_ranks": ["PSI", "ASI", "HC", "PC"], "skill_req": [], "priority": 88,
    },
    {
        "code": "AKKA_PADE", "name_en": "Akka Pade (Women Patrol)", "name_kn": "ಅಕ್ಕ ಪಡೆ",
        "category": "BEAT_PATROL", "criticality": "STATUTORY",
        "start_t": time(9, 0), "end_t": time(19, 0), "is_night": False, "strain_su": 1.2,
        "allowed_ranks": ["ASI", "HC", "PC"], "skill_req": [], "gender_req": "F", "priority": 82,
    },
    {
        "code": "DAY_SECTOR", "name_en": "Day Sector Duty", "name_kn": "ಹಗಲು ಸೆಕ್ಟರ್ ಕರ್ತವ್ಯ",
        "category": "BEAT_PATROL", "criticality": "GENERAL",
        "start_t": time(8, 0), "end_t": time(20, 0), "is_night": False, "strain_su": 1.2,
        "allowed_ranks": ["ASI", "HC", "PC"], "skill_req": [], "priority": 60,
    },
    {
        "code": "PETITION", "name_en": "Petition Enquiry", "name_kn": "ಅರ್ಜಿ ವಿಚಾರಣೆ",
        "category": "INVESTIGATION", "criticality": "GENERAL",
        "start_t": time(9, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 1.0,
        "allowed_ranks": ["ASI", "HC"], "skill_req": [], "priority": 55,
    },
    {
        "code": "SW_ASW", "name_en": "Station Writer / ASW", "name_kn": "ಠಾಣಾ ಬರಹಗಾರ",
        "category": "STATION", "criticality": "PINNED",
        "start_t": time(8, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["HC", "PC"], "skill_req": ["SW"], "priority": 88,
    },
    {
        "code": "SB", "name_en": "Special Branch", "name_kn": "ವಿಶೇಷ ವಿಭಾಗ (SB)",
        "category": "INVESTIGATION", "criticality": "PINNED",
        "start_t": time(9, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["HC", "PC"], "skill_req": ["SB"], "priority": 88,
    },
    {
        "code": "COMPUTER", "name_en": "Computer / CCTNS Desk", "name_kn": "ಕಂಪ್ಯೂಟರ್ / CCTNS",
        "category": "STATION", "criticality": "PINNED",
        "start_t": time(9, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["HC", "PC"], "skill_req": ["COMPUTER"], "priority": 88,
    },
    {
        "code": "LO_ASST", "name_en": "I&O Assistant", "name_kn": "ತನಿಖೆ ಮತ್ತು ಸುವ್ಯವಸ್ಥೆ ಸಹಾಯಕ",
        "category": "STATION", "criticality": "PINNED",
        "start_t": time(9, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["HC", "PC"], "skill_req": ["LO"], "priority": 85,
    },
    {
        "code": "CRIME_SQUAD", "name_en": "Crime Duty", "name_kn": "ಅಪರಾಧ ಕರ್ತವ್ಯ",
        "category": "INVESTIGATION", "criticality": "GENERAL",
        "start_t": time(9, 0), "end_t": time(19, 0), "is_night": False, "strain_su": 1.0,
        "allowed_ranks": ["PC", "HC"], "skill_req": ["CRIME"], "priority": 65,
    },
    {
        "code": "GM_BEAT", "name_en": "G/M Beat (Night)", "name_kn": "ಜಿ/ಎಂ ಬೀಟ್",
        "category": "BEAT_PATROL", "criticality": "GENERAL",
        "start_t": time(20, 0), "end_t": time(8, 0), "is_night": True, "strain_su": 1.5,
        "allowed_ranks": ["HC", "PC"], "skill_req": [], "priority": 60,
    },
    {
        "code": "WIC", "name_en": "W/C & Women Help Desk", "name_kn": "ಮಹಿಳಾ ಸಹಾಯವಾಣಿ",
        "category": "STATION", "criticality": "GENERAL",
        "start_t": time(9, 0), "end_t": time(18, 0), "is_night": False, "strain_su": 0.8,
        "allowed_ranks": ["PC", "HC"], "skill_req": [], "gender_req": "F", "priority": 62,
    },
]


def _pick_name(rng: random.Random, gender: str) -> Tuple[str, str]:
    f_en, f_kn = rng.choice(FIRST_NAMES_F if gender == "F" else FIRST_NAMES_M)
    l_en, l_kn = rng.choice(LAST_NAMES)
    return f"{f_en} {l_en}", f"{f_kn} {l_kn}"


def _format_label(rank: str, gender: str, cadre: str, belt_no: str) -> str:
    if rank == "HG":
        return f"WHG-{belt_no}" if gender == "F" else f"HG-{belt_no}"
    if gender == "F" and rank in {"ASI", "HC", "PC"}:
        return f"W{rank}-{belt_no}"
    if cadre == "CIVIL" and rank in {"HC", "PC"}:
        return f"{rank}-{belt_no}"
    return f"{rank}-{belt_no}"


async def seed_database(db: AsyncSession, *, reset: bool = False) -> Dict[str, Any]:
    """Seed all 4 stations, Vinobanagar p.6 exact ground truth + D1-D4, Tunga Nagar anomaly, users."""
    rng = random.Random(2026)

    if reset:
        from backend.app.models.incidents import Incident, IncidentEvent
        for model in [
            IncidentEvent, Incident,
            ReportJob, Broadcast, Notification, HarvestDraw, BandobastEvent,
            DominoPlan, StrainLedger, DriftFlag, DayStatus, Override, Approval,
            UnfilledSlot, Assignment, RosterSlot, RosterVersion, Roster,
            DutyRequirement, CoffCredit, LeaveRequest, LeaveBalance, Attendance,
            StatusPeriod, StationCharge, ContinuityPin, ServiceEvent, PersonnelSkill,
            UserScope, AppUser, Personnel, DutyTemplate, CaseHeadCount,
            StationSanction, Station, Subdivision, District,
        ]:
            await db.execute(delete(model))
        await db.commit()
    else:
        existing = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
        if existing is not None:
            return {"skipped": True, "reason": "Already seeded"}

    p6_data = yaml.safe_load((SEED_DIR / "vinobanagar_p6.yaml").read_text(encoding="utf-8"))
    st_data = yaml.safe_load((SEED_DIR / "stations.yaml").read_text(encoding="utf-8"))
    board_date = date.fromisoformat(p6_data["station"]["board_date"])
    demo_pwd_hash = hash_password(DEMO_PASSWORD)

    # District & Subdivisions
    dist = District(name_en=st_data["district"]["name_en"], name_kn=st_data["district"]["name_kn"])
    db.add(dist)
    await db.flush()

    subdiv_map: Dict[str, Subdivision] = {}
    for sd in st_data["subdivisions"]:
        row = Subdivision(district_id=dist.id, name_en=sd["name_en"], name_kn=sd["name_kn"])
        db.add(row)
        await db.flush()
        subdiv_map[sd["code"]] = row

    # Global duty templates (station_id = None)
    tpl_map: Dict[str, DutyTemplate] = {}
    for td in DUTY_TEMPLATES:
        tpl = DutyTemplate(
            station_id=None,
            code=td["code"],
            name_en=td["name_en"],
            name_kn=td["name_kn"],
            category=td["category"],
            criticality=td["criticality"],
            start_t=td["start_t"],
            end_t=td["end_t"],
            is_night=td["is_night"],
            strain_su=Decimal(str(td["strain_su"])),
            allowed_ranks=td["allowed_ranks"],
            skill_req=td.get("skill_req", []),
            gender_req=td.get("gender_req"),
            composition=td.get("composition"),
            court_scaling=td.get("court_scaling", False),
            handover_chain=td.get("handover_chain"),
            priority=td.get("priority", 50),
        )
        db.add(tpl)
        await db.flush()
        tpl_map[tpl.code] = tpl

    stations_by_code: Dict[str, Station] = {}
    people_by_station_ref: Dict[str, Personnel] = {}
    summary_counts: Dict[str, Any] = {}

    # 1. Seed Vinobanagar exact Page 6 ground truth
    vb_info = p6_data["station"]
    vb = Station(
        subdivision_id=subdiv_map[vb_info["subdivision"]].id,
        code=vb_info["code"],
        name_en=vb_info["name_en"],
        name_kn=vb_info["name_kn"],
        latitude=vb_info["demo_point"][0], longitude=vb_info["demo_point"][1], location_source="synthetic",
        rule_config_json=default_rule_config_dict(),
        rule_config_version=1,
    )
    db.add(vb)
    await db.flush()
    stations_by_code[vb.code] = vb

    for rank, s_val in p6_data["sanctioned"].items():
        db.add(StationSanction(station_id=vb.id, rank=rank, sanctioned=int(s_val)))

    for head, n_val in p6_data["cases"].items():
        db.add(CaseHeadCount(station_id=vb.id, on_date=board_date, head=head, n=int(n_val)))

    vb_people: List[Personnel] = []
    for p_def in p6_data["personnel"]:
        yrs = rng.randint(2, 22)
        p = Personnel(
            station_id=vb.id,
            belt_no=str(p_def["belt_no"]),
            official_id=f"SMG-VBN-{p_def['rank']}-{p_def['belt_no']}",
            name_en=p_def["name_en"],
            name_kn=p_def.get("name_kn"),
            rank=p_def["rank"],
            gender=p_def["gender"],
            cadre=p_def["cadre"],
            is_auxiliary=False,
            doj=board_date - timedelta(days=365 * yrs),
            phone_enc=encrypt_pii(f"98450{rng.randint(10000, 99999)}"),
            address_enc=encrypt_pii(f"Quarter {rng.randint(1, 48)}, Vinobanagar, Shivamogga"),
            active=True,
            display_label=p_def["label"],
        )
        db.add(p)
        await db.flush()
        for sk in p_def.get("skills", []):
            db.add(PersonnelSkill(personnel_id=p.id, skill=sk))
        # Leave balance
        db.add(LeaveBalance(personnel_id=p.id, year=2026, kind="CL", credit=Decimal("15.0"), used=Decimal(str(rng.randint(1, 5)))))
        db.add(LeaveBalance(personnel_id=p.id, year=2026, kind="EL", credit=Decimal("30.0"), used=Decimal(str(rng.randint(0, 6)))))
        db.add(LeaveBalance(personnel_id=p.id, year=2026, kind="C_OFF", credit=Decimal("2.0"), used=Decimal("0.0")))
        people_by_station_ref[f"VBN:{p.rank}:{p.belt_no}"] = p
        vb_people.append(p)

    # Auxiliary HG pool for Vinobanagar
    for h_def in p6_data["auxiliary_hg"]:
        p = Personnel(
            station_id=vb.id,
            belt_no=str(h_def["belt_no"]),
            official_id=f"SMG-VBN-HG-{h_def['belt_no']}",
            name_en=h_def["name_en"],
            name_kn=h_def.get("name_kn"),
            rank="HG",
            gender=h_def["gender"],
            cadre="AUX",
            is_auxiliary=True,
            doj=board_date - timedelta(days=365 * rng.randint(2, 10)),
            active=True,
            display_label=h_def["label"],
        )
        db.add(p)
        await db.flush()
        people_by_station_ref[f"VBN:HG:{p.belt_no}"] = p

    # Pins
    for post_code, refs in p6_data["pins"].items():
        for idx, ref in enumerate(refs, start=1):
            p = people_by_station_ref.get(f"VBN:{ref}")
            if p:
                db.add(ContinuityPin(station_id=vb.id, post_code=post_code, personnel_id=p.id, role="ANCHOR", ord=idx))

    # Station charge: Acting PSI-1 (active across both board_date and current demo date)
    psi1 = people_by_station_ref.get("VBN:PSI:PSI-1")
    if psi1:
        charge_start_d = min(board_date - timedelta(days=2), date.today() - timedelta(days=2))
        charge_end_d = max(board_date + timedelta(days=14), date.today() + timedelta(days=14))
        db.add(
            StationCharge(
                station_id=vb.id,
                personnel_id=psi1.id,
                acting=True,
                during_start=datetime.combine(charge_start_d, time(0, 0), tzinfo=timezone.utc),
                during_end=datetime.combine(charge_end_d, time(23, 59), tzinfo=timezone.utc),
                note=p6_data["supervision"]["acting_note"],
            )
        )

    # Page 6 status periods
    for st_def in p6_data["statuses"]:
        p = people_by_station_ref.get(f"VBN:{st_def['ref']}")
        if p:
            db.add(
                StatusPeriod(
                    personnel_id=p.id,
                    status=st_def["status"],
                    during_start=datetime.combine(board_date, time(0, 0), tzinfo=timezone.utc),
                    during_end=datetime.combine(board_date, time(23, 59), tzinfo=timezone.utc),
                    location=st_def.get("location"),
                    out_station=bool(st_def.get("out_station", False)),
                    source="SEED_P6",
                )
            )

    # Page 6 roll-call attendance
    for ref in p6_data["rollcall_pool"]:
        p = people_by_station_ref.get(f"VBN:{ref}")
        if p:
            db.add(
                Attendance(
                    personnel_id=p.id,
                    on_date=board_date,
                    rollcall_at=datetime.combine(board_date, time(8, 0), tzinfo=timezone.utc),
                    present=True,
                )
            )

    # Page 6 observed drift flags D1–D4
    for dr in p6_data["drifts"]:
        p = people_by_station_ref.get(f"VBN:{dr['ref']}")
        db.add(
            DriftFlag(
                station_id=vb.id,
                block_start=datetime.combine(board_date, time(8, 0), tzinfo=timezone.utc),
                code=dr["code"],
                kind=dr["kind"],
                personnel_id=p.id if p else None,
                detail=dr["detail"],
            )
        )

    # Duty requirements for Vinobanagar (week starting board_date)
    vb_reqs = [
        ("SHO_D", 1, 95), ("SHO_N", 1, 95), ("SENTRY_D", 1, 92), ("SENTRY_N", 1, 92),
        ("ERSS", 1, 90), ("NB1", 1, 80), ("NB3", 1, 80), ("COURT", 2, 85),
        ("PROCESS", 1, 75), ("AKKA_PADE", 1, 82), ("DAY_SECTOR", 2, 60),
        ("PETITION", 1, 55), ("SW_ASW", 1, 88), ("SB", 1, 88), ("COMPUTER", 1, 88),
        ("LO_ASST", 1, 85), ("CRIME_SQUAD", 1, 65),
    ]
    for tpl_code, hc, prio in vb_reqs:
        db.add(
            DutyRequirement(
                station_id=vb.id,
                template_id=tpl_map[tpl_code].id,
                start_date=board_date,
                end_date=board_date + timedelta(days=30),
                dow=[0, 1, 2, 3, 4, 5, 6],
                headcount=hc,
                priority=prio,
            )
        )

    # 28-day strain history for Vinobanagar
    for p in vb_people:
        decayed = 0.0
        for d_off in range(28, 0, -1):
            d = board_date - timedelta(days=d_off)
            su = round(rng.uniform(0.8, 2.5), 2)
            nights = 1 if rng.random() < 0.2 else 0
            decayed = round(decayed * 0.9 + su, 2)
            db.add(StrainLedger(personnel_id=p.id, on_date=d, su=Decimal(str(su)), nights=nights, decayed=Decimal(str(decayed))))

    # Pending leave request for Vinobanagar PC-1133 (demo step 2:15 shockwave pre-flight)
    pc1133 = people_by_station_ref.get("VBN:PC:1133")
    if pc1133:
        db.add(
            LeaveRequest(
                personnel_id=pc1133.id,
                kind="CL",
                start_date=board_date + timedelta(days=1),
                end_date=board_date + timedelta(days=2),
                state="PENDING",
                reason="Family medical appointment in Bhadravathi",
                created_at=datetime.now(timezone.utc),
            )
        )

    summary_counts["VINOBANAGAR"] = {
        "regular": len(vb_people),
        "hg": len(p6_data["auxiliary_hg"]),
        "drifts": len(p6_data["drifts"]),
    }

    # 2. Seed Doddapete (surplus), Kote (shortage), Tunga Nagar (forensics anomaly)
    for s_cfg in st_data["stations"]:
        st = Station(
            subdivision_id=subdiv_map[s_cfg["subdivision"]].id,
            code=s_cfg["code"],
            name_en=s_cfg["name_en"],
            name_kn=s_cfg["name_kn"],
            latitude=s_cfg["demo_point"][0], longitude=s_cfg["demo_point"][1], location_source="synthetic",
            rule_config_json=default_rule_config_dict(),
            rule_config_version=1,
        )
        db.add(st)
        await db.flush()
        stations_by_code[st.code] = st

        for rank, s_val in s_cfg["sanctioned"].items():
            db.add(StationSanction(station_id=st.id, rank=rank, sanctioned=int(s_val)))
        for head in ("FIR", "UDR", "KP_ACT", "DP", "FA"):
            db.add(CaseHeadCount(station_id=st.id, on_date=board_date, head=head, n=rng.randint(4, 120)))

        st_people: List[Personnel] = []
        prefix = st.code[:3]
        pc_belt_start = 2200 if st.code == "TUNGA_NAGAR" else (3000 if st.code == "DODDAPETE" else 4000)

        for rank, count in s_cfg["actual"].items():
            for i in range(int(count)):
                if st.code == "TUNGA_NAGAR" and rank == "PC":
                    # Ensure PC-2207 and PC-2231 exist explicitly without collisions!
                    if i == 0:
                        belt = "2207"
                    elif i == 1:
                        belt = "2231"
                    else:
                        belt = str(2240 + i)
                elif rank == "PC":
                    belt = str(pc_belt_start + i + 1)
                elif rank == "HC":
                    belt = str(500 + (st.id * 50) + i + 1)
                elif rank == "ASI":
                    belt = f"A{i + 1}"
                elif rank == "PSI":
                    belt = f"PSI-{i + 1}"
                else:
                    belt = "01"

                gender = "F" if (rank in {"PC", "HC"} and i % 6 == 4) else "M"
                name_en, name_kn = _pick_name(rng, gender)
                skills: List[str] = []
                if rank in {"PC", "HC"}:
                    if i % 4 == 0:
                        skills.append("DRIVER")
                    if i % 5 == 0:
                        skills.append("CCTNS")
                    if i % 7 == 0:
                        skills.append("CRIME")
                if rank == "HC" and i == 0:
                    skills.extend(["SW", "COMPUTER"])
                if rank == "HC" and i == 1:
                    skills.append("SB")
                skills = list(dict.fromkeys(skills))

                p = Personnel(
                    station_id=st.id,
                    belt_no=belt,
                    official_id=f"SMG-{prefix}-{rank}-{belt}",
                    name_en=name_en,
                    name_kn=name_kn,
                    rank=rank,
                    gender=gender,
                    cadre="CIVIL",
                    is_auxiliary=False,
                    doj=board_date - timedelta(days=365 * rng.randint(2, 20)),
                    phone_enc=encrypt_pii(f"98450{rng.randint(10000, 99999)}"),
                    active=True,
                    display_label=_format_label(rank, gender, "CIVIL", belt),
                )
                db.add(p)
                await db.flush()
                for sk in skills:
                    db.add(PersonnelSkill(personnel_id=p.id, skill=sk))
                db.add(LeaveBalance(personnel_id=p.id, year=2026, kind="CL", credit=Decimal("15.0"), used=Decimal(str(rng.randint(0, 4)))))
                db.add(LeaveBalance(personnel_id=p.id, year=2026, kind="EL", credit=Decimal("30.0"), used=Decimal(str(rng.randint(0, 5)))))
                people_by_station_ref[f"{st.code}:{rank}:{belt}"] = p
                st_people.append(p)

        # Auxiliary HG pool
        for h_i in range(int(s_cfg["hg_count"])):
            belt = str(700 + st.id * 10 + h_i)
            gender = "F" if h_i == int(s_cfg["hg_count"]) - 1 else "M"
            name_en, name_kn = _pick_name(rng, gender)
            hg = Personnel(
                station_id=st.id,
                belt_no=belt,
                official_id=f"SMG-{prefix}-HG-{belt}",
                name_en=name_en,
                name_kn=name_kn,
                rank="HG",
                gender=gender,
                cadre="AUX",
                is_auxiliary=True,
                doj=board_date - timedelta(days=365 * rng.randint(1, 8)),
                active=True,
                display_label=f"{'WHG' if gender == 'F' else 'HG'}-{belt}",
            )
            db.add(hg)
            await db.flush()

        # Duty requirements
        if st.code == "DODDAPETE":
            reqs = [("SHO_D", 1, 95), ("SHO_N", 1, 95), ("SENTRY_D", 1, 92), ("SENTRY_N", 1, 92), ("ERSS", 1, 90), ("NB1", 1, 80)]
        elif st.code == "KOTE":
            # Heavy requirements relative to actual strength -> unfilled NB4 & Day Sector funnel!
            reqs = [
                ("SHO_D", 1, 95), ("SHO_N", 1, 95), ("SENTRY_D", 1, 92), ("SENTRY_N", 1, 92),
                ("ERSS", 1, 90), ("NB1", 1, 80), ("NB3", 1, 80), ("NB4", 1, 78),
                ("COURT", 2, 85), ("DAY_SECTOR", 4, 60), ("CRIME_SQUAD", 2, 65),
            ]
        else:
            reqs = [("SHO_D", 1, 95), ("SHO_N", 1, 95), ("SENTRY_D", 1, 92), ("SENTRY_N", 1, 92), ("ERSS", 1, 90), ("NB1", 1, 80), ("DAY_SECTOR", 2, 60)]
        for tpl_code, hc, prio in reqs:
            db.add(
                DutyRequirement(
                    station_id=st.id,
                    template_id=tpl_map[tpl_code].id,
                    start_date=board_date,
                    end_date=board_date + timedelta(days=30),
                    dow=[0, 1, 2, 3, 4, 5, 6],
                    headcount=hc,
                    priority=prio,
                )
            )

        # Scenario statuses (Kote 2 CL + 1 TRAINING, etc.)
        pcs = [p for p in st_people if p.rank == "PC"]
        for li in range(int(s_cfg.get("leave_count", 0))):
            if li < len(pcs):
                db.add(
                    StatusPeriod(
                        personnel_id=pcs[li].id,
                        status="CL",
                        during_start=datetime.combine(board_date, time(0, 0), tzinfo=timezone.utc),
                        during_end=datetime.combine(board_date + timedelta(days=3), time(23, 59), tzinfo=timezone.utc),
                        location="Home",
                        source="SEED_SCENARIO",
                    )
                )
        for ti in range(int(s_cfg.get("training_count", 0))):
            idx = int(s_cfg.get("leave_count", 0)) + ti
            if idx < len(pcs):
                db.add(
                    StatusPeriod(
                        personnel_id=pcs[idx].id,
                        status="TRAINING",
                        during_start=datetime.combine(board_date, time(0, 0), tzinfo=timezone.utc),
                        during_end=datetime.combine(board_date + timedelta(days=5), time(23, 59), tzinfo=timezone.utc),
                        location="PTS Mysuru",
                        out_station=True,
                        source="SEED_SCENARIO",
                    )
                )

        # 28-day strain history
        for p in st_people:
            decayed = 0.0
            for d_off in range(28, 0, -1):
                d = board_date - timedelta(days=d_off)
                su = round(rng.uniform(0.8, 2.2), 2)
                if st.code == "TUNGA_NAGAR" and p.belt_no == "2207":
                    su = round(rng.uniform(0.4, 0.9), 2)
                elif st.code == "TUNGA_NAGAR" and p.belt_no == "2231":
                    su = round(rng.uniform(2.8, 3.8), 2)
                nights = 1 if (st.code == "TUNGA_NAGAR" and p.belt_no == "2231" and d_off % 3 == 0) else (1 if rng.random() < 0.15 else 0)
                decayed = round(decayed * 0.9 + su, 2)
                db.add(StrainLedger(personnel_id=p.id, on_date=d, su=Decimal(str(su)), nights=nights, decayed=Decimal(str(decayed))))

        # Tunga Nagar 60-day override anomaly (PC-2207 relieved 11x, PC-2231 absorbs)
        if st.code == "TUNGA_NAGAR":
            anom = s_cfg["anomaly"]
            pc2207 = people_by_station_ref.get("TUNGA_NAGAR:PC:2207")
            pc2231 = people_by_station_ref.get("TUNGA_NAGAR:PC:2231")
            if pc2207 and pc2231:
                for k in range(int(anom["removals"])):
                    reason_txt = anom["vague_reasons"][k % len(anom["vague_reasons"])]
                    db.add(
                        Override(
                            station_id=st.id,
                            action="SWAP",
                            removed_personnel=pc2207.id,
                            added_personnel=pc2231.id,
                            actor="tunga-sho-seed",
                            reason_code="ADMIN_ORDER",
                            reason_text=reason_txt,
                            burden_su_added=Decimal("3.75"),
                            burden_su_removed=Decimal("3.75"),
                            gates_violated=[],
                            reason_vec=embed_reason_local(reason_txt),
                            at=datetime.now(timezone.utc) - timedelta(days=4 * k + 1),
                        )
                    )

        summary_counts[st.code] = {"regular": len(st_people), "hg": s_cfg["hg_count"]}

    # 3. Seed one account per role (password: Demo@2026)
    urban_id = subdiv_map["SHIVAMOGGA_URBAN"].id
    accounts: List[Tuple[str, str, str, Optional[str], Dict[str, Any]]] = [
        ("sp", "SP", "SP Shivamogga District", None, {"district_id": dist.id}),
        ("dysp", "DYSP", "DySP Urban Sub-Division", None, {"subdivision_id": urban_id}),
        ("dcrb", "DCRB", "DCRB Officer", None, {"district_id": dist.id}),
        ("sho", "SHO", "PI / SHO Vinobanagar", people_by_station_ref.get("VBN:PI:01").id if "VBN:PI:01" in people_by_station_ref else None, {"station_id": vb.id}),
        ("acting_psi", "ACTING_PSI", "Acting PSI-1 (IO) Vinobanagar", psi1.id if psi1 else None, {"station_id": vb.id}),
        ("sw", "SW", "Station Writer Vinobanagar", people_by_station_ref.get("VBN:HC:06").id if "VBN:HC:06" in people_by_station_ref else None, {"station_id": vb.id}),
        ("asw", "ASW", "ASW Vinobanagar", people_by_station_ref.get("VBN:PC:1266").id if "VBN:PC:1266" in people_by_station_ref else None, {"station_id": vb.id}),
        ("pc1074", "PERSONNEL", "PC-1074 Vinay Gowda", people_by_station_ref.get("VBN:PC:1074").id if "VBN:PC:1074" in people_by_station_ref else None, {"station_id": vb.id}),
        ("pc1073", "PERSONNEL", "PC-1073 Pradeep Naik", people_by_station_ref.get("VBN:PC:1073").id if "VBN:PC:1073" in people_by_station_ref else None, {"station_id": vb.id}),
        ("pc1129", "PERSONNEL", "PC-1129 Kiran Shetty", people_by_station_ref.get("VBN:PC:1129").id if "VBN:PC:1129" in people_by_station_ref else None, {"station_id": vb.id}),
        ("pc1582", "PERSONNEL", "WPC-1582 Anitha Hegde", people_by_station_ref.get("VBN:PC:1582").id if "VBN:PC:1582" in people_by_station_ref else None, {"station_id": vb.id}),
        ("sysadmin", "SYSADMIN", "System Administrator", None, {"district_id": dist.id}),
    ]
    for uname, role, dname, pid, scope in accounts:
        u = AppUser(username=uname, pwd_argon2=demo_pwd_hash, role=role, display_name=dname, personnel_id=pid)
        db.add(u)
        await db.flush()
        db.add(
            UserScope(
                user_id=u.id,
                station_id=scope.get("station_id"),
                subdivision_id=scope.get("subdivision_id"),
                district_id=scope.get("district_id"),
            )
        )

    # Seed initial broadcast & audit entry
    db.add(
        Broadcast(
            station_id=vb.id,
            author="sw",
            body_en="Morning roll-call at 08:00 sharp. Verify D1-D4 board drift flags before publishing weekly roster.",
            body_kn="ಬೆಳಗಿನ ಹಾಜರಾತಿ ಸರಿಯಾಗಿ 08:00 ಕ್ಕೆ. ಸಾಪ್ತಾಹಿಕ ಕರ್ತವ್ಯ ಪಟ್ಟಿ ಪ್ರಕಟಿಸುವ ಮೊದಲು D1-D4 ವ್ಯತ್ಯಾಸಗಳನ್ನು ಪರಿಶೀಲಿಸಿ.",
            at=datetime.now(timezone.utc),
        )
    )
    await append_audit(
        db,
        action="SEED_INITIALIZE",
        entity="system",
        entity_id="district:shivamogga",
        actor="system",
        actor_role="SYSADMIN",
        after={"stations": list(stations_by_code.keys()), "seed_rng": 2026},
    )
    await db.commit()
    return {"skipped": False, "stations": summary_counts, "users": [a[0] for a in accounts]}


async def fill_demo_locations(db: AsyncSession) -> None:
    """Fill only missing points in an existing synthetic district."""
    vb = yaml.safe_load((SEED_DIR / "vinobanagar_p6.yaml").read_text(encoding="utf-8"))["station"]
    others = yaml.safe_load((SEED_DIR / "stations.yaml").read_text(encoding="utf-8"))["stations"]
    fixtures = {s["code"]: s for s in [vb, *others]}
    for station in await db.scalars(select(Station).where(Station.latitude.is_(None),
                                                        Station.longitude.is_(None),
                                                        Station.location_source.is_(None))):
        fixture = fixtures.get(station.code)
        if fixture and fixture["name_en"] == station.name_en:
            station.latitude, station.longitude = fixture["demo_point"]
            station.location_source = "synthetic"


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Seed Duty Forge 4-station synthetic dataset")
    parser.add_argument("--apply", action="store_true", help="Create tables if needed and apply seed")
    parser.add_argument("--reset", action="store_true", help="Clear existing data before seeding")
    args = parser.parse_args()

    if not args.apply:
        print("Use --apply (and optionally --reset) to populate the database.")
        return

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as session:
        res = await seed_database(session, reset=args.reset)
        print("Seed result:", res)


if __name__ == "__main__":
    asyncio.run(_main())
