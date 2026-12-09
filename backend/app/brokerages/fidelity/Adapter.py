"""Fidelity through the direct, user-present connector (app/direct, app/brokerages/fidelity).

Whole shares only through Fidelity's equity API. Off unless FIDELITY_DIRECT_ENABLED.
"""
from decimal import Decimal

from app.direct.Adapter import DirectBrokerAdapter
from app.helper.ErrorHandler import BadRequestError


class FidelityDirectAdapter(DirectBrokerAdapter):

    SLUG = "fidelity"
    NAME = "Fidelity"
    FLAG = "FIDELITY_DIRECT_ENABLED"
    SUPPORTS_FRACTIONAL = False      # whole shares through this API

    def _order_args(self, quantity: Decimal | None, notional: Decimal | None) -> dict:
        if notional is not None or quantity is None:
            raise BadRequestError("Fidelity orders are whole shares")
        return {"units": str(quantity)}
