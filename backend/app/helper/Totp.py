"""Authenticator-app codes (RFC 6238 TOTP: SHA-1, 6 digits, 30-second steps) and
one-time recovery codes.

Only MfaService should call these. Secrets are never logged and never stored in
the clear (they are sealed with the user's data key).
"""
import base64
import hashlib
import hmac
import re
import secrets
import time

import pyotp

ISSUER = "Twin Trades"
STEP_SECONDS = 30
# Accept the previous and next step too, for phones whose clock is slightly off.
DRIFT_STEPS = 1
RECOVERY_CODE_BYTES = 10           # 80 random bits each

_CODE = re.compile(r"\d{6}")


def new_secret() -> str:
    """160 random bits, base32 (what authenticator apps expect)."""
    return pyotp.random_base32(32)


def provisioning_uri(secret: str, account_name: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=ISSUER)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step `code` is valid for (within the drift window), or None.

    The caller must also check the step is newer than the last one accepted, so a
    code can't be used twice.
    """
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        return None
    totp = pyotp.TOTP(secret)
    step = current_step(now)
    match = None
    for candidate in range(step - DRIFT_STEPS, step + DRIFT_STEPS + 1):
        # Check every candidate (no early exit) and compare in constant time.
        if hmac.compare_digest(totp.generate_otp(candidate), code):
            match = candidate
    return match


def code_for(secret: str, now: float | None = None) -> str:
    """The current code (tests and the reset script's self-check only)."""
    return pyotp.TOTP(secret).generate_otp(current_step(now))


def new_recovery_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(RECOVERY_CODE_BYTES)).decode()   # 16 characters
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def normalize_recovery_code(value: str) -> str:
    return re.sub(r"[^A-Z2-7]", "", (value or "").upper())


def hash_recovery_code(value: str) -> str:
    return hashlib.sha256(normalize_recovery_code(value).encode()).hexdigest()
