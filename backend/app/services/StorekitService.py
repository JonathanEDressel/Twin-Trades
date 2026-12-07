import asyncio
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, VerificationException

from app.integrations.StorekitClient import get_app_store_client
from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError
from app.helper.Logger import logger
from app.models.SubscriptionModel import SubscriptionPlan

PRODUCT_PLAN_MAP = {
    "com.twintrades.app.monthly": (SubscriptionPlan.monthly, Decimal("15.00")),
    "com.twintrades.app.annual": (SubscriptionPlan.annual, Decimal("150.00")),
    "com.twintrades.app.lifetime": (SubscriptionPlan.lifetime, Decimal("450.00")),
}


def _environment() -> Environment:
    return Environment.PRODUCTION if settings.ENV == "production" else Environment.SANDBOX


@lru_cache(maxsize=1)
def _root_certificates() -> tuple[bytes, ...]:
    folder = Path(settings.APPLE_ROOT_CERTS_DIR)
    certs = tuple(p.read_bytes() for p in sorted(folder.glob("*.cer"))) if folder.is_dir() else ()
    return certs


def get_signed_data_verifier() -> SignedDataVerifier:
    """Verifier for Apple-signed data (transactions and server notifications).

    Fails closed: with no Apple root certificates configured, nothing verifies.
    """
    certs = _root_certificates()
    if not certs:
        logger.error("apple_root_certs_missing", directory=settings.APPLE_ROOT_CERTS_DIR)
        raise BadRequestError("Purchase verification is not available right now")
    return SignedDataVerifier(
        root_certificates=list(certs),
        enable_online_checks=True,
        environment=_environment(),
        bundle_id=settings.APPLE_BUNDLE_ID,
        app_apple_id=int(settings.APPLE_APP_APPLE_ID) if settings.APPLE_APP_APPLE_ID else None,
    )


class StorekitService:

    async def verify_transaction(self, transaction_id: str) -> dict:
        """Fetch the transaction from the App Store Server API and verify Apple's
        signature on it (certificate chain to Apple's root, bundle ID and
        environment). Only then are its claims (productId etc.) trusted.
        """
        client = await get_app_store_client()
        try:
            response = await asyncio.to_thread(client.get_transaction_info, transaction_id)
        except Exception as exc:
            raise BadRequestError("Apple could not verify the transaction") from exc

        verifier = get_signed_data_verifier()
        try:
            payload = await asyncio.to_thread(
                verifier.verify_and_decode_signed_transaction, response.signedTransactionInfo
            )
        except VerificationException as exc:
            logger.warning("apple_transaction_signature_invalid", status=exc.status.name)
            raise BadRequestError("Apple could not verify the transaction") from exc

        if payload.transactionId != transaction_id:
            raise BadRequestError("Apple returned a different transaction")
        if payload.revocationDate is not None:
            raise BadRequestError("This purchase was refunded or revoked")
        return {
            "transactionId": payload.transactionId,
            "originalTransactionId": payload.originalTransactionId,
            "bundleId": payload.bundleId,
            "productId": payload.productId,
            "expiresDate": payload.expiresDate,
            "appAccountToken": payload.appAccountToken,
        }

    def map_product_to_plan(self, product_id: str | None) -> tuple[SubscriptionPlan, Decimal]:
        if product_id not in PRODUCT_PLAN_MAP:
            raise BadRequestError(f"Unknown product: {product_id}")
        return PRODUCT_PLAN_MAP[product_id]
