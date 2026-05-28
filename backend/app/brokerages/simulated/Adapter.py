import uuid
from decimal import Decimal
from app.brokerages.Base import IBrokerageAdapter


class SimulatedAdapter(IBrokerageAdapter):
    """
    Fake brokerage adapter for admin-level end-to-end testing.

    Simulates the full OAuth + trading flow without real credentials.
    Shown only to admin and ultimate_admin users (IS_ADMIN_ONLY = True).

    OAuth flow: get_auth_url() returns a twintrades:// deep link directly.
    The frontend detects this URL scheme and calls handleOAuthCallback in-app
    without opening a browser, so no server roundtrip or network access is
    required.

    Trading: place_order() returns an instant "filled" response at a fixed
    price of $100 per share. get_positions() always returns an empty list
    (the simulated adapter does not track state between calls).
    """
    """

    SLUG = "simulated"
    IS_AVAILABLE = True
    IS_ADMIN_ONLY = True

    _FAKE_ACCESS = "sim_access_token"
    _FAKE_REFRESH = "sim_refresh_token"

    def get_auth_url(self, state: str) -> str:
        """Return a deep link directly - no browser or server roundtrip required."""
        return f"twintrades://oauth/callback?code=sim_auto&state={state}&slug=simulated"

    async def exchange_code(self, code: str) -> dict:
        return {
            "access_token":  self._FAKE_ACCESS,
            "refresh_token": self._FAKE_REFRESH,
            "expires_in":    86400,
            "account_id":    "sim_account_001",
        }

    async def refresh_token(self, refresh_token_enc: str) -> dict:
        return {
            "access_token":  self._FAKE_ACCESS,
            "refresh_token": self._FAKE_REFRESH,
            "expires_in":    86400,
        }

    async def revoke_token(self, access_token_enc: str) -> None:
        pass

    async def get_quote(self, ticker: str) -> Decimal:
        return Decimal("100.00")

    async def place_order(
        self, access_token_enc: str, ticker: str, action: str, quantity: Decimal
    ) -> dict:
        return {
            "broker_order_id": f"sim_{uuid.uuid4().hex[:8]}",
            "status":          "filled",
            "filled_price":    Decimal("100.00"),
        }

    async def get_positions(self, access_token_enc: str) -> list[dict]:
        return []
