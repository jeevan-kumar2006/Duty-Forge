"""RBAC, row-level scopes (station/subdivision/district), Acting PSI-1 support."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable, List, Optional, Set

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_db
from .security import decode_token

bearer_scheme = HTTPBearer(auto_error=False)


class Role(str, Enum):
    SP = "SP"
    DYSP = "DYSP"
    DCRB = "DCRB"
    SHO = "SHO"
    ACTING_PSI = "ACTING_PSI"
    SW = "SW"
    ASW = "ASW"
    PERSONNEL = "PERSONNEL"
    SYSADMIN = "SYSADMIN"


ALL_ROLES: Set[str] = {r.value for r in Role}
DISTRICT_ROLES: Set[str] = {Role.SP.value, Role.DYSP.value, Role.DCRB.value, Role.SYSADMIN.value}
STATION_ADMIN_ROLES: Set[str] = {Role.SHO.value, Role.ACTING_PSI.value, Role.SYSADMIN.value}
WRITER_ROLES: Set[str] = {Role.SW.value, Role.ASW.value, Role.SHO.value, Role.ACTING_PSI.value, Role.SYSADMIN.value}

# Shared 9-role capability matrix (Engineering Guide Page 2)
ROLE_HOME_WORKSPACE: dict[str, str] = {
    Role.SP.value: "district",
    Role.DYSP.value: "subdivision",
    Role.SHO.value: "command",
    Role.ACTING_PSI.value: "delegated",
    Role.SW.value: "station",
    Role.ASW.value: "tasks",
    Role.PERSONNEL.value: "me",
    Role.DCRB.value: "analytics",
    Role.SYSADMIN.value: "sysadmin",
}

ROLE_BASE_CAPABILITIES: dict[str, frozenset[str]] = {
    Role.SP.value: frozenset({
        "district:command",
        "district:read",
        "incidents:dispatch",
        "incidents:read",
        "reports:export",
        "analytics:read",
        "audit:read",
        "roster:approve",
        "roster:publish",
        "leave:decide",
        "board:read",
    }),
    Role.DYSP.value: frozenset({
        "subdivision:ops",
        "district:read",
        "incidents:dispatch",
        "incidents:read",
        "reports:export",
        "analytics:read",
        "leave:decide",
        "board:read",
    }),
    Role.SHO.value: frozenset({
        "station:command",
        "station:admin",
        "attendance:write",
        "requirements:write",
        "roster:draft",
        "roster:submit",
        "roster:approve",
        "roster:publish",
        "roster:override",
        "leave:decide",
        "incidents:dispatch",
        "incidents:read",
        "reports:export",
        "board:read",
        "rules:write",
        "self:duty",
    }),
    # ACTING_PSI operational capabilities are granted ONLY when an active StationCharge exists
    Role.ACTING_PSI.value: frozenset({
        "delegated:command",
        "board:read",
        "self:duty",
    }),
    Role.SW.value: frozenset({
        "station:admin",
        "attendance:write",
        "requirements:write",
        "roster:draft",
        "roster:submit",
        "board:read",
        "self:duty",
    }),
    Role.ASW.value: frozenset({
        "assigned:tasks",
        "attendance:write",
        "records:assist",
        "board:read",
        "self:duty",
    }),
    Role.PERSONNEL.value: frozenset({
        "self:duty",
    }),
    Role.DCRB.value: frozenset({
        "analytics:read",
        "district:read",
        "reports:export",
        "audit:read",
        "board:read",
    }),
    # SYSADMIN manages accounts/grants/config/health; operational approvals require separate authority
    Role.SYSADMIN.value: frozenset({
        "sysadmin:manage",
        "district:read",
        "reports:export",
        "audit:read",
        "rules:write",
        "board:read",
    }),
}

ACTING_PSI_DELEGATED_CAPABILITIES: frozenset[str] = frozenset({
    "station:command",
    "station:admin",
    "attendance:write",
    "requirements:write",
    "roster:draft",
    "roster:submit",
    "roster:approve",
    "roster:publish",
    "roster:override",
    "leave:decide",
    "incidents:dispatch",
    "incidents:read",
    "reports:export",
    "rules:write",
})


@dataclass(frozen=True)
class ScopeGrant:
    station_id: Optional[int] = None
    subdivision_id: Optional[int] = None
    district_id: Optional[int] = None


@dataclass
class UserPrincipal:
    user_id: str
    username: str
    role: str
    display_name: Optional[str] = None
    personnel_id: Optional[str] = None
    station_ids: Set[int] = field(default_factory=set)
    subdivision_ids: Set[int] = field(default_factory=set)
    district_ids: Set[int] = field(default_factory=set)
    acting_for: Optional[str] = None
    acting_for_name: Optional[str] = None
    acting_station_ids: Set[int] = field(default_factory=set)
    acting_until: Optional[datetime] = None
    capabilities: Set[str] = field(default_factory=set)
    ip: Optional[str] = None

    @property
    def home_workspace(self) -> str:
        return ROLE_HOME_WORKSPACE.get(self.role, "me")

    @property
    def has_active_delegation(self) -> bool:
        if not (self.acting_station_ids or self.acting_for):
            return False
        if self.acting_until is not None and _as_utc(self.acting_until) < datetime.now(timezone.utc):
            return False
        return True

    @property
    def is_district_wide(self) -> bool:
        return self.role in {Role.SP.value, Role.DCRB.value, Role.SYSADMIN.value} or bool(self.district_ids)

    def can_access_station(self, station_id: int, subdivision_id: Optional[int] = None) -> bool:
        if self.role in {Role.SP.value, Role.DCRB.value, Role.SYSADMIN.value}:
            return True
        if self.district_ids:
            return True
        if station_id in self.station_ids or station_id in self.acting_station_ids:
            return True
        if subdivision_id is not None and subdivision_id in self.subdivision_ids:
            return True
        return False

    def has_capability(self, cap: str) -> bool:
        return cap in self.capabilities

    def has_any_role(self, allowed: Iterable[str | Role]) -> bool:
        allowed_set = {r.value if isinstance(r, Role) else r for r in allowed}
        if self.role == Role.ACTING_PSI.value:
            # Delegated command roles require an active non-expired StationCharge grant
            if self.role in allowed_set or Role.SHO.value in allowed_set:
                if self.has_active_delegation:
                    return True
                # Without active delegation, ACTING_PSI retains only non-command self-service
                return False
        if self.role in allowed_set:
            return True
        return False

    def can_view_pii(self, target_personnel_id: str, station_id: int, subdivision_id: Optional[int] = None) -> bool:
        if self.personnel_id and self.personnel_id == target_personnel_id:
            return True
        if self.role == Role.PERSONNEL.value:
            return False
        if self.role in {Role.SP.value, Role.SYSADMIN.value, Role.DCRB.value}:
            return True
        if self.role == Role.DYSP.value:
            return self.can_access_station(station_id, subdivision_id)
        if self.role in {Role.SHO.value, Role.ACTING_PSI.value, Role.SW.value, Role.ASW.value}:
            return self.can_access_station(station_id, subdivision_id)
        return False


async def build_principal_for_user(
    db: AsyncSession,
    user: Any,
    *,
    ip: Optional[str] = None,
) -> UserPrincipal:
    from ..models.auth import AppUser, UserScope
    from ..models.static import Station, StationCharge

    scopes_res = await db.execute(select(UserScope).where(UserScope.user_id == user.id))
    scopes = scopes_res.scalars().all()
    station_ids: Set[int] = set()
    subdivision_ids: Set[int] = set()
    district_ids: Set[int] = set()

    for sc in scopes:
        if sc.station_id is not None:
            station_ids.add(sc.station_id)
        if sc.subdivision_id is not None:
            subdivision_ids.add(sc.subdivision_id)
        if sc.district_id is not None:
            district_ids.add(sc.district_id)

    # District grants must not widen the subdivision supervisor's jurisdiction.
    if user.role == Role.DYSP.value:
        district_ids.clear()
        station_ids.clear()
    # Expand subdivision scopes into concrete station_ids for convenient filtering
    if subdivision_ids:
        st_res = await db.execute(select(Station.id).where(Station.subdivision_id.in_(subdivision_ids)))
        station_ids.update(st_res.scalars().all())
    if district_ids:
        st_res = await db.execute(select(Station.id))
        station_ids.update(st_res.scalars().all())

    # Resolve Acting PSI-1 station_charge delegation and expiry
    acting_for: Optional[str] = None
    acting_for_name: Optional[str] = None
    acting_station_ids: Set[int] = set()
    acting_until: Optional[datetime] = None
    if user.personnel_id and user.role in {Role.ACTING_PSI.value, Role.SHO.value}:
        now = datetime.now(timezone.utc)
        ch_res = await db.execute(
            select(StationCharge).where(
                StationCharge.personnel_id == user.personnel_id,
                StationCharge.acting.is_(True),
            )
        )
        for ch in ch_res.scalars().all():
            start_ok = ch.during_start is None or _as_utc(ch.during_start) <= now
            end_ok = ch.during_end is None or _as_utc(ch.during_end) >= now
            if start_ok and end_ok:
                acting_station_ids.add(ch.station_id)
                station_ids.add(ch.station_id)
                if ch.during_end is not None:
                    end_utc = _as_utc(ch.during_end)
                    if acting_until is None or end_utc > acting_until:
                        acting_until = end_utc
                # Find the nominal SHO / PI for this station to record as acting_for
                pi_res = await db.execute(
                    select(AppUser).join(UserScope, UserScope.user_id == AppUser.id).where(
                        AppUser.role == Role.SHO.value,
                        UserScope.station_id == ch.station_id,
                    )
                )
                sho_user = pi_res.scalars().first()
                acting_for = str(sho_user.id) if sho_user else f"station_charge:{ch.station_id}"
                acting_for_name = (sho_user.display_name or sho_user.username) if sho_user else f"Station {ch.station_id} SHO"

    caps: Set[str] = set(ROLE_BASE_CAPABILITIES.get(user.role, frozenset()))
    if user.role == Role.ACTING_PSI.value and acting_station_ids:
        caps.update(ACTING_PSI_DELEGATED_CAPABILITIES)
    if user.personnel_id:
        caps.add("self:duty")
    else:
        caps.discard("self:duty")

    return UserPrincipal(
        user_id=str(user.id),
        username=user.username,
        role=user.role,
        display_name=user.display_name,
        personnel_id=str(user.personnel_id) if user.personnel_id else None,
        station_ids=station_ids,
        subdivision_ids=subdivision_ids,
        district_ids=district_ids,
        acting_for=acting_for,
        acting_for_name=acting_for_name,
        acting_station_ids=acting_station_ids,
        acting_until=acting_until,
        capabilities=caps,
        ip=ip,
    )


async def _load_principal(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> UserPrincipal:
    from ..models.auth import AppUser

    token: Optional[str] = None
    if creds is not None and creds.scheme.lower() == "bearer":
        token = creds.credentials
    elif "token" in request.query_params:
        # Allow SSE EventSource token via query param
        token = request.query_params["token"]

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(token, expected_type="access")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")

    res = await db.execute(select(AppUser).where(AppUser.id == user_id))
    user = res.scalar_one_or_none()
    if user is None or user.disabled:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or not found")

    ip = request.client.host if request.client else None
    return await build_principal_for_user(db, user, ip=ip)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def get_current_user(principal: UserPrincipal = Depends(_load_principal)) -> UserPrincipal:
    return principal


def require_roles(*allowed_roles: Role | str):
    """Dependency requiring the authenticated user to hold one of the allowed roles."""

    async def _checker(user: UserPrincipal = Depends(get_current_user)) -> UserPrincipal:
        if allowed_roles and not user.has_any_role(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted for this action",
            )
        return user

    return _checker


def require(roles: Iterable[Role | str], scope: str = "any"):
    """Alias matching docs: require(role, scope) dependency factory."""
    role_tuple = tuple(roles)

    async def _checker(
        request: Request,
        user: UserPrincipal = Depends(get_current_user),
    ) -> UserPrincipal:
        if role_tuple and not user.has_any_role(role_tuple):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' lacks permission for scope '{scope}'",
            )
        # If station_id is present as a path param, enforce station scope
        sid_raw = request.path_params.get("station_id") or request.path_params.get("station")
        if scope == "station" and sid_raw is not None:
            try:
                sid = int(sid_raw)
                assert_station_scope(user, sid)
            except ValueError:
                pass
        return user

    return _checker


def assert_station_scope(user: UserPrincipal, station_id: int, subdivision_id: Optional[int] = None) -> None:
    if not user.can_access_station(station_id, subdivision_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied for station {station_id}",
        )


def allowed_station_ids(user: UserPrincipal) -> Optional[Set[int]]:
    """Return None if district-wide unrestricted, else set of permitted station IDs."""
    if user.role in {Role.SP.value, Role.DCRB.value, Role.SYSADMIN.value} or user.district_ids:
        return None
    return set(user.station_ids) | set(user.acting_station_ids)
