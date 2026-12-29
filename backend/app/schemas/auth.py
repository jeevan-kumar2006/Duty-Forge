"""Auth request/response schemas."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class RefreshRequest(BaseModel):
    refresh_token: str


class UserInfo(BaseModel):
    id: str
    username: str
    role: str
    display_name: Optional[str] = None
    personnel_id: Optional[str] = None
    station_ids: List[int] = Field(default_factory=list)
    subdivision_ids: List[int] = Field(default_factory=list)
    district_ids: List[int] = Field(default_factory=list)
    acting_for: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserInfo
