"""Phase 24 cryptographic helpers: Fernet encryption, RFC 6238 TOTP, recovery codes, device labels, multilingual withdrawal detector."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken


class EncryptionKeyMissingError(RuntimeError):
    """Raised when encryption is attempted without a configured key."""


def _configured_key() -> bytes | None:
    raw = os.getenv("SECURITY_ENCRYPTION_KEY", "").strip()
    if raw:
        return raw.encode("utf-8")
    env = os.getenv("APP_ENV", "development").strip().lower()
    if env in {"development", "testing"}:
        # Derive a stable process-local fallback key only when explicitly allowed in dev/test via env flag
        dev_seed = os.getenv("SECURITY_DEV_FALLBACK_SEED", "").strip()
        if dev_seed:
            return base64.urlsafe_b64encode(hashlib.sha256(dev_seed.encode("utf-8")).digest())
    return None


def get_fernet(*, require_explicit: bool = False) -> Fernet:
    """Return a Fernet instance. Fails closed if no key is configured."""
    raw = os.getenv("SECURITY_ENCRYPTION_KEY", "").strip()
    if raw:
        try:
            return Fernet(raw.encode("utf-8"))
        except Exception:
            raise EncryptionKeyMissingError("SECURITY_ENCRYPTION_KEY is invalid.") from None
    if not require_explicit:
        key = _configured_key()
        if key:
            return Fernet(key)
    raise EncryptionKeyMissingError("SECURITY_ENCRYPTION_KEY is required for encrypted storage and MFA secrets.")


def generate_encryption_key() -> str:
    return Fernet.generate_key().decode("utf-8")


def encrypt_secret(plaintext: str) -> str:
    return get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    try:
        return get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        raise ValueError("Unable to decrypt secret with current key.") from None


def encrypt_bytes(data: bytes) -> bytes:
    return get_fernet().encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    try:
        return get_fernet().decrypt(data)
    except InvalidToken:
        raise ValueError("Encrypted blob failed integrity check.") from None


# --- RFC 6238 TOTP (HMAC-SHA1, 6 digits, 30-second step) ---

def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at_step(secret_b32: str, step: int, digits: int = 6) -> str:
    pad = "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(secret_b32.upper() + pad, casefold=True)
    msg = struct.pack(">Q", step)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def totp_code(secret_b32: str, *, timestamp: float | None = None, period: int = 30) -> str:
    ts = int(timestamp if timestamp is not None else time.time())
    return _totp_at_step(secret_b32, ts // period)


def verify_totp(
    secret_b32: str,
    code: str,
    *,
    last_used_step: int | None = None,
    window: int = 1,
    period: int = 30,
    timestamp: float | None = None,
) -> int | None:
    """Verify a 6-digit TOTP code. Returns matched step int (replay-safe) or None."""
    cleaned = re.sub(r"\s+", "", code or "")
    if not re.fullmatch(r"\d{6}", cleaned):
        return None
    ts = int(timestamp if timestamp is not None else time.time())
    current_step = ts // period
    for delta in range(-window, window + 1):
        step = current_step + delta
        if last_used_step is not None and step <= last_used_step:
            continue
        expected = _totp_at_step(secret_b32, step)
        if hmac.compare_digest(expected, cleaned):
            return step
    return None


def build_otpauth_uri(secret_b32: str, account_email: str, issuer: str = "VoiceAgent") -> str:
    label = quote(f"{issuer}:{account_email}", safe=":@")
    return f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


# --- Recovery codes ---

def generate_recovery_codes(count: int = 8) -> list[str]:
    codes: list[str] = []
    for _ in range(count):
        raw = secrets.token_hex(5).upper()
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def hash_recovery_code(code: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
    return hashlib.sha256(f"mfa-recovery-v1:{normalized}".encode("utf-8")).hexdigest()


def parse_device_label(user_agent: str) -> str:
    ua = (user_agent or "").strip()
    if not ua:
        return "Unknown device"
    browser = "Browser"
    if "Edg/" in ua:
        browser = "Edge"
    elif "Chrome/" in ua and "Chromium/" not in ua:
        browser = "Chrome"
    elif "Firefox/" in ua:
        browser = "Firefox"
    elif "Safari/" in ua and "Chrome/" not in ua:
        browser = "Safari"
    elif "curl/" in ua.lower():
        browser = "CLI Client"
    os_name = "Unknown OS"
    if "Windows" in ua:
        os_name = "Windows"
    elif "Mac OS X" in ua or "Macintosh" in ua:
        os_name = "macOS"
    elif "Android" in ua:
        os_name = "Android"
    elif "iPhone" in ua or "iPad" in ua:
        os_name = "iOS"
    elif "Linux" in ua:
        os_name = "Linux"
    return f"{browser} on {os_name}"[:160]


# --- Multilingual mid-call recording/transcript consent withdrawal detector ---

_WITHDRAWAL_PATTERNS = [
    re.compile(r"\b(?:stop|pause|disable|cancel|end|turn\s+off|don'?t|do\s+not)\s+(?:the\s+)?(?:call\s+)?record(?:ing)?\b", re.I),
    re.compile(r"\b(?:withdraw|revoke)\s+(?:my\s+)?(?:recording|transcript|data)\s+consent\b", re.I),
    re.compile(r"\brecording\s+(?:aapandi|aapu|vaddhu|vaddu|band\s*(?:karo|kijiye|cheyandi)|niruthunga|vendam|stop\s*(?:cheyandi|karo|pannunga))\b", re.I),
    re.compile(r"\b(?:rekarding|rekording)\s+(?:aapandi|band\s*(?:karo|kijiye)|niruthunga)\b", re.I),
    re.compile(r"(?:రికార్డింగ్\s*(?:ఆపండి|వద్దు|ఆపు)|రికార్డ్\s*చేయవద్దు)", re.I),
    re.compile(r"(?:रिकॉर्डिंग\s*(?:बंद|रोक)|रिकॉर्ड\s*मत)", re.I),
    re.compile(r"(?:பதிவு\s*(?:நிறுத்து|வேண்டாம்)|ரெக்கார்டிங்\s*(?:நிறுத்துங்க|வேண்டாம்))", re.I),
]


def detect_recording_withdrawal(text: str) -> str | None:
    """Return the matched withdrawal phrase if the caller requests stopping recording, else None."""
    if not text or len(text) < 5:
        return None
    for pat in _WITHDRAWAL_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(0)[:120]
    return None
