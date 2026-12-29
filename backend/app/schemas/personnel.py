"""Personnel, service events, skills, and ledger schemas."""
from __future__ import annotations

from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

RankLit = Literal["PI", "PSI", "ASI", "HC", "PC", "HG"]
GenderLit = Literal["M", "F"]
CadreLit = Literal["CIVIL", "ARMED", "AUX"]


class PersonnelCreate(BaseModel):
    station_id: int
    belt_no: str = Field(..., min_length=1)
    official_id: str = Field(..., min_length=1)
    name_en: str = Field(..., min_length=1)
    name_kn: Optional[str] = None
    rank: RankLit
    gender: GenderLit
    cadre: CadreLit = "CIVIL"
    doj: date
    phone: Optional[str] = None
    address: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    display_label: Optional[str] = None


class PersonnelUpdate(BaseModel):
    station_id: Optional[int] = None
    belt_no: Optional[str] = None
    name_en: Optional[str] = None
    name_kn: Optional[str] = None
    rank: Optional[RankLit] = None
    gender: Optional[GenderLit] = None
    cadre: Optional[CadreLit] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    active: Optional[bool] = None
    display_label: Optional[str] = None


class PersonnelOut(BaseModel):
    id: str
    station_id: int
    belt_no: str
    official_id: str
    name_en: str
    name_kn: Optional[str] = None
    rank: str
    gender: str
    cadre: str
    label: str
    is_auxiliary: bool
    doj: date
    phone: Optional[str] = None
    address: Optional[str] = None
    active: bool
    skills: List[str] = Field(default_factory=list)
    pii_masked: bool = False


class ServiceEventCreate(BaseModel):
    kind: Literal["TRANSFER", "PROMOTION", "DEPUTATION", "TRAINING", "OOD", "REVERSION"]
    from_station: Optional[int] = None
    to_station: Optional[int] = None
    from_rank: Optional[str] = None
    to_rank: Optional[str] = None
    effective_start: date
    effective_end: Optional[date] = None
    order_ref: Optional[str] = None


class SkillsUpdate(BaseModel):
    skills: List[Literal["CCTNS", "DRIVER", "CRIME", "SW", "SB", "COMPUTER", "LO"]]
