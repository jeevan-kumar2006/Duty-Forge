"""Shared pytest fixtures for the pure Duty Forge engine test suite."""

from __future__ import annotations

from datetime import datetime, timedelta
import pytest

from engine.rules import RuleConfig
from engine.types import (
    Block,
    HistoryFeatures,
    Officer,
    SlotSpec,
    StationSnapshot,
    StatusSpan,
)

BASE_DT = datetime(2026, 7, 28, 8, 0)  # Tuesday 2026-07-28 08:00


def make_blocks(start: datetime = BASE_DT, days: int = 1) -> tuple[Block, ...]:
    blocks: list[Block] = []
    for d in range(days):
        day_start = start + timedelta(days=d)
        day_end = day_start + timedelta(hours=12)
        night_start = day_end
        night_end = night_start + timedelta(hours=12)
        iso = day_start.date().isoformat()
        blocks.append(
            Block(
                id=f"{iso}_DAY",
                code="DAY",
                start=day_start,
                end=day_end,
                is_night=False,
                date_iso=iso,
            )
        )
        blocks.append(
            Block(
                id=f"{iso}_NIGHT",
                code="NIGHT",
                start=night_start,
                end=night_end,
                is_night=True,
                date_iso=iso,
            )
        )
    return tuple(blocks)


def make_officer(
    oid: str,
    rank: str = "PC",
    *,
    gender: str = "M",
    cadre: str = "CIVIL",
    aux: bool = False,
    skills: frozenset[str] = frozenset(),
    service_yrs: float = 5.0,
    pins: dict[str, str] | None = None,
    pin_order: dict[str, int] | None = None,
    su_28d: float = 10.0,
    nights_28d: int = 2,
    consec_nights: int = 0,
    nights_7d: int = 0,
    last_shift_end: datetime | None = None,
    last_night_end: datetime | None = None,
    repeats: dict[str, int] | None = None,
    coff_escrow: int = 0,
    override_burden: float = 0.0,
    statuses: tuple[StatusSpan, ...] = (),
    belt_no: str | None = None,
    station_id: int = 1,
    woffs_in_7d: int = 1,
    weekly_off_due: bool = False,
) -> Officer:
    return Officer(
        id=oid,
        rank=rank,
        gender=gender,
        cadre=cadre,
        aux=aux or (rank == "HG"),
        skills=skills,
        service_yrs=service_yrs,
        pins=pins or {},
        pin_order=pin_order or {},
        history=HistoryFeatures(
            su_28d=su_28d,
            decayed_su=su_28d,
            nights_28d=nights_28d,
            consec_nights=consec_nights,
            nights_7d=nights_7d,
            last_shift_end=last_shift_end,
            last_night_end=last_night_end,
            repeats=repeats or {},
            coff_escrow=coff_escrow,
            override_burden=override_burden,
            woffs_in_7d=woffs_in_7d,
            weekly_off_due=weekly_off_due,
        ),
        statuses=statuses,
        belt_no=belt_no or oid,
        name=oid,
        station_id=station_id,
    )


def make_station_60(station_id: int = 1, days: int = 3, *, surplus: bool = False) -> StationSnapshot:
    """Build a realistic 60-officer (54 regular + 6 HG) station snapshot across `days`."""
    cfg = RuleConfig()
    blocks = make_blocks(BASE_DT, days=days)
    officers: list[Officer] = []

    officers.append(make_officer(f"S{station_id}-PI-1", "PI", service_yrs=18, station_id=station_id))
    for i in range(1, 4):
        officers.append(make_officer(f"S{station_id}-PSI-{i}", "PSI", service_yrs=12, station_id=station_id))
    for i in range(1, 7):
        officers.append(
            make_officer(
                f"S{station_id}-ASI-{i}",
                "ASI",
                gender="F" if i == 6 else "M",
                service_yrs=15,
                station_id=station_id,
            )
        )
    for i in range(1, 16):
        skills = frozenset({"SW"}) if i == 1 else (frozenset({"SB"}) if i == 2 else (frozenset({"CCTNS", "COMPUTER"}) if i == 3 else frozenset()))
        pins = {"SW_ASW": "ANCHOR"} if i == 1 else ({"SB": "ANCHOR"} if i == 2 else ({"COMPUTER": "ANCHOR"} if i == 3 else {}))
        officers.append(
            make_officer(
                f"S{station_id}-HC-{i:02d}",
                "HC",
                gender="F" if i in (3, 14) else "M",
                skills=skills,
                pins=pins,
                su_28d=8.0 + (i % 5) * 2.5,
                nights_28d=i % 4,
                station_id=station_id,
            )
        )
    for i in range(1, 30):
        skills = frozenset({"DRIVER"}) if i <= 8 else (frozenset({"CRIME"}) if i <= 14 else frozenset())
        officers.append(
            make_officer(
                f"S{station_id}-PC-{i:03d}",
                "PC",
                gender="F" if i >= 26 else "M",
                skills=skills,
                su_28d=6.0 + (i % 7) * 2.0,
                nights_28d=i % 5,
                station_id=station_id,
            )
        )
    for i in range(1, 7):
        officers.append(
            make_officer(
                f"S{station_id}-HG-{i:02d}",
                "HG",
                cadre="AUX",
                aux=True,
                gender="F" if i == 6 else "M",
                su_28d=5.0 + i,
                station_id=station_id,
            )
        )

    slots: list[SlotSpec] = []
    for blk in blocks:
        if not blk.is_night:
            slots.extend(
                [
                    SlotSpec(
                        id=f"{blk.id}:SHO_D",
                        tpl_code="SHO_D",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        criticality="CRITICAL_HANDOVER",
                        strain_su=1.2,
                        allowed_ranks=frozenset({"HC", "ASI"}),
                        handover_chain="SHO",
                        priority=95,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:SENTRY_D",
                        tpl_code="SENTRY_D",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        criticality="CRITICAL_HANDOVER",
                        strain_su=1.5,
                        allowed_ranks=frozenset({"PC"}),
                        handover_chain="SENTRY",
                        priority=90,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:ERSS",
                        tpl_code="ERSS",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        criticality="PAIRED",
                        strain_su=2.5,
                        allowed_ranks=frozenset({"PC", "HC"}),
                        skill_req=frozenset({"DRIVER"}),
                        priority=85,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:SW_ASW",
                        tpl_code="SW_ASW",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        criticality="PINNED",
                        strain_su=0.8,
                        allowed_ranks=frozenset({"HC", "PC"}),
                        skill_req=frozenset({"SW"}),
                        priority=88,
                    ),
                ]
            )
            if not surplus:
                slots.extend(
                    [
                        SlotSpec(
                            id=f"{blk.id}:SB",
                            tpl_code="SB",
                            block_id=blk.id,
                            start=blk.start,
                            end=blk.end,
                            criticality="PINNED",
                            strain_su=0.8,
                            allowed_ranks=frozenset({"HC", "PC"}),
                            skill_req=frozenset({"SB"}),
                            priority=87,
                        ),
                        SlotSpec(
                            id=f"{blk.id}:COMPUTER",
                            tpl_code="COMPUTER",
                            block_id=blk.id,
                            start=blk.start,
                            end=blk.end,
                            criticality="PINNED",
                            strain_su=0.8,
                            allowed_ranks=frozenset({"HC", "PC"}),
                            skill_req=frozenset({"CCTNS"}),
                            priority=86,
                        ),
                        SlotSpec(
                            id=f"{blk.id}:COURT",
                            tpl_code="COURT",
                            block_id=blk.id,
                            start=blk.start,
                            end=blk.end,
                            criticality="STATUTORY",
                            strain_su=1.0,
                            allowed_ranks=frozenset({"PC", "HC"}),
                            court_scaling=True,
                            priority=80,
                        ),
                        SlotSpec(
                            id=f"{blk.id}:AKKA_PADE",
                            tpl_code="AKKA_PADE",
                            block_id=blk.id,
                            start=blk.start,
                            end=blk.end,
                            criticality="STATUTORY",
                            strain_su=1.2,
                            allowed_ranks=frozenset({"ASI", "HC", "PC"}),
                            gender_req="F",
                            priority=78,
                        ),
                        SlotSpec(
                            id=f"{blk.id}:DAY_DUTY_1",
                            tpl_code="DAY_DUTY",
                            block_id=blk.id,
                            start=blk.start,
                            end=blk.end,
                            criticality="GENERAL",
                            strain_su=1.0,
                            allowed_ranks=frozenset({"PC", "HC"}),
                            priority=40,
                        ),
                    ]
                )
        else:
            slots.extend(
                [
                    SlotSpec(
                        id=f"{blk.id}:SHO_N",
                        tpl_code="SHO_N",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        is_night=True,
                        criticality="CRITICAL_HANDOVER",
                        strain_su=2.0,
                        allowed_ranks=frozenset({"HC", "ASI"}),
                        handover_chain="SHO",
                        priority=95,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:SENTRY_N",
                        tpl_code="SENTRY_N",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        is_night=True,
                        criticality="CRITICAL_HANDOVER",
                        strain_su=2.5,
                        allowed_ranks=frozenset({"PC"}),
                        handover_chain="SENTRY",
                        priority=92,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:NB1",
                        tpl_code="NB1",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        is_night=True,
                        criticality="PAIRED",
                        strain_su=3.0,
                        allowed_ranks=frozenset({"PC", "HC", "HG"}),
                        priority=80,
                    ),
                    SlotSpec(
                        id=f"{blk.id}:NB2",
                        tpl_code="NB2",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        is_night=True,
                        criticality="PAIRED",
                        strain_su=3.0,
                        allowed_ranks=frozenset({"PC", "HC", "HG"}),
                        priority=79,
                    ),
                ]
            )
            if not surplus:
                slots.append(
                    SlotSpec(
                        id=f"{blk.id}:NB3",
                        tpl_code="NB3",
                        block_id=blk.id,
                        start=blk.start,
                        end=blk.end,
                        is_night=True,
                        criticality="PAIRED",
                        strain_su=3.0,
                        allowed_ranks=frozenset({"PC", "HC", "HG"}),
                        priority=78,
                    )
                )

    return StationSnapshot(
        station_id=station_id,
        blocks=blocks,
        officers=tuple(officers),
        slots=tuple(slots),
        cfg=cfg,
        as_of=BASE_DT,
        rule_config_version=cfg.version,
        station_name=f"Station-{station_id}",
    )


@pytest.fixture
def default_cfg() -> RuleConfig:
    return RuleConfig()


@pytest.fixture
def station_60() -> StationSnapshot:
    return make_station_60(station_id=1, days=3)
