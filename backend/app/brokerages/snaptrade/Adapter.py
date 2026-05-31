from decimal import Decimal
from app.brokerages.Base import IBrokerageAdapter, BrokerageCreds
from app.brokerages.snaptrade.Client import SnapTradeClient
from app.helper.Security import Security
from app.helper.ErrorHandler import BadRequestError


class SnapTradeAdapter(IBrokerageAdapter):
    """Trade-execution adapter for SnapTrade.

    Connection (registration + hosted portal + account sync) is handled by
    SnapTradeService, not the generic OAuth flow — so the OAuth methods here are
    intentionally unimplemented. This adapter only powers TradeService's
    place_order / get_positions calls.
    """

    SLUG = "snaptrade"
    IS_AVAILABLE = True

    def __init__(self):
        self.client = SnapTradeClient()

    # ── OAuth methods are not used by SnapTrade (uses the portal flow) ────────

    def get_auth_url(self, state: str) -> str:
        raise NotImplementedError("SnapTrade uses the hosted connection portal flow")

    async def exchange_code(self, code: str) -> dict:
        raise NotImplementedError("SnapTrade uses the hosted connection portal flow")

    async def refresh_token(self, refresh_token_enc: str) -> dict:
        raise NotImplementedError("SnapTrade user secrets do not expire")

    async def revoke(self, creds: BrokerageCreds) -> None:
        # SnapTrade brokerage removal requires the brokerage-authorization id,
        # which we do not persist. Local deactivation (BrokerageService.disconnect)
        # is sufficient; this is a no-op, mirroring the other adapters.
        return None

    # ── Trading & data ──────────────────────────────────────────────────────

    def _resolve(self, creds: BrokerageCreds) -> tuple[str, str, str]:
        if not creds.snaptrade_user_id or not creds.snaptrade_user_secret_enc or not creds.account_id:
            raise BadRequestError("SnapTrade account is not fully connected")
        secret = Security.decrypt_brokerage_token(creds.snaptrade_user_secret_enc)
        return creds.snaptrade_user_id, secret, creds.account_id

    async def place_order(
        self,
        creds: BrokerageCreds,
        ticker: str,
        action: str,
        *,
        quantity: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> dict:
        user_id, secret, account_id = self._resolve(creds)
        return await self.client.place_order(
            user_id, secret, account_id, ticker, action,
            notional=notional, units=quantity,
        )

    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        user_id, secret, account_id = self._resolve(creds)
        return await self.client.get_positions(user_id, secret, account_id)

    async def get_quote(self, ticker: str) -> Decimal:
        # Not needed: buys use notional orders and sells derive units from the
        # live position price returned by get_positions.
        raise NotImplementedError("SnapTrade orders are notional/position-derived")
