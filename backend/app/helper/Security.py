import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt as _bcrypt_lib
import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.helper.Config import settings

BCRYPT_ROUNDS = 12   # legacy hashes only; new ones are Argon2id

# Argon2id with the RFC 9106 "second recommended" profile: 64 MiB, 3 passes, 4 lanes,
# a fresh 16-byte random salt per hash (inside the encoded hash) and a 32-byte tag.
_ARGON2 = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4, hash_len=32, salt_len=16,
                         type=Type.ID)
# A peppered hash is "p1$" + Argon2id(HMAC-SHA256(PASSWORD_PEPPER, password)). The pepper
# lives outside the database, so a stolen copy of the users table can't be guessed at
# offline without it. Losing the pepper means every user resets their password.
_PEPPER_PREFIX = "p1$"
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 30
OAUTH_STATE_EXPIRE_MINUTES = 10

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "twintrades-api"
JWT_AUDIENCE = "twintrades-app"

TOKEN_TYPE_ACCESS = "access"
# Proof of a fresh authenticator code for one sensitive admin action
# (header X-Step-Up-Token). Bound to the user, session and token_version; single use.
TOKEN_TYPE_STEP_UP = "step_up"
STEP_UP_EXPIRE_MINUTES = 5
SCOPE_CHANGE_PASSWORD_ONLY = "change_password_only"

_dummy_hash: str | None = None


class Security:

    # ── Passwords ────────────────────────────────────────────────────────────

    @staticmethod
    def _pepper() -> bytes | None:
        pepper = settings.PASSWORD_PEPPER
        return pepper.encode() if pepper else None

    @staticmethod
    def _prehash(plaintext: str, pepper: bytes) -> str:
        # HMAC first: keyed, and a fixed 64-character input whatever the password's length.
        return hmac.new(pepper, plaintext.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def hash_password(plaintext: str) -> str:
        pepper = Security._pepper()
        if pepper:
            return _PEPPER_PREFIX + _ARGON2.hash(Security._prehash(plaintext, pepper))
        return _ARGON2.hash(plaintext)

    @staticmethod
    def verify_password(plaintext: str, hashed: str) -> bool:
        """Checks Argon2id (peppered or not) and legacy bcrypt hashes, in constant time."""
        if not hashed:
            return False
        try:
            if hashed.startswith(_PEPPER_PREFIX):
                pepper = Security._pepper()
                if not pepper:
                    return False   # the pepper is missing: nobody can sign in until it's back
                return _ARGON2.verify(hashed[len(_PEPPER_PREFIX):], Security._prehash(plaintext, pepper))
            if hashed.startswith("$argon2"):
                return _ARGON2.verify(hashed, plaintext)
            if hashed.startswith("$2"):
                return _bcrypt_lib.checkpw(plaintext.encode(), hashed.encode())
        except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
            return False
        return False

    @staticmethod
    def password_needs_rehash(hashed: str) -> bool:
        """True for bcrypt, older Argon2 settings, or a pepper that has been added since.
        Call after a successful check and store a fresh hash_password()."""
        pepper = Security._pepper()
        if hashed.startswith(_PEPPER_PREFIX):
            return not pepper or _ARGON2.check_needs_rehash(hashed[len(_PEPPER_PREFIX):])
        if hashed.startswith("$argon2"):
            return bool(pepper) or _ARGON2.check_needs_rehash(hashed)
        return True

    @staticmethod
    def burn_password_check(plaintext: str) -> None:
        """Spend the same time as a real check, for logins to unknown accounts.

        Without this, a login for an email that doesn't exist returns faster than
        one for an email that does, which tells an attacker which accounts exist.
        """
        global _dummy_hash
        if _dummy_hash is None:
            _dummy_hash = Security.hash_password(secrets.token_urlsafe(16))
        Security.verify_password(plaintext, _dummy_hash)

    # ── JWTs ─────────────────────────────────────────────────────────────────

    @staticmethod
    def sign_jwt(claims: dict, token_type: str, expires_in: timedelta) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            **claims,
            "typ": token_type,
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
            "iat": now,
            "exp": now + expires_in,
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(payload, settings.JWT_SECRET, algorithm=JWT_ALGORITHM)

    @staticmethod
    def verify_jwt(token: str, token_type: str) -> dict:
        """Decode and fully validate a token of the given type, or raise 401."""
        from app.helper.ErrorHandler import UnauthorizedError
        try:
            claims = jwt.decode(
                token,
                settings.JWT_SECRET,
                algorithms=[JWT_ALGORITHM],
                audience=JWT_AUDIENCE,
                issuer=JWT_ISSUER,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "jti", "typ"]},
            )
        except jwt.PyJWTError:
            raise UnauthorizedError("Invalid or expired token")
        if claims.get("typ") != token_type:
            raise UnauthorizedError("Invalid or expired token")
        return claims

    @staticmethod
    def create_access_token(user, session_id: str) -> str:
        """Access token for one sign-in session (refresh-token family).

        `ver` must match users.token_version and `sid` must name a live session,
        so tokens die immediately on logout, password change or deactivation.
        """
        claims = {
            "sub": str(user.id),
            "role": user.role.value,
            "ver": user.token_version or 0,
            "sid": session_id,
        }
        if user.must_change_password:
            claims["scope"] = SCOPE_CHANGE_PASSWORD_ONLY
        return Security.sign_jwt(claims, TOKEN_TYPE_ACCESS, timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))

    @staticmethod
    def create_step_up_token(user, session_id: str) -> str:
        claims = {"sub": str(user.id), "ver": user.token_version or 0, "sid": session_id}
        return Security.sign_jwt(claims, TOKEN_TYPE_STEP_UP, timedelta(minutes=STEP_UP_EXPIRE_MINUTES))

    # ── Opaque tokens (refresh tokens, OAuth state) ──────────────────────────

    @staticmethod
    def new_opaque_token() -> str:
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_refresh_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode()).hexdigest()

    @staticmethod
    def hash_opaque_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode()).hexdigest()

    @staticmethod
    def constant_time_equals(a: str, b: str) -> bool:
        return hmac.compare_digest(a.encode(), b.encode())

    # ── OTP ──────────────────────────────────────────────────────────────────

    @staticmethod
    def generate_otp() -> str:
        return str(secrets.randbelow(1_000_000)).zfill(6)

    @staticmethod
    def hash_otp(otp: str) -> str:
        # Same salted, slow hash as passwords: a 6-digit code has little entropy, so the
        # 5-attempt limit and 10-minute life are what protect it; the hash keeps a copy
        # of the table from simply listing live codes.
        return Security.hash_password(otp)

    @staticmethod
    def verify_otp(otp: str, hashed: str) -> bool:
        return Security.verify_password(otp, hashed)

    # Stored secrets are encrypted with per-user data keys: see
    # app/helper/Crypto.py and app/services/DataKeyService.py.

    # ── Account numbers ──────────────────────────────────────────────────────

    @staticmethod
    def mask_email(value: str | None) -> str | None:
        """For lists: "jane.doe@example.com" -> "j***@e***.com". The full address is
        shown only on a single account's detail view."""
        if not value or "@" not in value:
            return None if not value else "***"
        local, _, domain = value.rpartition("@")
        name, dot, tld = domain.rpartition(".")
        masked_domain = f"{(name or tld)[:1]}***" + (f".{tld}" if dot else "")
        return f"{local[:1]}***@{masked_domain}"

    @staticmethod
    def mask_account_number(value: str | None) -> str | None:
        """Keep only the last 4 characters; the full number is never stored."""
        if not value:
            return None
        cleaned = "".join(ch for ch in str(value) if ch.isalnum())
        if not cleaned:
            return None
        return "••••" + cleaned[-4:]
