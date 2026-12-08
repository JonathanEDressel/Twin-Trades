from decimal import Decimal
from app.brokerages.Base import IBrokerageAdapter, BrokerageCreds
from app.brokerages.snaptrade.Client import SnapTradeClient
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

    async def refresh_token(self, token: str) -> dict:
        raise NotImplementedError("SnapTrade user secrets do not expire")

    async def revoke(self, creds: BrokerageCreds) -> None:
        # SnapTrade brokerage removal requires the brokerage-authorization id,
        # which we do not persist. Local deactivation (BrokerageService.disconnect)
        # is sufficient; this is a no-op, mirroring the other adapters.
        return None

    # ── Trading & data ──────────────────────────────────────────────────────

    def _resolve(self, creds: BrokerageCreds) -> tuple[str, str, str]:
        if not creds.snaptrade_user_id or not creds.snaptrade_user_secret or not creds.account_id:
            raise BadRequestError("SnapTrade account is not fully connected")
        return creds.snaptrade_user_id, creds.snaptrade_user_secret, creds.account_id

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
        raise NotImplementedError("SnapTrade quotes need an account: use get_quotes")

    async def get_quotes(self, creds: BrokerageCreds, tickers: list[str]) -> dict[str, Decimal]:
        user_id, secret, account_id = self._resolve(creds)
        return await self.client.get_quotes(user_id, secret, account_id, tickers)

    async def get_buying_power(self, creds: BrokerageCreds) -> Decimal | None:
        user_id, secret, account_id = self._resolve(creds)
        return await self.client.get_balance(user_id, secret, account_id)

    async def get_order(self, creds: BrokerageCreds, broker_order_id: str) -> dict | None:
        user_id, secret, account_id = self._resolve(creds)
        return await self.client.get_order(user_id, secret, account_id, broker_order_id)

    async def remove_authorization(self, creds: BrokerageCreds, authorization_id: str) -> None:
        if not creds.snaptrade_user_id or not creds.snaptrade_user_secret:
            return
        await self.client.remove_account(creds.snaptrade_user_id, creds.snaptrade_user_secret, authorization_id)
