"""Security utilities: argon2id password hashing, JWT tokens, PII encryption."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerifyMismatchError

    _HAS_ARGON2 = True
    _ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
except ImportError:  # pragma: no cover - fallback if argon2-cffi unavailable
    _HAS_ARGON2 = False
    _ph = None

try:
    import jwt as _pyjwt

    _HAS_PYJWT = True
except ImportError:  # pragma: no cover - fallback using joserfc/cryptography
    _HAS_PYJWT = False
    _pyjwt = None


def hash_password(password: str) -> str:
    """Hash password with argon2id (or scrypt fallback only when argon2-cffi absent)."""
    if _HAS_ARGON2 and _ph is not None:
        return _ph.hash(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, hashed: str) -> bool:
    """Verify password against argon2id or scrypt hash."""
    if not hashed:
        return False
    if hashed.startswith("$argon2"):
        if not _HAS_ARGON2 or _ph is None:
            return False
        try:
            return _ph.verify(hashed, password)
        except (VerifyMismatchError, InvalidHashError):
            return False
    if hashed.startswith("scrypt$"):
        try:
            _, salt_b64, dk_b64 = hashed.split("$", 2)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(dk_b64)
            actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False
    return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_token(
    subject: str,
    claims: Dict[str, Any],
    token_type: str = "access",
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed JWT (15m access / 7d refresh by default)."""
    now = datetime.now(timezone.utc)
    if expires_delta is None:
        if token_type == "refresh":
            expires_delta = timedelta(days=settings.refresh_token_days)
        else:
            expires_delta = timedelta(minutes=settings.access_token_minutes)

    payload = {
        **claims,
        "sub": subject,
        "typ": token_type,
        "jti": secrets.token_hex(12),
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if _HAS_PYJWT and _pyjwt is not None:
        return _pyjwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    import json

    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(settings.jwt_secret.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{_b64url_encode(sig)}"


def decode_token(token: str, expected_type: Optional[str] = "access") -> Dict[str, Any]:
    """Decode and validate JWT signature, expiry, and token type."""
    if _HAS_PYJWT and _pyjwt is not None:
        try:
            payload = _pyjwt.decode(
                token,
                settings.jwt_secret,
                algorithms=[settings.jwt_algorithm],
            )
        except Exception as exc:
            raise ValueError(f"Invalid token: {exc}") from exc
    else:
        import json

        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token format")
        header, body, sig = parts
        expected_sig = _b64url_encode(
            hmac.new(settings.jwt_secret.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid token signature")
        payload = json.loads(_b64url_decode(body))
        if int(payload.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
            raise ValueError("Token expired")

    if expected_type and payload.get("typ") != expected_type:
        raise ValueError(f"Expected {expected_type} token")
    return payload


def _derive_aes_key(key_material: str) -> bytes:
    return hashlib.sha256(key_material.encode("utf-8")).digest()


def encrypt_pii(value: Optional[str]) -> Optional[bytes]:
    """Encrypt PII field (phone/address) using AES-256-GCM."""
    if value is None or value == "":
        return None
    aesgcm = AESGCM(_derive_aes_key(settings.pii_enc_key))
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, value.encode("utf-8"), None)
    return b"AES1" + nonce + ct


def decrypt_pii(blob: Optional[bytes]) -> Optional[str]:
    """Decrypt PII bytes produced by encrypt_pii."""
    if not blob:
        return None
    if blob.startswith(b"AES1") and len(blob) > 16:
        nonce = blob[4:16]
        ct = blob[16:]
        aesgcm = AESGCM(_derive_aes_key(settings.pii_enc_key))
        return aesgcm.decrypt(nonce, ct, None).decode("utf-8")
    try:
        return blob.decode("utf-8")
    except Exception:
        return None


def mask_phone(phone: Optional[str]) -> Optional[str]:
    """Mask phone number for out-of-scope / non-authorized viewers."""
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) <= 4:
        return "****"
    return f"{'*' * (len(digits) - 4)}{digits[-4:]}"


def mask_address(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    return "[REDACTED]"


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def sha256_bytes(data: bytes | str) -> bytes:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).digest()
