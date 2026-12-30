"""Roster, override, leave, status, rollcall, domino, simulate schemas."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class StationCaseUpdate(BaseModel):
    on_date: date
    counts: Dict[str, int]


class StationChargeUpdate(BaseModel):
    personnel_id: str
    acting: bool = True
    during_start: datetime
    during_end: Optional[datetime] = None
    note: Optional[str] = None


class PinEntry(BaseModel):
    post_code: str
    personnel_id: str
    role: Literal["ANCHOR", "UNDERSTUDY"] = "ANCHOR"
    ord: int = 1


class PinsUpdate(BaseModel):
    pins: List[PinEntry]


class StatusCreate(BaseModel):
    personnel_id: str
    status: Literal[
        "POST_NIGHT_REST",
        "W_OFF",
        "CL",
        "EL",
        "C_OFF",
        "COM_LEAVE",
        "DUE_FROM_LEAVE",
        "ABSENT",
        "TRAINING",
        "OOD",
        "SPL_DUTY",
    ]
    during_start: datetime
    during_end: datetime
    location: Optional[str] = None
    out_station: bool = False
    source: str = "MANUAL"
    reason: Optional[str] = None


class RollcallEntry(BaseModel):
    personnel_id: str
    present: bool = True
    reported_from: Optional[str] = None


class RollcallSubmit(BaseModel):
    entries: List[RollcallEntry]
    trigger_domino_on_critical_absent: bool = True


class DriftResolve(BaseModel):
    resolution_note: str = Field(..., min_length=3)
    action: Literal["ACKNOWLEDGE", "MARK_DUAL_CHARGE", "RECORD_TRANSITION", "ADD_TO_ROLLCALL"] = "ACKNOWLEDGE"


class LeaveCreate(BaseModel):
    personnel_id: Optional[str] = None
    kind: Literal["CL", "EL", "C_OFF", "COM_LEAVE", "W_OFF"]
    start_date: date
    end_date: date
    reason: Optional[str] = None


class LeaveDecision(BaseModel):
    note: Optional[str] = None
    force: bool = False


class DutyTemplateIn(BaseModel):
    station_id: Optional[int] = None
    code: str
    name_en: str
    name_kn: Optional[str] = None
    category: Literal[
        "STATION", "BEAT_PATROL", "COURT", "TRAFFIC", "INVESTIGATION", "TRAINING", "SPL_EMERGENCY"
    ]
    criticality: Literal["CRITICAL_HANDOVER", "STATUTORY", "PAIRED", "PINNED", "GENERAL"]
    start_t: time
    end_t: time
    is_night: bool = False
    strain_su: float = 1.0
    allowed_ranks: List[str]
    skill_req: List[str] = Field(default_factory=list)
    gender_req: Optional[str] = None
    min_service_yrs: int = 0
    composition: Optional[Dict[str, Any]] = None
    court_scaling: bool = False
    handover_chain: Optional[str] = None
    priority: int = 50


class DutyRequirementIn(BaseModel):
    station_id: int
    template_id: int
    start_date: date
    end_date: date
    dow: List[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    headcount: int = Field(default=1, ge=1, le=20)
    priority: int = 50
    location: Optional[str] = None
    rank_mix: Optional[Any] = None
    skill_overrides: Optional[List[str]] = None
    holidays: Optional[List[str]] = None


class DutyRequirementUpdate(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    dow: Optional[List[int]] = None
    headcount: Optional[int] = Field(default=None, ge=1, le=20)
    priority: Optional[int] = None
    location: Optional[str] = None
    rank_mix: Optional[Any] = None
    skill_overrides: Optional[List[str]] = None
    holidays: Optional[List[str]] = None
    cancelled: Optional[bool] = None


class DutyRequirementDuplicate(BaseModel):
    start_date: date
    end_date: date


class GenerationOptionsPayload(BaseModel):
    fairness_preset: Literal["BALANCED", "MINIMIZE_NIGHTS", "STRICT_ROTATION", "EXPERIENCE_FIRST"] = "BALANCED"
    include_templates: Optional[List[str]] = None
    template_headcount_overrides: Dict[str, int] = Field(default_factory=dict)
    rule_overrides: Dict[str, Any] = Field(default_factory=dict)
    excluded_officer_ids: List[str] = Field(default_factory=list)
    save_rules_as_default: bool = False


class RosterGenerateRequest(BaseModel):
    station_id: int
    period: Literal["DAILY", "WEEKLY", "MONTHLY"] = "WEEKLY"
    start_date: date
    end_date: Optional[date] = None
    holidays: List[date] = Field(default_factory=list)
    options: Optional[GenerationOptionsPayload] = None


class RosterOverrideRequest(BaseModel):
    action: Literal["ADD", "REMOVE", "SWAP", "REPLACE", "FORCE_SOFT"]
    slot_id: int
    version: Optional[int] = None
    removed_personnel: Optional[str] = None
    added_personnel: Optional[str] = None
    reason_code: str
    reason_text: str = Field(..., min_length=10)
    force_soft: bool = False
    dual_charge: bool = False
    dual_charge_reason: Optional[str] = None


class RosterTransitionRequest(BaseModel):
    note: Optional[str] = None


class DominoPlanRequest(BaseModel):
    roster_id: int
    slot_id: int
    absent_personnel_id: str


class ShockwaveSimulateRequest(BaseModel):
    station_id: int
    personnel_id: str
    start_date: date
    end_date: date
    status: str = "CL"
    horizon_hours: int = 72


class HarvestSimulateRequest(BaseModel):
    name: str = "Bandobast Simulation"
    during_start: datetime
    during_end: datetime
    transit_hours: int = 2
    quota: Dict[str, int]
    station_ids: Optional[List[int]] = None


class BandobastCreate(BaseModel):
    name: str
    during_start: datetime
    during_end: datetime
    location: str
    transit_hours: int = 2
    quota: Dict[str, int]


class BroadcastCreate(BaseModel):
    sms: bool = False
    station_id: Optional[int] = None
    body_en: str = Field(..., min_length=1)
    body_kn: Optional[str] = None
