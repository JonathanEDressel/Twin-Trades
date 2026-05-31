import pytest
from unittest.mock import patch, AsyncMock

from app.helper.Security import Security
from app.models.UserModel import User
from app.models.BrokerageModel import BrokerageConnection


def _make_token(user_id: int) -> str:
    return Security.sign_jwt({"sub": str(user_id)})


async def _create_user(session, email, username, **kw):
    user = User(email=email, username=username, password_hash=Security.hash_password("password123"), **kw)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _patch_security():
    return patch("app.services.SnapTradeService.Security")


class TestSnapTradePortal:

    async def test_returns_portal_url(self, client, session):
        user = await _create_user(session, "portal@test.com", "portaluser")
        token = _make_token(user.id)

        with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient, _patch_security() as MockSec:
            MockSec.encrypt_brokerage_token.side_effect = lambda s: f"enc:{s}"
            MockSec.decrypt_brokerage_token.side_effect = lambda s: s
            c = MockClient.return_value
            c.register_user = AsyncMock(return_value={"user_id": "snap-portal", "user_secret": "sek"})
            c.login_portal_url = AsyncMock(return_value="https://app.snaptrade.com/connect/abc123")

            resp = await client.post(
                "/brokerages/snaptrade/portal",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        assert resp.json()["portal_url"].startswith("https://")

    async def test_requires_auth(self, client):
        resp = await client.post("/brokerages/snaptrade/portal")
        assert resp.status_code in (401, 403)


class TestSnapTradeSync:

    async def test_persists_connected_accounts(self, client, session):
        user = await _create_user(
            session, "syncapi@test.com", "syncapi",
            snaptrade_user_id="snap-isync", snaptrade_user_secret_enc="enc",
        )
        token = _make_token(user.id)

        with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient, _patch_security() as MockSec:
            MockSec.decrypt_brokerage_token.side_effect = lambda s: "sek"
            c = MockClient.return_value
            c.list_accounts = AsyncMock(return_value=[
                {"snaptrade_account_id": "A1", "brokerage_name": "Robinhood", "account_name": "Ind", "account_number_masked": "1234"},
            ])

            resp = await client.post(
                "/brokerages/snaptrade/accounts/sync",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert any(d["account_id"] == "A1" and d["brokerage_name"] == "Robinhood" for d in data)


class TestBalanceOwnership:

    async def test_rejects_other_users_connection(self, client, session):
        owner = await _create_user(session, "balowner@test.com", "balowner")
        other = await _create_user(session, "balother@test.com", "balother")
        conn = BrokerageConnection(user_id=owner.id, brokerage_slug="snaptrade", account_id="A1")
        session.add(conn)
        await session.commit()
        await session.refresh(conn)
        token = _make_token(other.id)

        resp = await client.get(
            f"/brokerages/connections/{conn.id}/balance",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code in (403, 404)
