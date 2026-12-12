import asyncio
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, VerificationException

from app.integrations.StorekitClient import get_app_store_client
from app.helper import Plans
from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError
from app.helper.Logger import logger
from app.models.SubscriptionModel import SubscriptionPlan

PRODUCT_PLAN_MAP = {p.product_id: (p.plan, p.price) for p in Plans.PRODUCTS.values()}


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


class RevokedTransactionError(BadRequestError):
    """Apple says the purchase was refunded or revoked."""
    def __init__(self):
        super().__init__("This purchase was refunded or revoked")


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
            raise RevokedTransactionError()
        return _transaction(payload)

    async def verify_notification(self, signed_payload: str) -> dict:
        """Verify an App Store Server Notification V2 (JWS chained to Apple's root, bundle
        ID and environment), then the transaction and renewal info inside it, which Apple
        signs separately. Raises BadRequestError when anything fails to verify."""
        verifier = get_signed_data_verifier()
        try:
            note = await asyncio.to_thread(verifier.verify_and_decode_notification, signed_payload)
            data = note.data
            tx = renewal = None
            if data is not None and data.signedTransactionInfo:
                tx = await asyncio.to_thread(verifier.verify_and_decode_signed_transaction, data.signedTransactionInfo)
            if data is not None and data.signedRenewalInfo:
                renewal = await asyncio.to_thread(verifier.verify_and_decode_renewal_info, data.signedRenewalInfo)
        except VerificationException as exc:
            logger.warning("apple_notification_signature_invalid", status=exc.status.name)
            raise BadRequestError("Notification could not be verified") from exc
        return {
            "uuid": note.notificationUUID,
            "type": note.rawNotificationType,
            "subtype": note.rawSubtype,
            "signed_date": note.signedDate,
            "transaction": _transaction(tx) if tx else None,
            "renewal": _renewal(renewal) if renewal else None,
        }

    async def subscription_status(self, original_transaction_id: str) -> dict | None:
        """Apple's current state of one subscription (used by the nightly sync), verified
        like everything else Apple sends. None when Apple has nothing for it."""
        client = await get_app_store_client()
        try:
            response = await asyncio.to_thread(client.get_all_subscription_statuses, original_transaction_id)
        except Exception as exc:
            raise BadRequestError("Apple could not be reached") from exc
        verifier = get_signed_data_verifier()
        for group in response.data or []:
            for item in group.lastTransactions or []:
                if item.originalTransactionId != original_transaction_id:
                    continue
                try:
                    tx = await asyncio.to_thread(verifier.verify_and_decode_signed_transaction,
                                                 item.signedTransactionInfo)
                    renewal = (await asyncio.to_thread(verifier.verify_and_decode_renewal_info, item.signedRenewalInfo)
                               if item.signedRenewalInfo else None)
                except VerificationException as exc:
                    logger.warning("apple_status_signature_invalid", status=exc.status.name)
                    raise BadRequestError("Apple's answer could not be verified") from exc
                return {"status": item.status.name if item.status else None, "transaction": _transaction(tx),
                        "renewal": _renewal(renewal) if renewal else None}
        return None

    def map_product_to_plan(self, product_id: str | None) -> tuple[SubscriptionPlan, Decimal]:
        if product_id not in PRODUCT_PLAN_MAP:
            raise BadRequestError(f"Unknown product: {product_id}")
        return PRODUCT_PLAN_MAP[product_id]


def _transaction(payload) -> dict:
    return {
        "transactionId": payload.transactionId,
        "originalTransactionId": payload.originalTransactionId,
        "bundleId": payload.bundleId,
        "productId": payload.productId,
        "expiresDate": payload.expiresDate,
        "revocationDate": payload.revocationDate,
        "appAccountToken": payload.appAccountToken,
        # PURCHASED or FAMILY_SHARED (a family member's purchase carries no account token).
        "inAppOwnershipType": getattr(payload, "rawInAppOwnershipType", None),
    }


def _renewal(payload) -> dict:
    return {
        "autoRenewProductId": payload.autoRenewProductId,
        "autoRenewStatus": payload.rawAutoRenewStatus,
        "gracePeriodExpiresDate": payload.gracePeriodExpiresDate,
    }
