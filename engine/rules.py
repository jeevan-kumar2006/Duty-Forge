"""RuleConfig dataclass matching docs/implementation_plan.md §10 policy matrix."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping

from .types import CompositionMember

DEFAULT_SHIFT_BLOCKS: tuple[tuple[str, str, str], ...] = (
    ("DAY", "08:00", "20:00"),
    ("NIGHT", "20:00", "08:00"),
)

DEFAULT_COURT_SCALING: dict[str, int] = {
    "SUN": 0,
    "SAT2": 0,
    "SAT4": 1,
    "HOLIDAY": 0,
}

DEFAULT_STRAIN_SU: dict[str, float] = {
    "NB": 3.0,
    "NB1": 3.0,
    "NB2": 3.0,
    "NB3": 3.0,
    "NB4": 3.0,
    "NB1_2": 3.0,
    "NB3_4": 3.0,
    "NIGHT_BEAT": 3.0,
    "ERSS": 2.5,
    "ERSS_LEAD": 2.5,
    "ERSS_ASSIST": 2.5,
    "SENTRY_N": 2.5,
    "SHO_N": 2.0,
    "SENTRY_D": 1.5,
    "DAY_SECTOR": 1.2,
    "SECTOR_D": 1.2,
    "AKKA_PADE": 1.2,
    "GM_BEAT": 1.5,
    "DAY_SHO": 1.2,
    "SHO_D": 1.2,
    "COURT": 1.0,
    "PROCESS": 1.0,
    "PETITION": 1.0,
    "CRIME_SQUAD": 1.0,
    "CRIME": 1.0,
    "DAY_DUTY": 1.0,
    "COMPUTER": 0.8,
    "SW_ASW": 0.8,
    "SW": 0.8,
    "SB": 0.8,
    "LO_ASST": 0.8,
    "WIC": 0.8,
    "WC": 0.8,
}

DEFAULT_WEIGHTS: dict[str, float] = {
    "L": 0.30,
    "N": 0.25,
    "R": 0.20,
    "C": 0.10,
    "K": 0.10,
    "E": 0.05,
}

DEFAULT_CL_APPROVAL: dict[str, int] = {
    "auto_if_slack_ge": 1,
    "sho_required_if_days_gt": 1,
    "dysp_required_if_days_gt": 3,
}

DEFAULT_TRANSIT_BY_LOCATION: dict[str, int] = {
    "Kundapura": 16,
}

DEFAULT_RADAR: dict[str, float] = {
    "z_flag": 2.0,
    "concentration": 0.6,
    "gini_alert": 0.15,
    "vague_tau": 0.8,
}

DEFAULT_REASON_CODES: tuple[str, ...] = (
    "OPERATIONAL",
    "MEDICAL",
    "COURT_SUMMONS",
    "TRAINING",
    "PERSONAL_EMERGENCY",
    "ADMIN_ORDER",
    "SKILL_NEED",
)

_NIGHT_BEAT_COMPOSITION: tuple[CompositionMember, ...] = (
    CompositionMember(role="LEAD", ranks=frozenset(("PC", "HC")), aux=False),
    CompositionMember(role="PARTNER", ranks=frozenset(("HG",)), aux=True),
)

_ERSS_COMPOSITION: tuple[CompositionMember, ...] = (
    CompositionMember(
        role="LEAD",
        ranks=frozenset(("PC",)),
        aux=False,
        skill_req=frozenset(("DRIVER",)),
    ),
    CompositionMember(role="PARTNER", ranks=frozenset(("HC", "PC")), aux=False),
)


def default_composition() -> dict[str, tuple[CompositionMember, ...]]:
    return {
        "NB": _NIGHT_BEAT_COMPOSITION,
        "NB1": _NIGHT_BEAT_COMPOSITION,
        "NB2": _NIGHT_BEAT_COMPOSITION,
        "NB3": _NIGHT_BEAT_COMPOSITION,
        "NB4": _NIGHT_BEAT_COMPOSITION,
        "NB1_2": _NIGHT_BEAT_COMPOSITION,
        "NB3_4": _NIGHT_BEAT_COMPOSITION,
        "NIGHT_BEAT": _NIGHT_BEAT_COMPOSITION,
        "ERSS": _ERSS_COMPOSITION,
    }


def _freeze_dict(val: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if isinstance(val, MappingProxyType):
        return val
    return MappingProxyType(dict(val or {}))


@dataclass(frozen=True)
class RuleConfig:
    """Station-scoped roster policy configuration (pydantic-free)."""

    shift_blocks: tuple[tuple[str, str, str], ...] = DEFAULT_SHIFT_BLOCKS
    rollcall_time: str = "08:00"
    min_rest_hours: int = 12
    post_night_rest_hours: int = 12
    max_consecutive_nights: int = 3
    max_nights_per_week: int = 3
    night_cadence: str = "ROTATE"  # ROTATE | BLOCK
    night_block_len: int = 3
    weekly_off_per_7d: int = 1
    coff_expiry_days: int = 30
    cl_approval: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_CL_APPROVAL))
    leave_preflight_horizon_h: int = 72
    wpc_night_allowed_posts: frozenset[str] = field(
        default_factory=lambda: frozenset(("ERSS", "ERSS_ASSIST", "STATION", "WIC"))
    )
    wpc_night_latest_end: str = "22:00"
    wpc_night_require_pair: bool = True
    women_posts: frozenset[str] = field(default_factory=lambda: frozenset(("AKKA_PADE", "WIC")))
    hg_barred_posts: frozenset[str] = field(
        default_factory=lambda: frozenset(("SENTRY_D", "SENTRY_N", "ERSS_LEAD", "SHO_D", "SHO_N"))
    )
    hg_solo_allowed: bool = False
    composition: Mapping[str, tuple[CompositionMember, ...]] = field(
        default_factory=default_composition
    )
    dual_charge_pairs: frozenset[frozenset[str]] = field(
        default_factory=lambda: frozenset((frozenset(("GM_BEAT", "LO_ASST")),))
    )
    pinned_posts: frozenset[str] = field(
        default_factory=lambda: frozenset(("SW_ASW", "SB", "COMPUTER", "CRIME_SQUAD", "LO_ASST"))
    )
    anchor_release: bool = False
    court_scaling: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_COURT_SCALING)
    )
    transit_buffer_default_hours: int = 12
    transit_buffer_by_location: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_TRANSIT_BY_LOCATION)
    )
    strain_su: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_STRAIN_SU))
    night_mult: float = 1.25
    holiday_mult: float = 1.15
    strain_decay: float = 0.9
    fairness_window_days: int = 28
    repeat_window_days: int = 14
    exp_cap_years: float = 15.0
    weights: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    survival_skeleton: frozenset[str] = field(
        default_factory=lambda: frozenset(
            ("SHO_D", "SHO_N", "SENTRY_D", "SENTRY_N", "ERSS", "ERSS_LEAD")
        )
    )
    harvest_protect_pins: bool = True
    min_general_floor: int = 2
    domino_max_hops: int = 2
    domino_alpha: float = 1.0
    domino_beta: float = 2.0
    domino_gamma: float = 0.05
    domino_drop_allowed_criticality: str = "GENERAL"
    domino_drop_penalty: float = 5.0
    override_reason_min_chars: int = 10
    reason_codes: tuple[str, ...] = DEFAULT_REASON_CODES
    radar: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_RADAR))
    version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "cl_approval", _freeze_dict(self.cl_approval))
        object.__setattr__(self, "court_scaling", _freeze_dict(self.court_scaling))
        object.__setattr__(
            self, "transit_buffer_by_location", _freeze_dict(self.transit_buffer_by_location)
        )
        object.__setattr__(self, "strain_su", _freeze_dict(self.strain_su))
        object.__setattr__(self, "weights", _freeze_dict(self.weights))
        object.__setattr__(self, "radar", _freeze_dict(self.radar))
        comp_frozen: dict[str, tuple[CompositionMember, ...]] = {}
        for k, members in (self.composition or {}).items():
            comp_frozen[k] = tuple(
                m
                if isinstance(m, CompositionMember)
                else CompositionMember(
                    role=str(m["role"]),
                    ranks=frozenset(m["ranks"]),
                    aux=bool(m.get("aux", False)),
                    skill_req=frozenset(m.get("skill_req", ())),
                )
                for m in members
            )
        object.__setattr__(self, "composition", MappingProxyType(comp_frozen))

    def transit_buffer_hours(self, location: str = "") -> int:
        if location and location in self.transit_buffer_by_location:
            return int(self.transit_buffer_by_location[location])
        return int(self.transit_buffer_default_hours)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None, *, version: int = 1) -> RuleConfig:
        """Build a RuleConfig from a station.rule_config_json dict with safe defaults."""
        if not data:
            return cls(version=version)
        kwargs: dict[str, Any] = {"version": version}

        if "shift_blocks" in data:
            blocks = []
            for b in data["shift_blocks"]:
                if isinstance(b, Mapping):
                    blocks.append((str(b["code"]), str(b["start"]), str(b["end"])))
                else:
                    blocks.append((str(b[0]), str(b[1]), str(b[2])))
            kwargs["shift_blocks"] = tuple(blocks)

        for simple_key in (
            "rollcall_time",
            "min_rest_hours",
            "post_night_rest_hours",
            "max_consecutive_nights",
            "max_nights_per_week",
            "night_cadence",
            "night_block_len",
            "weekly_off_per_7d",
            "coff_expiry_days",
            "leave_preflight_horizon_h",
            "hg_solo_allowed",
            "anchor_release",
            "night_mult",
            "holiday_mult",
            "strain_decay",
            "fairness_window_days",
            "repeat_window_days",
            "exp_cap_years",
            "harvest_protect_pins",
            "min_general_floor",
            "override_reason_min_chars",
        ):
            if simple_key in data and data[simple_key] is not None:
                kwargs[simple_key] = data[simple_key]

        for set_key in ("women_posts", "hg_barred_posts", "pinned_posts", "survival_skeleton"):
            if set_key in data and data[set_key] is not None:
                kwargs[set_key] = frozenset(data[set_key])

        if "cl_approval" in data and isinstance(data["cl_approval"], Mapping):
            merged = dict(DEFAULT_CL_APPROVAL)
            merged.update(data["cl_approval"])
            kwargs["cl_approval"] = merged

        if "wpc_night" in data and isinstance(data["wpc_night"], Mapping):
            wn = data["wpc_night"]
            if "allowed_posts" in wn:
                kwargs["wpc_night_allowed_posts"] = frozenset(wn["allowed_posts"])
            if "latest_end" in wn:
                kwargs["wpc_night_latest_end"] = str(wn["latest_end"])
            if "require_pair" in wn:
                kwargs["wpc_night_require_pair"] = bool(wn["require_pair"])

        if "dual_charge_pairs" in data and data["dual_charge_pairs"] is not None:
            kwargs["dual_charge_pairs"] = frozenset(
                frozenset(pair) for pair in data["dual_charge_pairs"]
            )

        if "court_scaling" in data and isinstance(data["court_scaling"], Mapping):
            merged = dict(DEFAULT_COURT_SCALING)
            for k, v in data["court_scaling"].items():
                merged[str(k).upper()] = int(v)
            kwargs["court_scaling"] = merged

        if "transit_buffer_hours" in data:
            tb = data["transit_buffer_hours"]
            if isinstance(tb, Mapping):
                if "default" in tb:
                    kwargs["transit_buffer_default_hours"] = int(tb["default"])
                if "by_location" in tb and isinstance(tb["by_location"], Mapping):
                    merged = dict(DEFAULT_TRANSIT_BY_LOCATION)
                    merged.update({str(k): int(v) for k, v in tb["by_location"].items()})
                    kwargs["transit_buffer_by_location"] = merged
            elif isinstance(tb, (int, float)):
                kwargs["transit_buffer_default_hours"] = int(tb)

        if "strain_su" in data and isinstance(data["strain_su"], Mapping):
            merged = dict(DEFAULT_STRAIN_SU)
            merged.update({str(k): float(v) for k, v in data["strain_su"].items()})
            kwargs["strain_su"] = merged

        if "weights" in data and isinstance(data["weights"], Mapping):
            merged = dict(DEFAULT_WEIGHTS)
            merged.update({str(k): float(v) for k, v in data["weights"].items()})
            kwargs["weights"] = merged

        if "composition" in data and isinstance(data["composition"], Mapping):
            merged_comp = default_composition()
            for tpl, members in data["composition"].items():
                merged_comp[str(tpl)] = tuple(
                    m
                    if isinstance(m, CompositionMember)
                    else CompositionMember(
                        role=str(m["role"]),
                        ranks=frozenset(m["ranks"]),
                        aux=bool(m.get("aux", False)),
                        skill_req=frozenset(m.get("skill_req", ())),
                    )
                    for m in members
                )
            kwargs["composition"] = merged_comp

        if "domino" in data and isinstance(data["domino"], Mapping):
            dom = data["domino"]
            if "max_hops" in dom:
                kwargs["domino_max_hops"] = int(dom["max_hops"])
            if "alpha" in dom:
                kwargs["domino_alpha"] = float(dom["alpha"])
            if "beta" in dom:
                kwargs["domino_beta"] = float(dom["beta"])
            if "gamma" in dom:
                kwargs["domino_gamma"] = float(dom["gamma"])
            if "drop_allowed_criticality" in dom:
                kwargs["domino_drop_allowed_criticality"] = str(dom["drop_allowed_criticality"])
            if "drop_penalty" in dom:
                kwargs["domino_drop_penalty"] = float(dom["drop_penalty"])

        if "reason_codes" in data and data["reason_codes"] is not None:
            kwargs["reason_codes"] = tuple(str(c) for c in data["reason_codes"])

        if "radar" in data and isinstance(data["radar"], Mapping):
            merged = dict(DEFAULT_RADAR)
            merged.update({str(k): float(v) for k, v in data["radar"].items()})
            kwargs["radar"] = merged

        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        """Serialize RuleConfig back to a JSON-compatible dictionary."""
        return {
            "shift_blocks": [
                {"code": c, "start": s, "end": e} for c, s, e in self.shift_blocks
            ],
            "rollcall_time": self.rollcall_time,
            "min_rest_hours": self.min_rest_hours,
            "post_night_rest_hours": self.post_night_rest_hours,
            "max_consecutive_nights": self.max_consecutive_nights,
            "max_nights_per_week": self.max_nights_per_week,
            "night_cadence": self.night_cadence,
            "night_block_len": self.night_block_len,
            "weekly_off_per_7d": self.weekly_off_per_7d,
            "coff_expiry_days": self.coff_expiry_days,
            "cl_approval": dict(self.cl_approval),
            "leave_preflight_horizon_h": self.leave_preflight_horizon_h,
            "wpc_night": {
                "allowed_posts": sorted(self.wpc_night_allowed_posts),
                "latest_end": self.wpc_night_latest_end,
                "require_pair": self.wpc_night_require_pair,
            },
            "women_posts": sorted(self.women_posts),
            "hg_barred_posts": sorted(self.hg_barred_posts),
            "hg_solo_allowed": self.hg_solo_allowed,
            "composition": {
                tpl: [
                    {
                        "role": m.role,
                        "ranks": sorted(m.ranks),
                        "aux": m.aux,
                        "skill_req": sorted(m.skill_req),
                    }
                    for m in members
                ]
                for tpl, members in self.composition.items()
            },
            "dual_charge_pairs": [sorted(pair) for pair in sorted(self.dual_charge_pairs, key=lambda s: tuple(sorted(s)))],
            "pinned_posts": sorted(self.pinned_posts),
            "anchor_release": self.anchor_release,
            "court_scaling": dict(self.court_scaling),
            "transit_buffer_hours": {
                "default": self.transit_buffer_default_hours,
                "by_location": dict(self.transit_buffer_by_location),
            },
            "strain_su": dict(self.strain_su),
            "night_mult": self.night_mult,
            "holiday_mult": self.holiday_mult,
            "strain_decay": self.strain_decay,
            "fairness_window_days": self.fairness_window_days,
            "repeat_window_days": self.repeat_window_days,
            "exp_cap_years": self.exp_cap_years,
            "weights": dict(self.weights),
            "survival_skeleton": sorted(self.survival_skeleton),
            "harvest_protect_pins": self.harvest_protect_pins,
            "min_general_floor": self.min_general_floor,
            "domino": {
                "max_hops": self.domino_max_hops,
                "alpha": self.domino_alpha,
                "beta": self.domino_beta,
                "gamma": self.domino_gamma,
                "drop_allowed_criticality": self.domino_drop_allowed_criticality,
                "drop_penalty": self.domino_drop_penalty,
            },
            "override_reason_min_chars": self.override_reason_min_chars,
            "reason_codes": list(self.reason_codes),
            "radar": dict(self.radar),
        }
