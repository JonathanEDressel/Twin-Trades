from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class BrokerageCreds:
    """Resolved credentials a brokerage adapter needs to act on an account.

    Built by the service layer from a BrokerageConnection plus its owning user
    (see app/brokerages/Credentials.py). OAuth brokerages (e.g. Webull) use
    ``access_token_enc``; SnapTrade uses the per-user secret + account id.
    """

    access_token_enc: str | None = None          # OAuth brokerages
    account_id: str | None = None                # brokerage account identifier
    snaptrade_user_id: str | None = None         # SnapTrade
    snaptrade_user_secret_enc: str | None = None  # SnapTrade (encrypted)


class IBrokerageAdapter(ABC):
    """Abstract base class that every brokerage integration must implement."""

    SLUG: str            # e.g. "snaptrade"
    IS_AVAILABLE: bool   # False for stubs / disabled adapters
    IS_ADMIN_ONLY: bool = False  # True hides the adapter from non-admin users

    # ── OAuth connection flow (used by OAuth brokerages; SnapTrade uses its own
    #    hosted portal flow via SnapTradeService and leaves these unimplemented) ──

    @abstractmethod
    def get_auth_url(self, state: str) -> str:
        """Return the OAuth authorization URL to redirect the user to."""
        ...

    @abstractmethod
    async def exchange_code(self, code: str) -> dict:
        """Exchange an authorization code for access + refresh tokens.

        Returns a dict with keys: access_token, refresh_token, expires_in, account_id.
        """
        ...

    @abstractmethod
    async def refresh_token(self, refresh_token_enc: str) -> dict:
        """Use the encrypted refresh token to obtain a new access token.

        Decrypts the token internally and returns the same dict shape as exchange_code.
        """
        ...

    @abstractmethod
    async def revoke(self, creds: BrokerageCreds) -> None:
        """Revoke access at the brokerage. May be a no-op for some brokers."""
        ...

    # ── Trading & data ──────────────────────────────────────────────────────

    @abstractmethod
    async def place_order(
        self,
        creds: BrokerageCreds,
        ticker: str,
        action: str,
        *,
        quantity: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> dict:
        """Submit a market order.

        Provide exactly one of ``quantity`` (share units, used for sells) or
        ``notional`` (dollar amount, used for fractional buys).

        Returns a dict with keys: broker_order_id, status, filled_price
        (Decimal | None), filled_units (Decimal | None). Money is always Decimal.
        """
        ...

    @abstractmethod
    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        """Return current account positions.

        Each item: {"ticker": str, "quantity": Decimal, "market_value": Decimal,
        "price": Decimal | None}.
        """
        ...

    @abstractmethod
    async def get_quote(self, ticker: str) -> Decimal:
        """Return the current market price for a ticker as a Decimal."""
        ...
