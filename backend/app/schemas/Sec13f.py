from pydantic import BaseModel, ConfigDict, Field


class Sec13fStatusResponse(BaseModel):
    fetch_enabled: bool
    configured: bool          # SEC_USER_AGENT is set
    figi_key: bool
    last_fetch_at: str | None
    last_error: str | None
    tracked: int


class FundPreset(BaseModel):
    cik: int
    label: str


class CreateFundTrackerPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cik: int = Field(ge=1, le=9_999_999_999)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    max_positions: int | None = Field(default=None, ge=5, le=40)


class CreateFundTrackerResponse(BaseModel):
    portfolio_id: int
    message: str
