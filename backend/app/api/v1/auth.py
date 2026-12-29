"""Authentication endpoints: login, refresh, logout, me."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit
from ...core.config import settings
from ...core.db import get_db
from ...core.rbac import UserPrincipal, get_current_user
from ...core.security import create_token, decode_token, verify_password
from ...models.auth import AppUser, UserScope
from ...schemas.auth import LoginRequest, RefreshRequest, TokenResponse, UserInfo

router = APIRouter(prefix="/auth", tags=["auth"])

LEGACY_USERNAME_ALIASES: dict[str, str] = {
    "sho.vinobanagar": "sho",
    "sw.vinobanagar": "sw",
    "asw.vinobanagar": "asw",
    "acting_psi.vinobanagar": "acting_psi",
    "psi1.vinobanagar": "acting_psi",
    "sp.shivamogga": "sp",
    "dysp.urban": "dysp",
    "dysp.city": "dysp",
    "dcrb.shivamogga": "dcrb",
    "pc1823.vinobanagar": "pc1074",
    "pc1074.vinobanagar": "pc1074",
}


def normalize_username(raw: str) -> str:
    cleaned = raw.strip().lower()
    return LEGACY_USERNAME_ALIASES.get(cleaned, cleaned)


async def _build_user_info(db: AsyncSession, user: AppUser) -> UserInfo:
    scopes = (await db.execute(select(UserScope).where(UserScope.user_id == user.id))).scalars().all()
    return UserInfo(
        id=str(user.id),
        username=user.username,
        role=user.role,
        display_name=user.display_name,
        personnel_id=str(user.personnel_id) if user.personnel_id else None,
        station_ids=[s.station_id for s in scopes if s.station_id is not None],
        subdivision_ids=[s.subdivision_id for s in scopes if s.subdivision_id is not None],
        district_ids=[s.district_id for s in scopes if s.district_id is not None],
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    lookup_username = normalize_username(body.username)
    user = (
        await db.execute(select(AppUser).where(func.lower(AppUser.username) == lookup_username))
    ).scalar_one_or_none()
    if user is None or user.disabled or not verify_password(body.password, user.pwd_argon2):
        await append_audit(
            db,
            action="LOGIN_FAILED",
            entity="auth",
            entity_id=lookup_username,
            reason="invalid credentials",
            ip=request.client.host if request.client else None,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    claims = {"username": user.username, "role": user.role}
    access = create_token(str(user.id), claims, token_type="access")
    refresh = create_token(str(user.id), claims, token_type="refresh")
    user_info = await _build_user_info(db, user)

    await append_audit(
        db,
        action="LOGIN_OK",
        entity="auth",
        entity_id=str(user.id),
        actor=str(user.id),
        actor_role=user.role,
        ip=request.client.host if request.client else None,
    )
    await db.commit()
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_minutes * 60,
        user=user_info,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        payload = decode_token(body.refresh_token, expected_type="refresh")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    uid = payload.get("sub")
    user = (await db.execute(select(AppUser).where(AppUser.id == uid))).scalar_one_or_none()
    if user is None or user.disabled:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")
    claims = {"username": user.username, "role": user.role}
    return TokenResponse(
        access_token=create_token(str(user.id), claims, token_type="access"),
        refresh_token=create_token(str(user.id), claims, token_type="refresh"),
        expires_in=settings.access_token_minutes * 60,
        user=await _build_user_info(db, user),
    )


@router.post("/logout")
async def logout(user: UserPrincipal = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await append_audit(
        db,
        action="LOGOUT",
        entity="auth",
        entity_id=user.user_id,
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        ip=user.ip,
    )
    await db.commit()
    return {"ok": True}


@router.get("/me", response_model=UserInfo)
async def me(user: UserPrincipal = Depends(get_current_user)):
    return UserInfo(
        id=user.user_id,
        username=user.username,
        role=user.role,
        personnel_id=user.personnel_id,
        station_ids=sorted(user.station_ids),
        subdivision_ids=sorted(user.subdivision_ids),
        district_ids=sorted(user.district_ids),
        acting_for=user.acting_for,
    )
