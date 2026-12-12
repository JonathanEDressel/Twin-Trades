import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, model_validator

MAX_PASSWORD_LENGTH = 128  # bcrypt only reads 72 bytes; cap input so hashing cost is bounded


def validate_password_strength(v: str) -> str:
    """The one password policy, used everywhere a password is set."""
    if len(v) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(v) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters")
    if len(v.encode()) > 72:
        raise ValueError("Password is too long")
    if not re.search(r"[A-Z]", v):
        raise ValueError("Password must contain an uppercase letter")
    if not re.search(r"[a-z]", v):
        raise ValueError("Password must contain a lowercase letter")
    if not re.search(r"\d", v):
        raise ValueError("Password must contain a digit")
    if not re.search(r"[!@#$%^&*]", v):
        raise ValueError("Password must contain a special character (!@#$%^&*)")
    return v


StrongPassword = Annotated[str, AfterValidator(validate_password_strength)]


class LoginPayload(BaseModel):
    email: EmailStr
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class RegisterPayload(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    password: StrongPassword
    display_name: str | None = Field(default=None, max_length=100)


OtpPurpose = Literal["login_2fa"]


class OtpPayload(BaseModel):
    otp: str = Field(pattern=r"^\d{6}$")
    purpose: OtpPurpose


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    new_password: StrongPassword


class ForgotPasswordPayload(BaseModel):
    email: EmailStr


class RequestOtpPayload(BaseModel):
    purpose: OtpPurpose


class ResetPasswordPayload(BaseModel):
    email: EmailStr
    token: str = Field(pattern=r"^\d{6}$")
    new_password: StrongPassword


class RefreshPayload(BaseModel):
    refresh_token: str = Field(max_length=200)


class LogoutPayload(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


# ── Two-factor (authenticator app) ───────────────────────────────────────────

TotpCode = Annotated[str, Field(pattern=r"^\d{6}$")]


class MfaStatusResponse(BaseModel):
    required: bool                 # this account's role needs 2FA for admin tools
    enrolled: bool                 # an authenticator app is set up
    verified: bool                 # this session proved it (within the MFA lifetime)
    recovery_codes_left: int


class MfaSetupResponse(BaseModel):
    """Shown once, to the account itself, while setting up. Never part of any admin view."""
    secret: str
    otpauth_uri: str


class MfaCodePayload(BaseModel):
    code: TotpCode


class MfaVerifyPayload(BaseModel):
    code: TotpCode | None = None
    recovery_code: str | None = Field(default=None, min_length=16, max_length=32,
                                      pattern=r"^[A-Za-z2-7 -]+$")

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError("Send either code or recovery_code")
        return self


class StepUpResponse(BaseModel):
    step_up_token: str
    expires_in: int                # seconds


class MfaConfirmResponse(TokenResponse):
    recovery_codes: list[str]
