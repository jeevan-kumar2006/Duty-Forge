"""Pure frozen dataclasses and domain constants for the Duty Forge engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any, Mapping

ENGINE_VERSION = "0.3.0"

RANKS: tuple[str, ...] = ("PI", "PSI", "ASI", "HC", "PC", "HG")
REGULAR_RANKS: tuple[str, ...] = ("PI", "PSI", "ASI", "HC", "PC")

NON_AVAILABLE_STATUSES: frozenset[str] = frozenset(
    {
        "POST_NIGHT_REST",
        "W_OFF",
        "CL",
        "EL",
        "C_OFF",
        "COM_LEAVE",
        "ABSENT",
        "TRAINING",
        "OOD",
        "OUT_OF_DISTRICT",
        "SPL_DUTY",
    }
)

CRITICALITY_ORDER: dict[str, int] = {
    "CRITICAL_HANDOVER": 4,
    "STATUTORY": 3,
    "PAIRED": 2,
    "PINNED": 2,
    "GENERAL": 1,
}

BUCKET_ACTIVE = "ACTIVE"
BUCKET_REST = "REST"
BUCKET_LEAVE_WOFF = "LEAVE_WOFF"
BUCKET_ABSENT = "ABSENT"
BUCKET_AWAY = "AWAY"
BUCKET_RESERVE = "RESERVE"
ALL_BUCKETS: tuple[str, ...] = (
    BUCKET_ACTIVE,
    BUCKET_REST,
    BUCKET_LEAVE_WOFF,
    BUCKET_ABSENT,
    BUCKET_AWAY,
    BUCKET_RESERVE,
)


def _freeze_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if isinstance(value, MappingProxyType):
        return value
    if not value:
        return MappingProxyType({})
    return MappingProxyType(dict(value))


@dataclass(frozen=True)
class StatusSpan:
    """Non-assignment status interval for an officer."""

    status: str
    start: datetime
    end: datetime
    out_station: bool = False
    location: str = ""
    reason: str = ""

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self.start < end and self.end > start


@dataclass(frozen=True)
class HistoryFeatures:
    """Historical workload/rest/escrow features used by fairness & gates."""

    su_28d: float = 0.0
    decayed_su: float = 0.0
    nights_28d: int = 0
    last_shift_end: datetime | None = None
    last_night_end: datetime | None = None
    consec_nights: int = 0
    nights_7d: int = 0
    repeats: Mapping[str, int] = field(default_factory=dict)
    override_burden: float = 0.0  # Radar/analytics ONLY — never read by fairness score
    coff_escrow: int = 0
    coff_earliest_expiry: datetime | None = None
    last_assigned_same_tpl: Mapping[str, datetime] = field(default_factory=dict)
    woffs_in_7d: int = 1
    weekly_off_due: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "repeats", _freeze_mapping(self.repeats))
        object.__setattr__(
            self, "last_assigned_same_tpl", _freeze_mapping(self.last_assigned_same_tpl)
        )


@dataclass(frozen=True)
class Officer:
    """Immutable personnel snapshot for a station."""

    id: str
    rank: str
    gender: str = "M"
    cadre: str = "CIVIL"
    aux: bool = False
    skills: frozenset[str] = frozenset()
    service_yrs: float = 0.0
    pins: Mapping[str, str] = field(default_factory=dict)  # post_code -> ANCHOR | UNDERSTUDY
    pin_order: Mapping[str, int] = field(default_factory=dict)  # post_code -> ord
    history: HistoryFeatures = field(default_factory=HistoryFeatures)
    statuses: tuple[StatusSpan, ...] = ()
    belt_no: str = ""
    name: str = ""
    station_id: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.skills, frozenset):
            object.__setattr__(self, "skills", frozenset(self.skills))
        if not isinstance(self.statuses, tuple):
            object.__setattr__(self, "statuses", tuple(self.statuses))
        object.__setattr__(self, "pins", _freeze_mapping(self.pins))
        object.__setattr__(self, "pin_order", _freeze_mapping(self.pin_order))
        if self.rank == "HG" and not self.aux:
            object.__setattr__(self, "aux", True)


@dataclass(frozen=True)
class CompositionMember:
    """One member role requirement inside a composite duty slot."""

    role: str  # LEAD | PARTNER | SOLO
    ranks: frozenset[str]
    aux: bool = False
    skill_req: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not isinstance(self.ranks, frozenset):
            object.__setattr__(self, "ranks", frozenset(self.ranks))
        if not isinstance(self.skill_req, frozenset):
            object.__setattr__(self, "skill_req", frozenset(self.skill_req))


@dataclass(frozen=True)
class SlotSpec:
    """A single required duty slot within a block."""

    id: str
    tpl_code: str
    start: datetime
    end: datetime
    is_night: bool = False
    criticality: str = "GENERAL"  # CRITICAL_HANDOVER | STATUTORY | PAIRED | PINNED | GENERAL
    strain_su: float = 1.0
    allowed_ranks: frozenset[str] = frozenset(("PC", "HC"))
    skill_req: frozenset[str] = frozenset()
    preferred_skills: frozenset[str] = frozenset()
    gender_req: str | None = None
    min_service_yrs: float = 0.0
    composition: tuple[CompositionMember, ...] | None = None
    handover_chain: str | None = None
    priority: int = 50
    category: str = "STATION"
    court_scaling: bool = False
    is_holiday: bool = False
    block_id: str = ""
    post_code: str = ""
    wants_experience: bool = False
    slot_index: int = 0
    requirement_id: int | None = None
    location: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.allowed_ranks, frozenset):
            object.__setattr__(self, "allowed_ranks", frozenset(self.allowed_ranks))
        if not isinstance(self.skill_req, frozenset):
            object.__setattr__(self, "skill_req", frozenset(self.skill_req))
        if not isinstance(self.preferred_skills, frozenset):
            object.__setattr__(self, "preferred_skills", frozenset(self.preferred_skills))
        if self.composition is not None and not isinstance(self.composition, tuple):
            object.__setattr__(self, "composition", tuple(self.composition))
        if not self.post_code:
            object.__setattr__(self, "post_code", self.tpl_code)


@dataclass(frozen=True)
class Block:
    """Chronological shift block (e.g. 2026-07-28 DAY or NIGHT)."""

    id: str
    code: str
    start: datetime
    end: datetime
    is_night: bool = False
    date_iso: str = ""
    is_holiday: bool = False
    dow_tag: str = ""

    def __post_init__(self) -> None:
        if not self.date_iso:
            object.__setattr__(self, "date_iso", self.start.date().isoformat())


@dataclass(frozen=True)
class StationSnapshot:
    """Complete immutable input snapshot for a station roster/dry-run."""

    station_id: int
    blocks: tuple[Block, ...]
    officers: tuple[Officer, ...]
    slots: tuple[SlotSpec, ...]
    cfg: Any  # RuleConfig (typed Any to avoid circular import)
    as_of: datetime
    rule_config_version: int = 1
    snapshot_hash: str = ""
    rollcall_ids: frozenset[str] | None = None
    holidays: frozenset[str] = frozenset()  # ISO date strings YYYY-MM-DD
    station_name: str = ""
    rotation_queues: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.blocks, tuple):
            object.__setattr__(self, "blocks", tuple(self.blocks))
        if not isinstance(self.officers, tuple):
            object.__setattr__(self, "officers", tuple(self.officers))
        if not isinstance(self.slots, tuple):
            object.__setattr__(self, "slots", tuple(self.slots))
        if self.rollcall_ids is not None and not isinstance(self.rollcall_ids, frozenset):
            object.__setattr__(self, "rollcall_ids", frozenset(self.rollcall_ids))
        if not isinstance(self.holidays, frozenset):
            object.__setattr__(self, "holidays", frozenset(self.holidays))
        object.__setattr__(self, "rotation_queues", _freeze_mapping(self.rotation_queues))


@dataclass(frozen=True)
class GateResult:
    """Outcome of evaluating a single constraint gate."""

    gate: str
    passed: bool
    reason: str
    severity: str = "HARD"  # HARD | SOFT


@dataclass(frozen=True)
class Assign:
    """Single assigned officer on a duty slot (or member role inside a composite slot)."""

    slot_id: str
    officer_id: str
    block_id: str
    start: datetime
    end: datetime
    member_role: str = "SOLO"  # LEAD | PARTNER | SOLO
    source: str = "ENGINE"  # ENGINE | OVERRIDE | DOMINO | HARVEST | UNDERSTUDY
    dual_charge: bool = False
    dual_charge_reason: str | None = None
    explain: Mapping[str, Any] = field(default_factory=dict)
    tpl_code: str = ""
    strain_su: float = 0.0
    is_night: bool = False
    handover_chain: str | None = None
    pass_no: int = 4

    def __post_init__(self) -> None:
        object.__setattr__(self, "explain", _freeze_mapping(self.explain))


@dataclass(frozen=True)
class Unfilled:
    """Unfilled slot with root-cause gate funnel and actionable suggestions."""

    slot_id: str
    tpl_code: str
    block_id: str
    start: datetime
    end: datetime
    criticality: str
    root_cause: Mapping[str, Any]
    dominant_gate: str
    suggestions: tuple[str, ...] = ()
    member_role: str = "SOLO"

    def __post_init__(self) -> None:
        object.__setattr__(self, "root_cause", _freeze_mapping(self.root_cause))
        if not isinstance(self.suggestions, tuple):
            object.__setattr__(self, "suggestions", tuple(self.suggestions))


@dataclass(frozen=True)
class DriftFlag:
    """Board drift finding (D1–D4)."""

    kind: str  # MISSING | DOUBLE | UNRECORDED_TRANSITION | NOT_IN_ROLLCALL
    block_id: str
    officer_id: str
    detail: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", _freeze_mapping(self.detail))


@dataclass(frozen=True)
class ConservationReport:
    """Zero-drift conservation check report across blocks and ranks."""

    delta: int
    ok: bool
    missing: tuple[tuple[str, str], ...] = ()  # (block_id, officer_id)
    double: tuple[tuple[str, str], ...] = ()  # (block_id, officer_id)
    unrecorded_transitions: tuple[tuple[str, str], ...] = ()
    not_in_rollcall: tuple[tuple[str, str], ...] = ()
    per_block: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    per_rank: Mapping[str, Mapping[str, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "per_block", _freeze_mapping(self.per_block))
        object.__setattr__(self, "per_rank", _freeze_mapping(self.per_rank))


@dataclass(frozen=True)
class RosterMetrics:
    """Summary equity and coverage metrics for a RosterProposal."""

    gini: float
    max_consec_nights: int
    total_slots: int
    filled_slots: int
    unfilled_slots: int
    total_su: float
    mean_su: float


@dataclass(frozen=True)
class SlotOfficerEvaluation:
    """Officer-specific evaluation record explaining why an officer was Selected, Recommended, Not Recommended, or Excluded."""

    slot_id: str
    officer_id: str
    member_role: str = "SOLO"
    verdict: str = "EXCLUDED"  # SELECTED | RECOMMENDED | NOT_RECOMMENDED | EXCLUDED
    rank_position: int | None = None
    total_score: float | None = None
    primary_reason_en: str = ""
    primary_reason_kn: str = ""
    failed_hard_gates: tuple[Mapping[str, Any], ...] = ()
    soft_warnings: tuple[Mapping[str, Any], ...] = ()
    score_factors: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "score_factors", _freeze_mapping(self.score_factors))


@dataclass(frozen=True)
class RosterProposal:
    """Output of engine.passes.generate(snap)."""

    station_id: int
    assignments: tuple[Assign, ...]
    unfilled: tuple[Unfilled, ...]
    buckets: Mapping[tuple[str, str], str]  # (officer_id, block_id) -> bucket
    conservation: ConservationReport
    metrics: RosterMetrics
    hash: str
    engine_version: str = ENGINE_VERSION
    rule_config_version: int = 1
    snapshot_hash: str = ""
    publishable: bool = True
    evaluations: tuple[SlotOfficerEvaluation, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "buckets", _freeze_mapping(self.buckets))


@dataclass(frozen=True)
class OverrideValidation:
    """Gate validation result for a manual override attempt."""

    ok: bool
    hard_violations: tuple[GateResult, ...] = ()
    soft_violations: tuple[GateResult, ...] = ()
    forceable: bool = False
    burden_su_added: float = 0.0
    burden_su_removed: float = 0.0


@dataclass(frozen=True)
class DominoMove:
    """One edge in a 0/1/2-hop domino relief plan."""

    officer_id: str
    from_slot_id: str | None
    to_slot_id: str | None
    action: str = "MOVE"  # ASSIGN_RESERVE | MOVE | DROP
    disruption_cost: float = 0.0
    delta_su: float = 0.0
    handover_gap_minutes: float = 0.0
    detail: str = ""


@dataclass(frozen=True)
class DominoPlan:
    """Complete augmenting-path relief plan for a broken critical slot."""

    trigger_slot_id: str
    absent_officer_id: str
    hops: int
    moves: tuple[DominoMove, ...]
    cost: float
    ok: bool
    reason: str = ""
    dropped_slots: tuple[str, ...] = ()


@dataclass(frozen=True)
class StatusDelta:
    """Hypothetical status change for leave pre-flight shockwave."""

    officer_id: str
    status: str
    start: datetime
    end: datetime
    out_station: bool = False
    location: str = ""


@dataclass(frozen=True)
class Cliff:
    """Detected future shortage cliff from a hypothetical status change."""

    block_id: str
    tpl_code: str
    start: datetime
    end: datetime
    base_slack: int
    new_slack: int
    required: int
    eligible_free: int
    criticality: str
    cause: str = ""


@dataclass(frozen=True)
class ShockReport:
    """Result of 72-h Leave Pre-Flight shockwave dry-run."""

    ok: bool
    cliffs: tuple[Cliff, ...]
    first_cliff: Cliff | None
    horizon_hours: int
    elapsed_ms: float
    suggestions: tuple[str, ...] = ()
    per_block_slack: Mapping[str, Mapping[str, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "per_block_slack", _freeze_mapping(self.per_block_slack))


@dataclass(frozen=True)
class HarvestQuotaItem:
    """Bandobast manpower demand line item."""

    rank: str
    count: int
    skill: str | None = None


@dataclass(frozen=True)
class HarvestEvent:
    """Bandobast event spec for District Safe-Harvest."""

    name: str
    start: datetime
    end: datetime
    quota: tuple[HarvestQuotaItem, ...]
    transit_hours: int | None = None
    location: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.quota, tuple):
            object.__setattr__(self, "quota", tuple(self.quota))


@dataclass(frozen=True)
class HarvestDraw:
    """One officer drawn from a donor station for bandobast."""

    station_id: int
    officer_id: str
    rank: str
    su_28d: float
    skill_matched: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class HarvestStationSlack:
    """Per-station pre/post harvest slack and Survival Skeleton status."""

    station_id: int
    actual: int
    free_before: int
    drawn: int
    skeleton_required: int
    floor_reserved: int
    surplus_before: int
    surplus_after: int
    skeleton_ok: bool


@dataclass(frozen=True)
class HarvestPlan:
    """Result of District Safe-Harvest planner with Survival Skeleton proof."""

    ok: bool
    draws: tuple[HarvestDraw, ...]
    unmet: Mapping[str, int]
    unmet_reasons: Mapping[str, str]
    station_slack: tuple[HarvestStationSlack, ...]
    skeleton_proof: Mapping[int, Mapping[str, Any]]
    elapsed_ms: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "unmet", _freeze_mapping(self.unmet))
        object.__setattr__(self, "unmet_reasons", _freeze_mapping(self.unmet_reasons))
        object.__setattr__(self, "skeleton_proof", _freeze_mapping(self.skeleton_proof))


@dataclass(frozen=True)
class RotationEntry:
    """Persistent deterministic rotation queue position for one officer on one duty queue."""

    officer_id: str
    duty_code: str
    rank: str
    queue_pos: int = 0
    completed_turns: int = 0
    skipped_turns: int = 0
    deferred_offs: int = 0
    last_served_at: datetime | None = None


@dataclass(frozen=True)
class WeeklyOffDayPlan:
    """Capacity-aware weekly off allocation for a single calendar date."""

    date_iso: str
    eligible_pool: int
    mandatory_required: int
    relief_capacity: int
    granted_officer_ids: tuple[str, ...]
    granted_labels: tuple[str, ...]
    remaining_slack: int
    safe: bool
    note: str = ""


@dataclass(frozen=True)
class WeeklyOffPlan:
    """Multi-day staggered weekly-off plan (e.g. 2+2+1 across feasible days)."""

    ok: bool
    pattern: str  # e.g. "2+2+1"
    requested_count: int
    granted_count: int
    deferred_officer_ids: tuple[str, ...]
    escalated_reasons: tuple[str, ...]
    days: tuple[WeeklyOffDayPlan, ...]
    unsafe_blocked: bool = False
    summary: str = ""


@dataclass(frozen=True)
class SimulationDisruption:
    """One hypothetical disruption fed into the Live Rotation Simulator."""

    kind: str  # LEAVE | ABSENCE | WEEKLY_OFF | EMERGENCY | OUT_OF_DISTRICT
    officer_id: str
    start: datetime
    end: datetime
    destination: str = ""
    reason: str = ""
    travel_hours: int = 0
    recovery_hours: int = 0


@dataclass(frozen=True)
class SimulationMove:
    """Single replacement or preservation decision in a simulated recovery chain."""

    slot_id: str
    tpl_code: str
    date_iso: str
    removed_officer_id: str
    removed_label: str
    replacement_officer_id: str | None
    replacement_label: str | None
    action: str  # REPLACE_FROM_RESERVE | CHAIN_REALLOCATE | UNCOVERED_ESCALATE
    reason_plain: str
    workload_su: float = 0.0
    hops: int = 1


@dataclass(frozen=True)
class SimulationTimelineStep:
    """One animated stage in the Live Rotation Simulator timeline."""

    stage: str  # ORIGINAL | DISRUPTION | AFFECTED_POSTS | REPLACEMENT_CHAIN | RESTORED
    title: str
    detail: str
    affected_officer_ids: tuple[str, ...] = ()
    affected_slot_ids: tuple[str, ...] = ()
    tone: str = "info"  # info | warning | danger | success


@dataclass(frozen=True)
class SimulationResult:
    """Complete before/after operational digital-twin simulation output."""

    ok: bool
    scenario_label: str
    preserved_assignments: int
    changed_assignments: int
    uncovered_slots: int
    strength_before: Mapping[str, int]
    strength_after: Mapping[str, int]
    moves: tuple[SimulationMove, ...]
    timeline: tuple[SimulationTimelineStep, ...]
    recovery_options: tuple[str, ...]
    weekly_off_plan: WeeklyOffPlan | None = None
    elapsed_ms: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "strength_before", _freeze_mapping(self.strength_before))
        object.__setattr__(self, "strength_after", _freeze_mapping(self.strength_after))
