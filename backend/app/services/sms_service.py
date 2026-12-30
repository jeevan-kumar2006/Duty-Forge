"""Provider-independent SMS service with safe TextBee integration, idempotency, allowlist, daily cap, and dry-run mode.

Security & Privacy:
- Credentials live strictly in environment variables (SMS_PROVIDER, TEXTBEE_API_KEY, TEXTBEE_DEVICE_ID,
  TEXTBEE_SIM_SLOT, TEXTBEE_DRY_RUN, TEXTBEE_DAILY_CAP, TEXTBEE_ALLOWED_PHONES).
- TEXTBEE_DRY_RUN defaults to true so real SMS is NEVER sent without explicit authorization.
- Plain-ASCII templates (<= 155 chars, zero emojis/Unicode) guarantee single-segment GSM-7 delivery and exclude sensitive details.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, time, timezone
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.dynamic import SmsOutbox, Assignment, Roster, RosterSlot
from ..models.static import Personnel
from ..core.security import decrypt_pii

logger = logging.getLogger(__name__)

# Server-side runtime arming gate — ALWAYS starts False on backend startup
_sms_live_armed: bool = False
_armed_since: Optional[datetime] = None
_dispatch_lock = asyncio.Lock()


def sms_mode():
    provider = os.getenv("SMS_PROVIDER", "simulated").strip().lower()
    problems = []
    if provider != "textbee":
        problems.append("Set SMS_PROVIDER=textbee")
    if not os.getenv("TEXTBEE_API_KEY", "").strip():
        problems.append("Add TEXTBEE_API_KEY")
    if os.getenv("TEXTBEE_DRY_RUN", "true").strip().lower() != "false":
        problems.append("Set TEXTBEE_DRY_RUN=false for live SMS")
    allowed = get_allowed_phones_from_env()
    if not allowed:
        problems.append("Add a valid number to TEXTBEE_ALLOWED_PHONES")
    slot = os.getenv("TEXTBEE_SIM_SLOT", "").strip()
    if slot and slot not in tuple("01234567"):
        problems.append("Use 0 for SIM 1 or 1 for SIM 2, or leave TEXTBEE_SIM_SLOT empty")
    cap = os.getenv("TEXTBEE_DAILY_CAP", "40").strip()
    if not cap.isdecimal() or not 0 < int(cap):
        problems.append("Set a positive TEXTBEE_DAILY_CAP")
    return {"enabled": _sms_live_armed and not problems, "provider": provider,
            "problems": problems, "allowed_count": len(allowed),
            "device": "configured" if os.getenv("TEXTBEE_DEVICE_ID", "").strip() else "default"}



def is_sms_live_armed() -> bool:
    return _sms_live_armed


def set_sms_live_armed(enabled: bool) -> bool:
    global _sms_live_armed, _armed_since
    if enabled and not _sms_live_armed:
        _armed_since = datetime.now(timezone.utc)
    if not enabled:
        _armed_since = None
    _sms_live_armed = bool(enabled)
    return _sms_live_armed


TEXTBEE_ENDPOINT = "https://api.textbee.dev/api/v1/gateway/send-sms"
MAX_ASCII_SMS_LEN = 155
_PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")

SMS_TEMPLATES: Dict[str, Dict[str, str]] = {
    "ROSTER_PUBLISHED": {
        "en": "DutyForge: Your {period} duty roster ({start_date}) is published. Sign in to DutyForge to view and acknowledge.",
        "kn": "DutyForge: Nimma {period} duty roster ({start_date}) published. Sign in to DutyForge to acknowledge.",
    },
    "DUTY_ASSIGNED": {
        "en": "DutyForge: You are assigned a duty update ({start_date}). Sign in to DutyForge to view details.",
        "kn": "DutyForge: New duty update ({start_date}) assigned. Check DutyForge portal.",
    },
    "DUTY_REMOVED": {
        "en": "DutyForge: Your scheduled duty ({start_date}) was reassigned or updated. Sign in to DutyForge for details.",
        "kn": "DutyForge: Scheduled duty ({start_date}) reassigned. Check DutyForge portal.",
    },
    "DUTY_CHANGED": {
        "en": "DutyForge: Your duty schedule was updated ({action}). Check DutyForge for revised timing.",
        "kn": "DutyForge: Duty schedule updated ({action}). Check DutyForge portal.",
    },
    "DUTY_CANCELLED": {
        "en": "DutyForge: A previously scheduled duty was cancelled or reassigned. Check DutyForge for updates.",
        "kn": "DutyForge: Scheduled duty cancelled or reassigned. Check DutyForge portal.",
    },
    "DUTY_REMINDER": {
        "en": "DutyForge Reminder: You have an upcoming shift starting soon. Please report on time.",
        "kn": "DutyForge Reminder: Upcoming shift starting soon. Report on time.",
    },
    "CRITICAL_SHORTAGE": {
        "en": "DutyForge Alert: {count} critical unfilled duty slot(s) at {station}. Review roster immediately.",
        "kn": "DutyForge Alert: {count} critical unfilled slot(s) at {station}. Review immediately.",
    },
    "NOTICE": {"en": "DutyForge: You have a new command notice. Sign in to read it."},
    "UPDATE": {"en": "DutyForge: {topic}. Sign in to check your updates."},
    "SMS_TEST": {
        "en": "DutyForge Test SMS: Gateway check OK ({ts}).",
        "kn": "DutyForge Test SMS: Gateway check OK ({ts}).",
    },
}


def sanitize_ascii_sms(text: str, max_len: int = MAX_ASCII_SMS_LEN) -> str:
    """Enforce strict plain-ASCII <= 155 characters with zero emojis/Unicode."""
    ascii_only = text.encode("ascii", "ignore").decode("ascii")
    collapsed = re.sub(r"\s+", " ", ascii_only).strip()
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3].rstrip() + "..."


def normalize_verified_phone(raw_phone: Optional[str]) -> Optional[str]:
    """Normalize Indian/E.164 phone numbers; return None if missing or invalid/masked."""
    if not raw_phone:
        return None
    cleaned = re.sub(r"[\s\-()]", "", raw_phone.strip())
    if "*" in cleaned or "X" in cleaned.upper():
        return None
    if not _PHONE_RE.match(cleaned):
        return None
    if len(cleaned) == 10 and not cleaned.startswith("+"):
        return f"+91{cleaned}"
    return cleaned if cleaned.startswith("+") else f"+{cleaned}"


def get_allowed_phones_from_env() -> Set[str]:
    raw = os.getenv("TEXTBEE_ALLOWED_PHONES", "")
    out: Set[str] = set()
    for part in raw.split(","):
        norm = normalize_verified_phone(part)
        if norm:
            out.add(norm)
    return out


def render_sms_template(template_code: str, lang: str = "en", **params: Any) -> str:
    """Render a plain-ASCII <= 155 char SMS message excluding sensitive operational details."""
    tpl_group = SMS_TEMPLATES.get(template_code, SMS_TEMPLATES["DUTY_CHANGED"])
    chosen_lang = "kn" if lang == "kn" else "en"
    raw = tpl_group.get(chosen_lang) or tpl_group["en"]
    safe_params = {k: sanitize_ascii_sms(str(v), 36) for k, v in params.items()}
    try:
        rendered = raw.format(**safe_params)
    except KeyError:
        rendered = raw
    return sanitize_ascii_sms(rendered, MAX_ASCII_SMS_LEN)


async def enqueue_sms(
    db: AsyncSession,
    *,
    idempotency_key: str,
    phone_raw: Optional[str],
    template_code: str,
    lang: str = "en",
    personnel_id: Optional[str] = None,
    station_id: Optional[int] = None,
    ref_entity: Optional[str] = None,
    ref_id: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    custom_message: Optional[str] = None,
    require_allowlist: bool = False,
) -> Optional[SmsOutbox]:
    """Idempotently enqueue a plain-ASCII <=155 char SMS message if a verified phone exists."""
    phone = normalize_verified_phone(phone_raw)
    if not phone:
        return None

    if require_allowlist:
        allowed = get_allowed_phones_from_env()
        if phone not in allowed:
            return None

    existing = (
        await db.execute(select(SmsOutbox).where(SmsOutbox.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    msg = (
        sanitize_ascii_sms(custom_message, MAX_ASCII_SMS_LEN)
        if custom_message
        else render_sms_template(template_code, lang=lang, **(params or {}))
    )
    provider = os.getenv("SMS_PROVIDER", "simulated").strip().lower() or "simulated"
    rec = SmsOutbox(
        idempotency_key=idempotency_key,
        personnel_id=personnel_id,
        station_id=station_id,
        phone_e164=phone,
        lang="kn" if lang == "kn" else "en",
        template_code=template_code,
        message_text=msg,
        ref_entity=ref_entity,
        ref_id=str(ref_id) if ref_id is not None else None,
        status="QUEUED",
        provider=provider,
        attempts=0,
        created_at=datetime.now(timezone.utc),
    )
    if provider == "textbee" and not _sms_live_armed:
        # Distinguish messages queued in the same clock tick as arming.
        rec.provider = "disarmed"
    if require_allowlist and not sms_mode()["enabled"]:
        # Draft/offline actions must never turn into live sends after arming.
        rec.status = "DISARMED"
        rec.last_error = "Live SMS was off when this event occurred"
    db.add(rec)
    await db.flush()
    return rec


async def officer_alert(db, pid, station_id, key, topic, *, notice=False):
    if not pid or not sms_mode()["enabled"]:
        return None
    officer = await db.get(Personnel, pid)
    if not officer or not officer.active or officer.station_id != station_id:
        return None
    try:
        phone = decrypt_pii(officer.phone_enc)
    except Exception:
        return None
    return await enqueue_sms(db, idempotency_key=key, phone_raw=phone,
                             template_code="NOTICE" if notice else "UPDATE",
                             personnel_id=pid, station_id=station_id, require_allowlist=True,
                             params={"topic": topic})


async def cancel_obsolete_sms(
    db: AsyncSession,
    *,
    ref_entity: str,
    ref_id: str,
) -> int:
    """Cancel any still-queued SMS reminders/alerts for a voided/cancelled duty or leave."""
    res = await db.execute(
        update(SmsOutbox)
        .where(
            SmsOutbox.ref_entity == ref_entity,
            SmsOutbox.ref_id == str(ref_id),
            SmsOutbox.status == "QUEUED",
        )
        .values(status="CANCELLED")
    )
    return int(res.rowcount or 0)


async def _sent_today_count(db: AsyncSession) -> int:
    today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    val = await db.scalar(
        select(func.count(SmsOutbox.id)).where(
            SmsOutbox.status == "SENT",
            SmsOutbox.sent_at >= today_start,
        )
    )
    return int(val or 0)


async def dispatch_queued_sms(
    db: AsyncSession,
    *,
    max_batch: int = 50,
    max_attempts: int = 3,
    only_id: Optional[int] = None,
) -> Dict[str, int]:
    async with _dispatch_lock:
        return await _dispatch(db, max_batch, max_attempts, only_id)


async def _dispatch(db, max_batch, max_attempts, only_id):
    """Process queued SMS messages via TextBee or simulated mode with dry-run, allowlist, daily cap, and 429 guardrails."""
    provider = os.getenv("SMS_PROVIDER", "simulated").strip().lower() or "simulated"
    dry_run = os.getenv("TEXTBEE_DRY_RUN", "true").strip().lower() != "false"
    raw_cap = os.getenv("TEXTBEE_DAILY_CAP", "40").strip()
    daily_cap = int(raw_cap) if raw_cap.isdecimal() else 0
    allowed_phones = get_allowed_phones_from_env()
    api_key = os.getenv("TEXTBEE_API_KEY", "").strip()
    device_id = os.getenv("TEXTBEE_DEVICE_ID", "").strip()
    sim_slot_raw = os.getenv("TEXTBEE_SIM_SLOT", "").strip()

    rows = (
        await db.execute(
            select(SmsOutbox).where(SmsOutbox.id == only_id if only_id is not None else True)
            .where(SmsOutbox.status == "QUEUED", SmsOutbox.attempts < max_attempts)
            .order_by(SmsOutbox.id.asc())
            .limit(max_batch)
        )
    ).scalars().all()

    sent = 0
    simulated = 0
    dry_run_count = 0
    disarmed = 0
    skipped = 0
    failed = 0
    now = datetime.now(timezone.utc)
    sent_today = await _sent_today_count(db) if provider == "textbee" else 0

    for rec in rows:
        created = rec.created_at if rec.created_at.tzinfo else rec.created_at.replace(tzinfo=timezone.utc)
        if provider == "textbee" and not dry_run and _armed_since and (
            created < _armed_since or rec.provider != "textbee" or (now - created).total_seconds() > 900
        ):
            rec.status, rec.last_error = "CANCELLED", "Stale or pre-arming message"
            skipped += 1
            continue
        if provider == "textbee" and not dry_run and rec.personnel_id:
            officer = await db.get(Personnel, rec.personnel_id)
            try:
                current_phone = normalize_verified_phone(decrypt_pii(officer.phone_enc)) if officer else None
            except Exception:
                current_phone = None
            if not officer or not officer.active or current_phone != rec.phone_e164:
                rec.status, rec.last_error = "CANCELLED", "Recipient contact changed or unavailable"
                skipped += 1
                continue
        if rec.template_code == "DUTY_REMINDER" and rec.ref_entity == "assignment" and rec.ref_id:
            active = await db.scalar(select(Assignment.id).join(RosterSlot, Assignment.slot_id == RosterSlot.id)
                .join(Roster, RosterSlot.roster_id == Roster.id).where(
                    Assignment.id == int(rec.ref_id), Assignment.personnel_id == rec.personnel_id,
                    Assignment.voided.is_(False), Assignment.during_start > now, Roster.state == "PUBLISHED"))
            if not active:
                rec.status = "CANCELLED"
                skipped += 1
                continue
        rec.attempts = int(rec.attempts or 0) + 1
        rec.provider = provider
        rec.message_text = sanitize_ascii_sms(rec.message_text, MAX_ASCII_SMS_LEN)

        if provider != "textbee":
            rec.status = "SIMULATED"
            rec.provider_message_id = f"sim-{uuid4().hex[:12]}"
            rec.sent_at = now
            rec.last_error = None
            simulated += 1
            continue

        # TextBee guardrails BEFORE any network call:
        # 1. Allowlist check (enforced whenever TEXTBEE_ALLOWED_PHONES is set or live mode is enabled)
        if (allowed_phones or not dry_run) and rec.phone_e164 not in allowed_phones:
            rec.status = "SKIPPED_ALLOWLIST"
            rec.last_error = "Recipient phone not in TEXTBEE_ALLOWED_PHONES"
            skipped += 1
            continue

        # 2. Daily cap check (40/day default to stay under 50/day trial limit)
        if sent_today >= daily_cap:
            rec.status = "SKIPPED_CAP"
            rec.last_error = f"TEXTBEE_DAILY_CAP ({daily_cap}) reached for today"
            skipped += 1
            continue

        # 3. Dry-run mode (default true)
        if dry_run:
            rec.status = "DRY_RUN"
            rec.provider_message_id = f"dry-{uuid4().hex[:12]}"
            rec.sent_at = now
            rec.last_error = None
            dry_run_count += 1
            continue

        # 4. Runtime live-arming gate (always starts False on startup)
        if not _sms_live_armed:
            rec.status = "DISARMED"
            rec.last_error = "Enable live SMS in the SMS panel first"
            disarmed += 1
            continue

        if not api_key:
            rec.status = "FAILED"
            rec.last_error = "TEXTBEE_API_KEY not configured"
            failed += 1
            continue

        body: Dict[str, Any] = {
            "recipients": [rec.phone_e164],
            "message": rec.message_text,
        }
        if device_id:
            body["deviceId"] = device_id
        if sim_slot_raw.isdigit():
            body["simSlotIndex"] = int(sim_slot_raw)

        try:
            import httpx

            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    TEXTBEE_ENDPOINT,
                    headers={
                        "x-api-key": api_key,
                        "Idempotency-Key": rec.idempotency_key,
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            if 200 <= r.status_code < 300:
                batch_id = r.headers.get("X-Message-Id")
                try:
                    payload = r.json()
                    data = payload.get("data", payload)
                    if not isinstance(data, dict) or data.get("success") is False:
                        rec.status, rec.last_error = "FAILED", "TextBee did not accept the batch"
                        failed += 1
                        continue
                    batch_id = data.get("smsBatchId") or batch_id
                except (ValueError, AttributeError):
                    if not batch_id:
                        rec.status, rec.last_error = "FAILED", "Invalid TextBee response"
                        failed += 1
                        continue
                if not batch_id:
                    rec.status, rec.last_error = "FAILED", "No TextBee batch confirmation"
                    failed += 1
                    continue
                rec.status = "SENT"  # legacy outbox name for gateway acceptance only
                rec.provider_message_id = str(batch_id)[:128]
                rec.sent_at = now
                rec.last_error = None
                sent += 1
                sent_today += 1
            elif r.status_code == 429:
                # Handle HTTP 429 cleanly without retry storms
                rec.status = "RATE_LIMITED"
                rec.attempts = max_attempts
                rec.last_error = "HTTP 429 rate limited by TextBee gateway"
                failed += 1
            else:
                hint = {400: "Check connected device, SIM and recipient", 401: "Check API key",
                        403: "Check account access", 404: "Check device ID",
                        422: "Invalid request or changed retry payload"}.get(r.status_code, "Gateway error")
                rec.last_error = f"HTTP {r.status_code} - {hint}"
                retry = r.status_code >= 500 or r.status_code in (408, 409)
                rec.status = "QUEUED" if retry and rec.attempts < max_attempts else "FAILED"
                failed += 1
        except Exception as exc:
            rec.last_error = f"Gateway request failed ({type(exc).__name__})"
            rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
            failed += 1

    await db.commit()
    return {
        "processed": len(rows),
        "sent": sent,
        "simulated": simulated,
        "dry_run": dry_run_count,
        "disarmed": disarmed,
        "skipped": skipped,
        "failed": failed,
    }

async def sms_worker():
    """Single Uvicorn worker, same runtime gate as the SMS controls."""
    from ..core.db import SessionLocal
    from .reminders import queue_reminders
    loop = asyncio.get_running_loop()
    next_reminder = 0
    while True:
        await asyncio.sleep(5)
        try:
            if sms_mode()["enabled"]:
                async with SessionLocal() as db:
                    await dispatch_queued_sms(db, max_batch=5)
                    if loop.time() >= next_reminder:
                        next_reminder = loop.time() + 60
                        await queue_reminders(db, None, 1, None)
        except Exception as exc:
            logger.warning("SMS dispatcher failed (%s)", type(exc).__name__)
