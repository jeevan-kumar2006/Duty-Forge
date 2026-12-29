"""Circadian Strain Units (SU) calculation and exponential decay."""

from __future__ import annotations

from .rules import RuleConfig
from .types import HistoryFeatures, SlotSpec


def slot_strain_su(
    slot: SlotSpec | str,
    cfg: RuleConfig,
    *,
    is_night: bool | None = None,
    is_holiday: bool | None = None,
    base_su: float | None = None,
) -> float:
    """Compute weighted SU = base_su * (night_mult if night) * (holiday_mult if holiday)."""
    if isinstance(slot, SlotSpec):
        tpl_code = slot.tpl_code
        night = slot.is_night if is_night is None else is_night
        holiday = slot.is_holiday if is_holiday is None else is_holiday
        base = (
            base_su
            if base_su is not None
            else float(cfg.strain_su.get(tpl_code, slot.strain_su))
        )
    else:
        tpl_code = slot
        night = bool(is_night)
        holiday = bool(is_holiday)
        base = float(base_su if base_su is not None else cfg.strain_su.get(tpl_code, 1.0))

    mult = 1.0
    if night:
        mult *= float(cfg.night_mult)
    if holiday:
        mult *= float(cfg.holiday_mult)
    return round(base * mult, 4)


def decay_strain(
    prev_decayed: float,
    added_su: float,
    cfg: RuleConfig,
    *,
    days_elapsed: float = 1.0,
) -> float:
    """Exponential decay ledger update: decayed_t = decayed_{t-1} * (λ ** days) + SU_t."""
    lam = float(cfg.strain_decay)
    factor = lam ** max(days_elapsed, 0.0)
    return round(prev_decayed * factor + added_su, 4)


def effective_su(history: HistoryFeatures, cfg: RuleConfig) -> float:
    """Workload feature used by the fairness L term (decayed SU, falling back to 28d SU)."""
    if history.decayed_su > 0.0:
        return float(history.decayed_su)
    return float(history.su_28d)


def burden_delta(
    removed_slot: SlotSpec | None,
    added_slot: SlotSpec | None,
    cfg: RuleConfig,
) -> tuple[float, float]:
    """Return (su_added, su_removed) for an override/swap action."""
    su_added = slot_strain_su(added_slot, cfg) if added_slot is not None else 0.0
    su_removed = slot_strain_su(removed_slot, cfg) if removed_slot is not None else 0.0
    return (su_added, su_removed)
