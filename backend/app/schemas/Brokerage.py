from pydantic import BaseModel, Field, field_validator
from datetime import datetime


class BrokerageConnectionResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    brokerage_slug: str
    account_id: str | None
    brokerage_name: str | None = None
    nickname: str | None = None          # the user's own name for the account
    account_name: str | None = None
    account_number_masked: str | None = None
    can_trade: bool | None = None       # False = read-only; null = not known
    is_active: bool
    token_expires_at: datetime | None
    created_at: datetime


class NicknamePayload(BaseModel):
    """Rename an account in the app. Empty or null clears it (the broker's name shows again)."""
    model_config = {"extra": "forbid"}

    nickname: str | None = Field(default=None, max_length=40)

    @field_validator("nickname")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = " ".join(v.split())          # trim and collapse whitespace (also drops tabs/newlines)
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in v):
            raise ValueError("Use letters, numbers and punctuation only")
        return v or None


class OAuthInitiateResponse(BaseModel):
    auth_url: str
    state: str


class OAuthCallbackPayload(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=1, max_length=256)
    brokerage_slug: str = Field(min_length=1, max_length=32)


class OAuthInitiatePayload(BaseModel):
    brokerage_slug: str


class DirectConsentResponse(BaseModel):
    broker: str
    version: str
    text: str
    enabled: bool


class DirectLinkPayload(BaseModel):
    model_config = {"extra": "forbid"}

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)
    # The authenticator app's secret (base32), so later approvals need no code.
    totp_secret: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z2-7 =]+$")
    # Or a one-time code for this sign-in only.
    code: str | None = Field(default=None, pattern=r"^[0-9]{6,8}$")
    # Robinhood: the sealed step state a 409 DIRECT_CODE_REQUIRED / DIRECT_APPROVAL_REQUIRED
    # returned, sent back with the code (or after approving in the Robinhood app).
    pending: str | None = Field(default=None, max_length=4000, pattern=r"^v1:[A-Za-z0-9+/=_-]+$")
    consent: bool
    consent_version: str = Field(max_length=30)
