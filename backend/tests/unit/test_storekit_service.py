import pytest
from decimal import Decimal
from unittest.mock import AsyncMock, patch, MagicMock

from app.services.StorekitService import StorekitService
from app.models.SubscriptionModel import SubscriptionPlan
from app.helper.ErrorHandler import BadRequestError


class TestMapProductToPlan:
    def test_monthly(self):
        plan, amount = StorekitService().map_product_to_plan("com.twintrades.app.monthly")
        assert plan == SubscriptionPlan.monthly
        assert amount == Decimal("15.00")

    def test_annual(self):
        plan, amount = StorekitService().map_product_to_plan("com.twintrades.app.annual")
        assert plan == SubscriptionPlan.annual
        assert amount == Decimal("150.00")

    def test_lifetime(self):
        plan, amount = StorekitService().map_product_to_plan("com.twintrades.app.lifetime")
        assert plan == SubscriptionPlan.lifetime
        assert amount == Decimal("450.00")

    def test_unknown_raises(self):
        with pytest.raises(BadRequestError) as exc:
            StorekitService().map_product_to_plan("com.other.app.pro")
        assert "Unknown product" in exc.value.message


class TestVerifyTransaction:
    @staticmethod
    def _payload(**overrides):
        from types import SimpleNamespace
        fields = dict(
            transactionId="txn_1",
            originalTransactionId="orig_1",
            bundleId="com.twintrades.app",
            productId="com.twintrades.app.monthly",
            expiresDate=1900000000000,
            appAccountToken=None,
            revocationDate=None,
        )
        fields.update(overrides)
        return SimpleNamespace(**fields)

    def _patches(self, payload=None, verify_error=None):
        mock_response = MagicMock(signedTransactionInfo="a.b.c")
        mock_client = MagicMock(get_transaction_info=MagicMock(return_value=mock_response))
        verifier = MagicMock()
        if verify_error is not None:
            verifier.verify_and_decode_signed_transaction.side_effect = verify_error
        else:
            verifier.verify_and_decode_signed_transaction.return_value = payload
        return (
            patch("app.services.StorekitService.get_app_store_client", new_callable=AsyncMock, return_value=mock_client),
            patch("app.services.StorekitService.get_signed_data_verifier", return_value=verifier),
        )

    async def test_returns_verified_claims(self):
        p1, p2 = self._patches(self._payload())
        with p1, p2:
            result = await StorekitService().verify_transaction("txn_1")
        assert result["bundleId"] == "com.twintrades.app"
        assert result["productId"] == "com.twintrades.app.monthly"

    async def test_bad_signature_rejected(self):
        from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus
        p1, p2 = self._patches(verify_error=VerificationException(VerificationStatus.VERIFICATION_FAILURE))
        with p1, p2, pytest.raises(BadRequestError):
            await StorekitService().verify_transaction("txn_1")

    async def test_other_transaction_rejected(self):
        p1, p2 = self._patches(self._payload(transactionId="someone_elses"))
        with p1, p2, pytest.raises(BadRequestError):
            await StorekitService().verify_transaction("txn_1")

    async def test_revoked_rejected(self):
        p1, p2 = self._patches(self._payload(revocationDate=1700000000000))
        with p1, p2, pytest.raises(BadRequestError):
            await StorekitService().verify_transaction("txn_1")

    async def test_fails_closed_without_root_certs(self, monkeypatch, tmp_path):
        from app.helper.Config import settings
        from app.services import StorekitService as module
        monkeypatch.setattr(settings, "APPLE_ROOT_CERTS_DIR", str(tmp_path))
        module._root_certificates.cache_clear()
        try:
            with pytest.raises(BadRequestError):
                module.get_signed_data_verifier()
        finally:
            module._root_certificates.cache_clear()

    async def test_apple_error_raises_bad_request(self):
        mock_client = MagicMock(
            get_transaction_info=MagicMock(side_effect=RuntimeError("Apple API down"))
        )

        with patch("app.services.StorekitService.get_app_store_client", new_callable=AsyncMock, return_value=mock_client):
            with pytest.raises(BadRequestError) as exc:
                await StorekitService().verify_transaction("bad_txn")
            assert "could not verify" in exc.value.message
