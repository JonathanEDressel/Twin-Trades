from decimal import Decimal
from app.brokerages.Base import IBrokerageAdapter, BrokerageCreds


class AlpacaAdapter(IBrokerageAdapter):
    SLUG = "alpaca"
    IS_AVAILABLE = False

    def get_auth_url(self, state: str) -> str:
        raise NotImplementedError("Alpaca integration coming soon")

    async def exchange_code(self, code: str) -> dict:
        raise NotImplementedError("Alpaca integration coming soon")

    async def refresh_token(self, refresh_token_enc: str) -> dict:
        raise NotImplementedError("Alpaca integration coming soon")

    async def revoke(self, creds: BrokerageCreds) -> None:
        raise NotImplementedError("Alpaca integration coming soon")

    async def place_order(
        self,
        creds: BrokerageCreds,
        ticker: str,
        action: str,
        *,
        quantity: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> dict:
        raise NotImplementedError("Alpaca integration coming soon")

    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        raise NotImplementedError("Alpaca integration coming soon")

    async def get_quote(self, ticker: str) -> Decimal:
        raise NotImplementedError("Alpaca integration coming soon")
