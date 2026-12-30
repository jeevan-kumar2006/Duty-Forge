"""Provider-independent SMS service with safe TextBee integration, idempotency, allowlist, daily cap, and dry-run mode.

Security & Privacy:
- Credentials live strictly in environment variables (SMS_PROVIDER, TEXTBEE_API_KEY, TEXTBEE_DEVICE_ID,
  TEXTBEE_SIM_SLOT, TEXTBEE_DRY_RUN, TEXTBEE_DAILY_CAP, TEXTBEE_ALLOWED_PHONES).
- TEXTBEE_DRY_RUN defaults to true so real SMS is NEVER sent without explicit authorization.
- Plain-ASCII templates (<= 155 chars, zero emojis/Unicode) guarantee single-segment GSM-7 delivery and exclude sensitive details.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, time, timezone
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.dynamic import SmsOutbox

logger = logging.getLogger(__name__)

# Server-side runtime arming gate — ALWAYS starts False on backend startup
_sms_live_armed: bool = False


def is_sms_live_armed() -> bool:
    return _sms_live_armed


def set_sms_live_armed(enabled: bool) -> bool:
    global _sms_live_armed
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
    db.add(rec)
    await db.flush()
    return rec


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
) -> Dict[str, int]:
    """Process queued SMS messages via TextBee or simulated mode with dry-run, allowlist, daily cap, and 429 guardrails."""
    provider = os.getenv("SMS_PROVIDER", "simulated").strip().lower() or "simulated"
    dry_run = os.getenv("TEXTBEE_DRY_RUN", "true").strip().lower() != "false"
    daily_cap = int(os.getenv("TEXTBEE_DAILY_CAP", "40"))
    allowed_phones = get_allowed_phones_from_env()
    api_key = os.getenv("TEXTBEE_API_KEY", "").strip()
    device_id = os.getenv("TEXTBEE_DEVICE_ID", "").strip()
    sim_slot_raw = os.getenv("TEXTBEE_SIM_SLOT", "").strip()

    rows = (
        await db.execute(
            select(SmsOutbox)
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
            rec.last_error = "Outbound SMS disarmed (arm via Shift+1 or POST /api/v1/notifications/sms/mode)"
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
            body["simSlot"] = int(sim_slot_raw)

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
                rec.status = "SENT"
                rec.provider_message_id = r.headers.get("X-Message-Id") or f"tb-{uuid4().hex[:10]}"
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
                rec.last_error = f"HTTP {r.status_code}"
                rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
                failed += 1
        except Exception as exc:
            rec.last_error = str(exc)[:200]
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
