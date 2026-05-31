import pytest
from unittest.mock import patch, AsyncMock

from app.services.SnapTradeService import SnapTradeService
from app.models.UserModel import User
from app.models.BrokerageModel import BrokerageConnection
from app.helper.ErrorHandler import NotFoundError


async def _create_user(session, email, username, **kw):
    user = User(email=email, username=username, password_hash="x", **kw)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _patch_security():
    """Patch Security in the service namespace so encryption is deterministic and
    independent of the configured key."""
    return patch("app.services.SnapTradeService.Security")


class TestEnsureRegistered:

    async def test_registers_once_then_reuses(self, session):
        user = await _create_user(session, "reg@test.com", "reguser")

        with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient, _patch_security() as MockSec:
            MockSec.encrypt_brokerage_token.side_effect = lambda s: f"enc:{s}"
            MockSec.decrypt_brokerage_token.side_effect = lambda s: s.replace("enc:", "")
            c = MockClient.return_value
            c.register_user = AsyncMock(return_value={"user_id": "snap-reg", "user_secret": "sek"})

            svc = SnapTradeService(session)
            uid, secret = await svc.ensure_registered(user)

            assert uid == "snap-reg"
            assert secret == "sek"
            assert user.snaptrade_user_id == "snap-reg"
            c.register_user.assert_awaited_once()

            # Already registered → no second registration call.
            uid2, _ = await svc.ensure_registered(user)
            assert uid2 == "snap-reg"
            c.register_user.assert_awaited_once()


class TestSyncAccounts:

    async def test_creates_a_connection_per_account(self, session):
        user = await _create_user(
            session, "sync@test.com", "syncuser",
            snaptrade_user_id="snap-usync", snaptrade_user_secret_enc="enc",
        )

        with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient, _patch_security() as MockSec:
            MockSec.decrypt_brokerage_token.side_effect = lambda s: "sek"
            c = MockClient.return_value
            c.list_accounts = AsyncMock(return_value=[
                {"snaptrade_account_id": "A1", "brokerage_name": "Robinhood", "account_name": "Individual", "account_number_masked": "1234"},
                {"snaptrade_account_id": "A2", "brokerage_name": "Schwab", "account_name": "Roth", "account_number_masked": "9999"},
            ])

            conns = await SnapTradeService(session).sync_accounts(user)

        assert len(conns) == 2
        assert {c.account_id for c in conns} == {"A1", "A2"}
        # Re-syncing should upsert, not duplicate.
        with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient, _patch_security() as MockSec:
            MockSec.decrypt_brokerage_token.side_effect = lambda s: "sek"
            c = MockClient.return_value
            c.list_accounts = AsyncMock(return_value=[
                {"snaptrade_account_id": "A1", "brokerage_name": "Robinhood", "account_name": "Individual", "account_number_masked": "1234"},
            ])
            conns2 = await SnapTradeService(session).sync_accounts(user)
        assert len([c for c in conns2 if c.account_id in {"A1", "A2"}]) == 2


class TestOwnershipEnforcement:

    async def test_balance_rejects_unowned_connection(self, session):
        owner = await _create_user(session, "owner@test.com", "owner", snaptrade_user_id="s-o", snaptrade_user_secret_enc="enc")
        other = await _create_user(session, "other@test.com", "other", snaptrade_user_id="s-x", snaptrade_user_secret_enc="enc")
        conn = BrokerageConnection(user_id=owner.id, brokerage_slug="snaptrade", account_id="A1")
        session.add(conn)
        await session.commit()
        await session.refresh(conn)

        with patch("app.services.SnapTradeService.SnapTradeClient"):
            with pytest.raises(NotFoundError):
                await SnapTradeService(session).get_balance(other, conn.id)
