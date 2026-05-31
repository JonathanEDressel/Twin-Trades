from decimal import Decimal
from app.brokerages.Base import IBrokerageAdapter, BrokerageCreds
from app.brokerages.webull.Client import WebullClient
from app.helper.Security import Security


class WebullAdapter(IBrokerageAdapter):
    SLUG = "webull"
    # Disabled in favour of SnapTrade (Feature #8). Code retained for reference and
    # so existing webull-slug connections remain resolvable by the factory.
    IS_AVAILABLE = False

    def __init__(self):
        self.client = WebullClient()

    def get_auth_url(self, state: str) -> str:
        return self.client.get_auth_url(state)

    async def exchange_code(self, code: str) -> dict:
        return await self.client.exchange_code(code)

    async def refresh_token(self, refresh_token_enc: str) -> dict:
        plaintext = Security.decrypt_brokerage_token(refresh_token_enc)
        return await self.client.refresh_token(plaintext)

    async def revoke(self, creds: BrokerageCreds) -> None:
        if not creds.access_token_enc:
            return
        plaintext = Security.decrypt_brokerage_token(creds.access_token_enc)
        await self.client.revoke_token(plaintext)

    async def place_order(
        self,
        creds: BrokerageCreds,
        ticker: str,
        action: str,
        *,
        quantity: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> dict:
        plaintext = Security.decrypt_brokerage_token(creds.access_token_enc)
        # Webull's Connect API places unit-based orders; derive units from the
        # notional amount when only a dollar figure is supplied.
        qty = quantity
        if qty is None and notional is not None:
            price = await self.get_quote(ticker)
            qty = (notional / price).quantize(Decimal("0.01")) if price else Decimal("0")
        result = await self.client.place_order(plaintext, ticker, action, qty)
        result.setdefault("filled_units", qty)
        return result

    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        plaintext = Security.decrypt_brokerage_token(creds.access_token_enc)
        return await self.client.get_positions(plaintext)

    async def get_quote(self, ticker: str) -> Decimal:
        # TODO: implement real market data call via Webull OpenAPI
        return Decimal("100.00")
