import enum
from datetime import datetime, timezone
from sqlalchemy import (
    BigInteger, Column, Integer, String, Boolean, DateTime, Enum as SAEnum,
    ForeignKey, Text, Numeric, Index
)
from app.models.Base import Base


class UserRole(str, enum.Enum):
    ultimate_admin = "ultimate_admin"
    admin = "admin"
    user = "user"


class RebalanceConfirmation(str, enum.Enum):
    push = "push"
    email = "email"
    sms = "sms"


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(SAEnum(UserRole), nullable=False, default=UserRole.user)
    display_name = Column(String(100), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    must_change_password = Column(Boolean, nullable=False, default=False)
    # Bumped whenever every existing access token must stop working (password
    # change/reset, logout everywhere, deactivation, role change, admin edits).
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    subscription_exempt = Column(Boolean, nullable=False, default=False)
    rebalance_confirmation = Column(
        SAEnum(RebalanceConfirmation), nullable=False,
        default=RebalanceConfirmation.push
    )
    apns_device_token = Column(String(255), nullable=True)
    phone_number = Column(Text, nullable=True)  # sealed with the user's data key (Crypto.py)
    # Trading safety switches (checked by OrderGateway at the moment of placing).
    # Off by default.
    # On for everyone; only a site admin can turn it off (PATCH /admin/users/{id}).
    live_trading_enabled = Column(Boolean, nullable=False, default=True, server_default="1")
    # The simulated (test) brokerage: hidden and refused unless an admin turns it on for this user.
    sim_trading_enabled = Column(Boolean, nullable=False, default=False, server_default="0")
    # The user's data key, wrapped by the master key named in dek_kek_id.
    dek_wrapped = Column(Text, nullable=True)
    dek_kek_id = Column(String(255), nullable=True)
    # Random 16 bytes (hex) handed to the app stores with each purchase
    # (Google obfuscatedAccountId, Apple appAccountToken as a UUID), so a purchase
    # can be tied to this account. Made on first use; never derived from a secret.
    store_account_token = Column(String(64), nullable=True, unique=True)
    # Authenticator-app 2FA (required for admin roles before any /admin route answers).
    # Secrets are sealed with the user's data key (DataKeyService.TOTP_SECRET); the
    # pending one is the secret being enrolled, not yet confirmed with a code.
    totp_secret_enc = Column(Text, nullable=True)
    totp_pending_enc = Column(Text, nullable=True)
    totp_enabled_at = Column(DateTime(timezone=True), nullable=True)
    # The last 30-second step a code was accepted for: each code works once.
    totp_last_step = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class OtpToken(Base):
    __tablename__ = "otp_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    otp_hash = Column(String(255), nullable=False)
    purpose = Column(String(50), nullable=False)   # "login_2fa" | "password_reset" ("step_up" in old rows)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), unique=True, nullable=False)
    # One family per sign-in session. Rotation keeps the family; presenting a
    # token that was already rotated revokes the whole family (theft signal).
    family_id = Column(String(32), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    # When this session proved a second factor (copied on rotation). Admin routes
    # need it within MFA_SESSION_HOURS (see MfaService).
    mfa_verified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class MfaRecoveryCode(Base):
    """One-time codes that stand in for the authenticator app. 80 random bits each,
    stored as SHA-256 (the code's entropy, not the hash's cost, is what protects it)."""
    __tablename__ = "mfa_recovery_codes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False, unique=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class UsedStepUpToken(Base):
    """Step-up tokens already spent: each one authorizes a single sensitive action."""
    __tablename__ = "used_step_up_tokens"

    jti = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class LoginAudit(Base):
    __tablename__ = "login_audits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(Text, nullable=True)
    success = Column(Boolean, nullable=False)
    # Why a failed attempt failed: unknown_user | bad_password | inactive | locked |
    # bad_totp (a wrong authenticator or recovery code).
    # Attempts refused because the account was already locked don't count
    # towards the lock, so it ends when the window does.
    reason = Column(String(20), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        # The security-alert job counts recent failures per IP.
        Index("ix_login_audits_ip_created", "ip_address", "created_at"),
    )


class OAuthState(Base):
    """Single-use OAuth `state` values, stored hashed and bound to user + brokerage."""
    __tablename__ = "oauth_states"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    brokerage_slug = Column(String(50), nullable=False)
    state_hash = Column(String(64), unique=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
