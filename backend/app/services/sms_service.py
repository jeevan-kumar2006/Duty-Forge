"""Provider-independent SMS service with verified E.164 numbers, idempotency, retries, EN/KN templates, and simulated mode.

Security & Privacy:
- Credentials live strictly in environment variables (SMS_PROVIDER, SMS_ENABLED, SMS_API_KEY, SMS_SENDER_ID, SMS_WEBHOOK_URL).
- Real SMS transmission is NEVER performed unless SMS_ENABLED=true AND a non-simulated provider is explicitly configured.
- Templates exclude sensitive operational details (no case numbers, tactical targets, or PII).
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.dynamic import SmsOutbox

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")

SMS_TEMPLATES: Dict[str, Dict[str, str]] = {
    "ROSTER_PUBLISHED": {
        "en": "DutyForge: Your duty schedule ({period}) is published. Sign in to DutyForge to view and acknowledge.",
        "kn": "DutyForge: ನಿಮ್ಮ ಕರ್ತವ್ಯ ಪಟ್ಟಿ ({period}) ಪ್ರಕಟವಾಗಿದೆ. ವಿವರಗಳಿಗೆ DutyForge ಪೋರ್ಟಲ್ ಪರಿಶೀಲಿಸಿ.",
    },
    "DUTY_CHANGED": {
        "en": "DutyForge: Your scheduled duty has been updated ({action}). Check DutyForge for revised timing.",
        "kn": "DutyForge: ನಿಮ್ಮ ಕರ್ತವ್ಯದಲ್ಲಿ ಬದಲಾವಣೆ ಆಗಿದೆ ({action}). ಪರಿಷ್ಕೃತ ಸಮಯಕ್ಕೆ DutyForge ಪರಿಶೀಲಿಸಿ.",
    },
    "DUTY_CANCELLED": {
        "en": "DutyForge: A previously scheduled duty was cancelled or reassigned. Check DutyForge for updates.",
        "kn": "DutyForge: ಹಿಂದಿನ ಕರ್ತವ್ಯ ರದ್ದಾಗಿದೆ ಅಥವಾ ಬದಲಿಸಲಾಗಿದೆ. ನವೀಕರಣಗಳಿಗೆ DutyForge ಪರಿಶೀಲಿಸಿ.",
    },
    "DUTY_REMINDER": {
        "en": "DutyForge Reminder: You have an upcoming shift starting soon. Please report on time.",
        "kn": "DutyForge ಜ್ಞಾಪನೆ: ನಿಮ್ಮ ಮುಂದಿನ ಕರ್ತವ್ಯ ಶೀಘ್ರದಲ್ಲೇ ಪ್ರಾರಂಭವಾಗಲಿದೆ. ಸಮಯಕ್ಕೆ ಹಾಜರಾಗಿ.",
    },
    "EMERGENCY_ASSIGNED": {
        "en": "DutyForge Alert: Priority response duty assigned. Open DutyForge immediately to acknowledge.",
        "kn": "DutyForge ಎಚ್ಚರಿಕೆ: ತುರ್ತು ಕರ್ತವ್ಯ ನಿಯೋಜಿಸಲಾಗಿದೆ. ದೃಢೀಕರಿಸಲು ತಕ್ಷಣ DutyForge ತೆರೆಯಿರಿ.",
    },
    "LEAVE_DECIDED": {
        "en": "DutyForge: Your leave request status is now {state}. Check DutyForge for details.",
        "kn": "DutyForge: ನಿಮ್ಮ ರಜೆ ಅರ್ಜಿಯ ಸ್ಥಿತಿ {state} ಆಗಿದೆ. ವಿವರಗಳಿಗೆ DutyForge ಪರಿಶೀಲಿಸಿ.",
    },
}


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


def render_sms_template(template_code: str, lang: str = "en", **params: Any) -> str:
    """Render an EN/KN SMS message excluding sensitive operational details."""
    tpl_group = SMS_TEMPLATES.get(template_code, SMS_TEMPLATES["DUTY_CHANGED"])
    chosen_lang = "kn" if lang == "kn" else "en"
    raw = tpl_group.get(chosen_lang) or tpl_group["en"]
    safe_params = {k: str(v)[:40] for k, v in params.items()}
    try:
        return raw.format(**safe_params)
    except KeyError:
        return raw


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
) -> Optional[SmsOutbox]:
    """Idempotently enqueue an SMS message if a verified phone number exists."""
    phone = normalize_verified_phone(phone_raw)
    if not phone:
        return None

    existing = (
        await db.execute(select(SmsOutbox).where(SmsOutbox.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    msg = render_sms_template(template_code, lang=lang, **(params or {}))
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


async def dispatch_queued_sms(db: AsyncSession, *, max_batch: int = 50, max_attempts: int = 3) -> Dict[str, int]:
    """Process queued SMS messages. Uses simulated delivery unless SMS_ENABLED=true and external provider is configured."""
    sms_enabled = os.getenv("SMS_ENABLED", "false").strip().lower() == "true"
    provider = os.getenv("SMS_PROVIDER", "simulated").strip().lower() or "simulated"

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
    failed = 0
    now = datetime.now(timezone.utc)

    for rec in rows:
        rec.attempts = int(rec.attempts or 0) + 1
        rec.provider = provider if sms_enabled else "simulated"
        if not sms_enabled or provider == "simulated":
            rec.status = "SIMULATED"
            rec.provider_message_id = f"sim-{uuid4().hex[:12]}"
            rec.sent_at = now
            rec.last_error = None
            simulated += 1
            continue

        # External provider hook (only when explicitly authorized via SMS_ENABLED=true + credentials)
        api_key = os.getenv("SMS_API_KEY", "").strip()
        if not api_key:
            rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
            rec.last_error = f"SMS_API_KEY not configured for provider '{provider}'"
            failed += 1
            continue

        # Provider adapter placeholder (HTTP webhook / Twilio / MSG91) — fail-closed if endpoint unset
        webhook_url = os.getenv("SMS_WEBHOOK_URL", "").strip()
        if not webhook_url:
            rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
            rec.last_error = f"SMS_WEBHOOK_URL not configured for provider '{provider}'"
            failed += 1
            continue

        try:
            import httpx

            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    webhook_url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "to": rec.phone_e164,
                        "message": rec.message_text,
                        "sender_id": os.getenv("SMS_SENDER_ID", "DTYFRG"),
                        "idempotency_key": rec.idempotency_key,
                    },
                )
                if 200 <= r.status_code < 300:
                    rec.status = "SENT"
                    rec.provider_message_id = r.headers.get("X-Message-Id") or f"{provider}-{uuid4().hex[:10]}"
                    rec.sent_at = now
                    rec.last_error = None
                    sent += 1
                else:
                    rec.last_error = f"HTTP {r.status_code}"
                    rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
                    failed += 1
        except Exception as exc:
            rec.last_error = str(exc)[:200]
            rec.status = "FAILED" if rec.attempts >= max_attempts else "QUEUED"
            failed += 1

    await db.commit()
    return {"processed": len(rows), "sent": sent, "simulated": simulated, "failed": failed}
