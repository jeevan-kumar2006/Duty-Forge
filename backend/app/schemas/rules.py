"""Pydantic v2 RuleConfig schema matching docs/implementation_plan.md §10."""
from __future__ import annotations

from typing import Any, Dict, List, Literal

from pydantic import BaseModel, Field, field_validator


class ShiftBlock(BaseModel):
    code: str
    start: str
    end: str


class NightCadence(BaseModel):
    mode: Literal["ROTATE", "BLOCK"] = "ROTATE"
    block_len: int = Field(default=3, ge=1, le=7)


class ClApproval(BaseModel):
    auto_if_slack_ge: int = Field(default=1, ge=0)
    sho_required_if_days_gt: int = Field(default=1, ge=0)
    dysp_required_if_days_gt: int = Field(default=3, ge=0)


class WpcNight(BaseModel):
    allowed_posts: List[str] = Field(default_factory=lambda: ["ERSS", "STATION"])
    latest_end: str = "22:00"
    require_pair: bool = True


class Weights(BaseModel):
    L: float = Field(default=0.30, ge=0.0, le=1.0)
    N: float = Field(default=0.25, ge=0.0, le=1.0)
    R: float = Field(default=0.20, ge=0.0, le=1.0)
    C: float = Field(default=0.10, ge=0.0, le=1.0)
    K: float = Field(default=0.10, ge=0.0, le=1.0)
    E: float = Field(default=0.05, ge=0.0, le=1.0)


class DominoPolicy(BaseModel):
    max_hops: int = Field(default=2, ge=0, le=2)
    alpha: float = Field(default=1.0, ge=0.0)
    beta: float = Field(default=2.0, ge=0.0)
    gamma: float = Field(default=0.05, ge=0.0)
    drop_allowed_criticality: str = "GENERAL"


class RadarPolicy(BaseModel):
    z_flag: float = Field(default=2.0, ge=0.5)
    concentration: float = Field(default=0.6, ge=0.1, le=1.0)
    gini_alert: float = Field(default=0.15, ge=0.0, le=1.0)
    vague_tau: float = Field(default=0.8, ge=0.0, le=1.0)


class TransitBufferPolicy(BaseModel):
    default: int = Field(default=12, ge=0, le=48)
    by_location: Dict[str, int] = Field(default_factory=lambda: {"Kundapura": 16})


class RuleConfigSchema(BaseModel):
    shift_blocks: List[ShiftBlock] = Field(
        default_factory=lambda: [
            ShiftBlock(code="DAY", start="08:00", end="20:00"),
            ShiftBlock(code="NIGHT", start="20:00", end="08:00"),
        ]
    )
    rollcall_time: str = "08:00"
    min_rest_hours: int = Field(default=12, ge=6, le=36)
    post_night_rest_hours: int = Field(default=12, ge=6, le=36)
    max_consecutive_nights: int = Field(default=3, ge=1, le=7)
    max_nights_per_week: int = Field(default=3, ge=1, le=7)
    night_cadence: NightCadence = Field(default_factory=NightCadence)
    weekly_off_per_7d: int = Field(default=1, ge=0, le=3)
    coff_expiry_days: int = Field(default=30, ge=7, le=180)
    cl_approval: ClApproval = Field(default_factory=ClApproval)
    leave_preflight_horizon_h: int = Field(default=72, ge=24, le=168)
    wpc_night: WpcNight = Field(default_factory=WpcNight)
    women_posts: List[str] = Field(default_factory=lambda: ["AKKA_PADE", "WIC"])
    hg_barred_posts: List[str] = Field(
        default_factory=lambda: ["SENTRY_D", "SENTRY_N", "ERSS_LEAD", "SHO_D", "SHO_N"]
    )
    hg_solo_allowed: bool = False
    composition: Dict[str, List[Dict[str, Any]]] = Field(
        default_factory=lambda: {
            "NB1": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ],
            "NB2": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ],
            "NB3": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ],
            "NB4": [
                {"role": "LEAD", "ranks": ["PC", "HC"]},
                {"role": "PARTNER", "ranks": ["HG"], "aux": True},
            ],
            "ERSS": [
                {"role": "LEAD", "ranks": ["PC", "HC"], "skills": ["DRIVER"]},
                {"role": "PARTNER", "ranks": ["HC", "PC"]},
            ],
        }
    )
    dual_charge_pairs: List[List[str]] = Field(default_factory=lambda: [["GM_BEAT", "LO_ASST"]])
    pinned_posts: List[str] = Field(
        default_factory=lambda: ["SW_ASW", "SB", "COMPUTER", "CRIME_SQUAD", "LO_ASST"]
    )
    anchor_release: bool = False
    # Confirmed default: SUN=0, SAT2=0, SAT4=1, HOLIDAY=0
    court_scaling: Dict[str, float] = Field(
        default_factory=lambda: {"SUN": 0, "SAT2": 0, "SAT4": 1, "HOLIDAY": 0}
    )
    transit_buffer_hours: TransitBufferPolicy = Field(default_factory=TransitBufferPolicy)
    strain_su: Dict[str, float] = Field(
        default_factory=lambda: {
            "NB1": 3.0,
            "NB2": 3.0,
            "NB3": 3.0,
            "NB4": 3.0,
            "ERSS": 2.5,
            "SENTRY_N": 2.5,
            "SHO_N": 2.0,
            "SENTRY_D": 1.5,
            "SHO_D": 1.2,
            "SECTOR_D": 1.2,
            "AKKA_PADE": 1.2,
            "COURT": 1.0,
            "PROCESS": 1.0,
            "PETITION": 1.0,
            "COMPUTER": 0.8,
            "SW_ASW": 0.8,
            "SB": 0.8,
            "LO_ASST": 0.8,
            "WIC": 0.8,
            "GM_BEAT": 2.0,
        }
    )
    night_mult: float = Field(default=1.25, ge=1.0, le=2.5)
    holiday_mult: float = Field(default=1.15, ge=1.0, le=2.0)
    strain_decay: float = Field(default=0.9, ge=0.5, le=1.0)
    fairness_window_days: int = Field(default=28, ge=7, le=90)
    repeat_window_days: int = Field(default=14, ge=3, le=60)
    weights: Weights = Field(default_factory=Weights)
    survival_skeleton: List[str] = Field(
        default_factory=lambda: ["SHO_D", "SHO_N", "SENTRY_D", "SENTRY_N", "ERSS"]
    )
    harvest_protect_pins: bool = True
    min_general_floor: int = Field(default=2, ge=0, le=20)
    domino: DominoPolicy = Field(default_factory=DominoPolicy)
    override_reason_min_chars: int = Field(default=10, ge=5, le=200)
    reason_codes: List[str] = Field(
        default_factory=lambda: [
            "OPERATIONAL",
            "MEDICAL",
            "COURT_SUMMONS",
            "TRAINING",
            "PERSONAL_EMERGENCY",
            "ADMIN_ORDER",
            "SKILL_NEED",
        ]
    )
    radar: RadarPolicy = Field(default_factory=RadarPolicy)

    @field_validator("weights")
    @classmethod
    def check_weights_sum(cls, v: Weights) -> Weights:
        total = v.L + v.N + v.R + v.C + v.K + v.E
        if not (0.95 <= total <= 1.05):
            raise ValueError(f"weights must sum to ~1.0 (got {total:.3f})")
        return v

    @field_validator("court_scaling")
    @classmethod
    def check_court_scaling_keys(cls, v: Dict[str, float]) -> Dict[str, float]:
        for k, factor in v.items():
            if factor < 0 or factor > 2:
                raise ValueError(f"court_scaling[{k}] must be between 0 and 2")
        return v


def default_rule_config_dict() -> Dict[str, Any]:
    return RuleConfigSchema().model_dump()
