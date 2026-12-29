"""Statutory pairing physics, women posts, HG bars, dual-charge, and court scaling."""

from __future__ import annotations

from datetime import date
from typing import AbstractSet

from .rules import RuleConfig
from .types import CompositionMember, Officer, SlotSpec


def get_composition(
    slot_or_tpl: SlotSpec | str, cfg: RuleConfig
) -> tuple[CompositionMember, ...] | None:
    """Return composite member requirements for a slot/template, if any."""
    if isinstance(slot_or_tpl, SlotSpec):
        if slot_or_tpl.composition:
            return slot_or_tpl.composition
        tpl_code = slot_or_tpl.tpl_code
    else:
        tpl_code = slot_or_tpl
    if tpl_code in cfg.composition:
        return cfg.composition[tpl_code]
    return None


def is_paired_slot(slot: SlotSpec, cfg: RuleConfig) -> bool:
    """True when slot requires composite multi-officer pairing (e.g. Night Beat, ERSS)."""
    comp = get_composition(slot, cfg)
    return bool(comp and len(comp) >= 2)


def is_women_post(slot_or_tpl: SlotSpec | str, cfg: RuleConfig) -> bool:
    """True when template is designated for women personnel (Akka Pade, WIC, etc.)."""
    if isinstance(slot_or_tpl, SlotSpec):
        if slot_or_tpl.gender_req == "F":
            return True
        tpl_code = slot_or_tpl.tpl_code
    else:
        tpl_code = slot_or_tpl
    return tpl_code in cfg.women_posts


def is_hg_barred(slot_or_tpl: SlotSpec | str, cfg: RuleConfig) -> bool:
    """True when auxiliary HG/WHG officers are barred from this post."""
    tpl_code = slot_or_tpl.tpl_code if isinstance(slot_or_tpl, SlotSpec) else slot_or_tpl
    return tpl_code in cfg.hg_barred_posts


def is_dual_charge_pair(tpl_a: str, tpl_b: str, cfg: RuleConfig) -> bool:
    """True when two duty templates are explicitly allowed as a dual charge."""
    if tpl_a == tpl_b:
        return False
    pair = frozenset((tpl_a, tpl_b))
    return pair in cfg.dual_charge_pairs


def is_night_beat_tpl(tpl_code: str, cfg: RuleConfig) -> bool:
    """True for composite beats whose partner slot is auxiliary HG."""
    comp = get_composition(tpl_code, cfg)
    if not comp or len(comp) < 2:
        return False
    return any(m.aux for m in comp)


def validate_pair(
    lead: Officer | None,
    partner: Officer | None,
    slot: SlotSpec,
    cfg: RuleConfig,
) -> tuple[bool, str]:
    """Validate statutory pairing physics for a composite slot.

    Enforces:
    - Never 2 HG/WHG together
    - Never solo on a paired slot (and never solo HG unless cfg.hg_solo_allowed)
    - Each member satisfies role rank/aux/skill requirements
    """
    comp = get_composition(slot, cfg)
    if not comp:
        if lead is None:
            return (False, "missing officer for solo slot")
        if lead.aux and not cfg.hg_solo_allowed:
            return (False, f"HG/WHG {lead.id} cannot be assigned solo")
        return (True, "ok")

    if lead is None or partner is None:
        return (
            False,
            f"paired slot {slot.tpl_code} requires {len(comp)} members (never solo)",
        )
    if lead.id == partner.id:
        return (False, f"same officer {lead.id} cannot fill both LEAD and PARTNER")
    if lead.aux and partner.aux:
        return (False, f"invalid 2-HG pair ({lead.id}, {partner.id}) on {slot.tpl_code}")

    lead_spec = next((m for m in comp if m.role == "LEAD"), comp[0])
    partner_spec = next((m for m in comp if m.role == "PARTNER"), comp[1])

    if lead.rank not in lead_spec.ranks:
        return (
            False,
            f"LEAD {lead.id} rank {lead.rank} not in {sorted(lead_spec.ranks)}",
        )
    if not lead_spec.aux and lead.aux:
        return (False, f"LEAD cannot be auxiliary HG ({lead.id})")
    if lead_spec.skill_req and not lead_spec.skill_req.issubset(lead.skills):
        missing = sorted(lead_spec.skill_req - lead.skills)
        return (False, f"LEAD {lead.id} missing required skills {missing}")

    if partner.rank not in partner_spec.ranks:
        return (
            False,
            f"PARTNER {partner.id} rank {partner.rank} not in {sorted(partner_spec.ranks)}",
        )
    if partner_spec.aux and not partner.aux:
        return (False, f"PARTNER must be auxiliary HG ({partner.id} is {partner.rank})")
    if not partner_spec.aux and partner.aux:
        return (False, f"PARTNER cannot be auxiliary HG ({partner.id})")
    if partner_spec.skill_req and not partner_spec.skill_req.issubset(partner.skills):
        missing = sorted(partner_spec.skill_req - partner.skills)
        return (False, f"PARTNER {partner.id} missing required skills {missing}")

    return (
        True,
        f"LEAD {lead.rank}({lead.id}) + PARTNER {partner.rank}({partner.id})",
    )


def dow_tag(d: date, holidays: AbstractSet[str | date] = frozenset()) -> str:
    """Return statutory calendar tag: HOLIDAY, SUN, SAT1..SAT5, or WEEKDAY.

    Confirmed defaults in RuleConfig.court_scaling:
    SUN=0, SAT2=0, SAT4=1, HOLIDAY=0.
    """
    if d in holidays or d.isoformat() in holidays:
        return "HOLIDAY"
    wd = d.weekday()  # Mon=0 .. Sun=6
    if wd == 6:
        return "SUN"
    if wd == 5:
        nth = (d.day - 1) // 7 + 1
        return f"SAT{nth}"
    return "WEEKDAY"


def scale_court_headcount(
    base_headcount: int,
    d: date,
    cfg: RuleConfig,
    *,
    is_holiday: bool = False,
    holidays: AbstractSet[str | date] = frozenset(),
) -> int:
    """Scale COURT duty headcount by cfg.court_scaling for Sundays/Saturdays/Holidays."""
    if base_headcount <= 0:
        return 0
    tag = "HOLIDAY" if is_holiday else dow_tag(d, holidays)
    factor = cfg.court_scaling.get(tag, 1)
    return max(0, int(base_headcount * factor))
