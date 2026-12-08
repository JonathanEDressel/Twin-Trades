from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class BrokerageCreds:
    """Resolved credentials a brokerage adapter needs to act on an account.

    Built by the service layer from a BrokerageConnection plus its owning user
    (see app/brokerages/Credentials.py), which decrypts the secrets with the
    user's data key. OAuth brokerages (e.g. Webull) use ``access_token``;
    SnapTrade uses the per-user secret + account id.

    The secrets are plaintext: keep an instance only for the call that needs
    it. They are left out of repr() so they never reach a log line.
    """

    access_token: str | None = field(default=None, repr=False)            # OAuth brokerages
    account_id: str | None = None                                         # brokerage account identifier
    snaptrade_user_id: str | None = None                                  # SnapTrade
    snaptrade_user_secret: str | None = field(default=None, repr=False)   # SnapTrade
    # Direct connectors: the signed-in session for this batch (app/direct). Only
    # exists while the user is confirming; None otherwise.
    direct: object | None = field(default=None, repr=False)


class IBrokerageAdapter(ABC):
    """Abstract base class that every brokerage integration must implement."""

    SLUG: str            # e.g. "snaptrade"
    IS_AVAILABLE: bool   # False for stubs / disabled adapters
    IS_ADMIN_ONLY: bool = False  # True hides the adapter from non-admin users
    # True for connectors that can only act while the user is present with their
    # phone's device key (no stored session). Holdings and cash are checked at
    # placement, not at preview.
    USER_PRESENT: bool = False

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
    async def refresh_token(self, token: str) -> dict:
        """Use a (decrypted) refresh token to obtain a new access token.

        Returns the same dict shape as exchange_code.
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

    # ── Optional capabilities (safe defaults) ───────────────────────────────

    # True when the broker takes dollar-amount (notional) buys and fractional sells.
    SUPPORTS_FRACTIONAL: bool = True
    # True when orders reach a real brokerage (the user's live_trading switch applies).
    IS_LIVE: bool = True

    async def get_quotes(self, creds: BrokerageCreds, tickers: list[str]) -> dict[str, Decimal]:
        """Current prices for several tickers. Missing tickers are left out."""
        out: dict[str, Decimal] = {}
        for ticker in tickers:
            try:
                price = await self.get_quote(ticker)
            except NotImplementedError:
                return out
            if price and price > 0:
                out[ticker] = price
        return out

    async def get_buying_power(self, creds: BrokerageCreds) -> Decimal | None:
        """Cash available to buy with, or None if the broker can't say."""
        return None

    async def get_order(self, creds: BrokerageCreds, broker_order_id: str) -> dict | None:
        """{status, filled_units, filled_price} for a placed order, or None if unknown."""
        return None
