import base64
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt as _bcrypt_lib
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.helper.Config import settings

BCRYPT_ROUNDS = 12
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 30
STEP_UP_EXPIRE_MINUTES = 5
OAUTH_STATE_EXPIRE_MINUTES = 10

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "twintrades-api"
JWT_AUDIENCE = "twintrades-app"

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_STEP_UP = "step_up"
SCOPE_CHANGE_PASSWORD_ONLY = "change_password_only"

_dummy_hash: str | None = None


class Security:

    # ── Passwords ────────────────────────────────────────────────────────────

    @staticmethod
    def hash_password(plaintext: str) -> str:
        return _bcrypt_lib.hashpw(plaintext.encode(), _bcrypt_lib.gensalt(rounds=BCRYPT_ROUNDS)).decode()

    @staticmethod
    def verify_password(plaintext: str, hashed: str) -> bool:
        try:
            return _bcrypt_lib.checkpw(plaintext.encode(), hashed.encode())
        except ValueError:
            return False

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
        return _bcrypt_lib.hashpw(otp.encode(), _bcrypt_lib.gensalt(rounds=BCRYPT_ROUNDS)).decode()

    @staticmethod
    def verify_otp(otp: str, hashed: str) -> bool:
        try:
            return _bcrypt_lib.checkpw(otp.encode(), hashed.encode())
        except Exception:
            return False

    # ── Brokerage token encryption (replaced by envelope encryption in 1.3) ─

    @staticmethod
    def encrypt_brokerage_token(plaintext: str) -> str:
        key = bytes.fromhex(settings.BROKERAGE_ENCRYPTION_KEY)
        nonce = os.urandom(12)
        aesgcm = AESGCM(key)
        ct = aesgcm.encrypt(nonce, plaintext.encode(), None)
        return base64.b64encode(nonce + ct).decode()

    @staticmethod
    def decrypt_brokerage_token(ciphertext: str) -> str:
        key = bytes.fromhex(settings.BROKERAGE_ENCRYPTION_KEY)
        data = base64.b64decode(ciphertext)
        nonce, ct = data[:12], data[12:]
        aesgcm = AESGCM(key)
        return aesgcm.decrypt(nonce, ct, None).decode()
