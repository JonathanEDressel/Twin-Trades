"""Robinhood through the direct, user-present connector (app/direct, app/brokerages/robinhood).

Fractional: buys can be a dollar amount, sells a fraction of a share (Robinhood fills
fractional orders in regular market hours). Off unless ROBINHOOD_DIRECT_ENABLED.
"""
from decimal import Decimal

from app.direct.Adapter import DirectBrokerAdapter
from app.helper.ErrorHandler import BadRequestError


class RobinhoodDirectAdapter(DirectBrokerAdapter):

    SLUG = "robinhood"
    NAME = "Robinhood"
    FLAG = "ROBINHOOD_DIRECT_ENABLED"
    SUPPORTS_FRACTIONAL = True

    def _order_args(self, quantity: Decimal | None, notional: Decimal | None) -> dict:
        if notional is not None:
            return {"notional": str(notional)}
        if quantity is None:
            raise BadRequestError("An order needs shares or a dollar amount")
        return {"units": str(quantity)}
