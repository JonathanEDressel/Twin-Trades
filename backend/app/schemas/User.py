from pydantic import BaseModel, ConfigDict, EmailStr, Field
from datetime import datetime
from app.models.UserModel import UserRole, RebalanceConfirmation
from app.schemas.Auth import StrongPassword


class UserResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    email: str
    username: str
    display_name: str | None
    avatar_url: str | None
    role: UserRole
    rebalance_confirmation: RebalanceConfirmation
    is_active: bool
    subscription_exempt: bool
    sim_trading_enabled: bool = False
    live_trading_enabled: bool = True
    created_at: datetime


class UserUpdatePayload(BaseModel):
    # Feeds a setattr loop: anything but these fields (role, flags...) is refused.
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=100)
    avatar_url: str | None = Field(default=None, max_length=500, pattern=r"^https://\S+$")
    rebalance_confirmation: RebalanceConfirmation | None = None
    phone_number: str | None = Field(default=None, pattern=r"^\+[1-9]\d{6,14}$")  # E.164
    apns_device_token: str | None = Field(default=None, max_length=255, pattern=r"^[A-Za-z0-9_\-\[\]:.]+$")


class DeleteAccountPayload(BaseModel):
    """Closing an account needs the current password: a stolen access token alone can't."""
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)


class AdminUserUpdatePayload(BaseModel):
    # Unknown fields are refused, so a typo or a crafted body can't reach the model.
    model_config = ConfigDict(extra="forbid")

    role: UserRole | None = None
    is_active: bool | None = None
    subscription_exempt: bool | None = None
    sim_trading_enabled: bool | None = None
    live_trading_enabled: bool | None = None      # site admins only
    username: str | None = Field(default=None, min_length=3, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    email: EmailStr | None = None
    display_name: str | None = Field(default=None, max_length=100)
    password: StrongPassword | None = None
    # Site admins only: remove the account's authenticator app and recovery codes
    # (it must set 2FA up again before using admin tools). Ends its sessions.
    reset_mfa: bool | None = None


class AdminUserResponse(BaseModel):
    """A row in the admin user list. The email is masked here (j***@e***.com); the
    full address and phone are only in AdminUserDetailResponse."""
    id: int
    email: str
    username: str
    display_name: str | None
    avatar_url: str | None
    role: UserRole
    is_active: bool
    subscription_exempt: bool
    sim_trading_enabled: bool
    live_trading_enabled: bool = True
    mfa_enabled: bool = False
    created_at: datetime
    deleted_at: datetime | None = None
    subscription_status: str | None
    subscription_plan: str | None
    subscription_store: str | None = None      # apple | google (null: none or exempt)
    portfolio_count: int
    invested_amount: str


class AdminFollowedPortfolio(BaseModel):
    portfolio_id: int
    name: str
    copies: int                    # open copies (one per brokerage account)
    joined_at: datetime


class AdminUserDetailResponse(AdminUserResponse):
    """One account, for its detail page: full email and phone."""
    phone_number: str | None = None
    must_change_password: bool = False
    portfolios: list[AdminFollowedPortfolio] = []


class PaginatedUsersResponse(BaseModel):
    users: list[AdminUserResponse]
    total: int
    page: int
    page_size: int
