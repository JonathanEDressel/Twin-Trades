"""The security checklist, as tests.

1. Authorization: user B can't read or act on user A's objects by id (MySQL has no
   row-level security, so this sweep is the guard).
2. Never trust the client: unknown fields on the profile update are refused.
3. Rate limiting: previews are capped per IP and per user; a forged token doesn't
   buy a fresh bucket; a lockout ends when its window does.
5. Logging & monitoring: failed logins, denials and 429s are logged as events;
   failed-login spikes alert the admins once.
"""
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import jwt
from sqlalchemy import select
from structlog.testing import capture_logs

from app.controllers.AuthDbContext import AuthDbContext
from app.helper.Config import settings
from app.helper.Security import JWT_AUDIENCE, JWT_ISSUER, Security
from app.middleware.RateLimiters import limiter
from app.models.SubscriptionBillingEventModel import SubscriptionBillingEvent
from app.models.UserModel import LoginAudit, User, UserRole
from app.services.SecurityAlertService import SecurityAlertService, mask_ip
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (
    _confirm, _connection, _event, _membership, _portfolio, _preview, _user,
)

PASSWORD = "Correct-Horse1!"


async def _login_user(session, **kw) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}",
                password_hash=Security.hash_password(PASSWORD), **kw)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


# ── 1. Authorization (IDOR) ─────────────────────────────────────────────────

class TestNoCrossUserAccess:

    async def test_user_b_cannot_use_user_a_ids(self, client, session):
        alice = await _user(session)
        bob = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
        conn = await _connection(session, alice)
        a_headers = await auth_headers(session, alice)
        b_headers = await auth_headers(session, bob)
        pid, conn_id, alice_id = portfolio.id, conn.id, alice.id

        # Alice starts a copy, so she has a batch, a membership and a connection.
        preview = await _preview(client, a_headers, kind="initial_buy", portfolio_id=pid,
                                 brokerage_connection_id=conn_id, amount="1000")
        assert preview.status_code == 200, preview.text
        batch_id = preview.json()["batch_id"]
        # A second preview whose token Bob will try to spend.
        token = (await _preview(client, a_headers, kind="add_funds", portfolio_id=pid,
                                brokerage_connection_id=conn_id, amount="50")).json().get("batch_token")
        assert (await _confirm(client, a_headers, preview.json()["batch_token"])).status_code == 200

        # Her receipt.
        assert (await client.get(f"/trades/batches/{batch_id}", headers=b_headers)).status_code == 404
        # Her account, in a preview.
        stolen = await _preview(client, b_headers, kind="initial_buy", portfolio_id=pid,
                                brokerage_connection_id=conn_id, amount="1000")
        assert stolen.status_code in (403, 404) or not stolen.json().get("batch_token")
        # Her preview token.
        if token:
            assert (await _confirm(client, b_headers, token)).status_code in (400, 404, 409)
        # Her account: rename and disconnect.
        assert (await client.patch(f"/brokerages/connections/{conn_id}", json={"nickname": "mine"},
                                   headers=b_headers)).status_code == 404
        assert (await client.delete(f"/brokerages/connections/{conn_id}", headers=b_headers)).status_code == 404
        # Her trade history never shows up in his.
        history = (await client.get("/trades/history", headers=b_headers)).json()
        assert history["total"] == 0

        # His leave call can't close her copy.
        session.expire_all()
        from app.models.PortfolioModel import UserPortfolio
        copy = (await session.execute(select(UserPortfolio).where(
            UserPortfolio.user_id == alice_id, UserPortfolio.portfolio_id == pid))).scalar_one()
        copy_id = copy.id
        await client.delete(f"/portfolios/{pid}/leave?membership_id={copy_id}", headers=b_headers)
        session.expire_all()
        assert (await session.get(UserPortfolio, copy_id)).left_at is None

    async def test_private_portfolio_hidden_from_non_followers(self, client, session):
        alice = await _user(session)
        bob = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        await _membership(session, alice, portfolio, await _connection(session, alice))
        portfolio.is_active = False
        await session.commit()
        pid = portfolio.id

        assert (await client.get(f"/portfolios/{pid}", headers=await auth_headers(session, alice))).status_code == 200
        assert (await client.get(f"/portfolios/{pid}", headers=await auth_headers(session, bob))).status_code == 404

    async def test_rejecting_someone_elses_update_looks_like_not_found(self, client, session):
        alice = await _user(session)
        bob = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        await _membership(session, alice, portfolio, await _connection(session, alice))
        event = await _event(session, portfolio, {"MSFT": 100})

        not_member = await client.post(f"/rebalances/{event.id}/reject", headers=await auth_headers(session, bob))
        missing = await client.post("/rebalances/999999/reject", headers=await auth_headers(session, bob))
        assert not_member.status_code == missing.status_code == 404
        assert not_member.json() == missing.json()

    async def test_plain_user_refused_admin_routes_and_logged(self, client, session):
        bob = await _user(session)
        with capture_logs() as logs:
            resp = await client.get("/admin/users", headers=await auth_headers(session, bob))
        assert resp.status_code == 403
        denied = [e for e in logs if e["event"] == "authz_denied"]
        assert denied and denied[0]["path"] == "/admin/users"


# ── 2. Never trust the client ───────────────────────────────────────────────

class TestProfileUpdate:

    async def test_role_and_flags_cannot_be_sent(self, client, session):
        bob = await _user(session, subscription_exempt=False)
        headers = await auth_headers(session, bob)
        bob_id = bob.id
        for field, value in (("role", "admin"), ("subscription_exempt", True), ("is_active", False),
                             ("sim_trading_enabled", True), ("live_trading_enabled", True)):
            resp = await client.patch("/users/me", json={"display_name": "Bob", field: value}, headers=headers)
            assert resp.status_code == 422, field
        session.expire_all()
        bob = await session.get(User, bob_id)
        assert bob.role == UserRole.user and bob.subscription_exempt is False

    async def test_declared_fields_still_work(self, client, session):
        bob = await _user(session)
        resp = await client.patch("/users/me", json={"display_name": "Bobby"},
                                  headers=await auth_headers(session, bob))
        assert resp.status_code == 200 and resp.json()["display_name"] == "Bobby"


# ── 3. Rate limiting ────────────────────────────────────────────────────────

class TestRateLimits:

    async def test_previews_capped_per_user(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        body = {"kind": "full_sell", "portfolio_id": 999999}
        codes = [(await client.post("/trades/preview", json=body, headers=headers)).status_code
                 for _ in range(60)]
        assert 429 not in codes
        with capture_logs() as logs:
            over = await client.post("/trades/preview", json=body, headers=headers)
        assert over.status_code == 429
        hit = [e for e in logs if e["event"] == "rate_limited"]
        assert hit and hit[0]["user_id"] == user.id and hit[0]["path"] == "/trades/preview"

    async def test_one_account_cant_spread_calls_over_ips(self, session):
        """Per-IP and per-user limits are stacked: 30 previews from each of two IPs
        use up the account's 60/hour, though neither IP is near its own limit."""
        from httpx import ASGITransport, AsyncClient
        from app.Server import create_app
        from app.helper.Database import get_session

        app = create_app()

        async def _session():
            yield session
        app.dependency_overrides[get_session] = _session

        user = await _user(session)
        headers = await auth_headers(session, user)
        body = {"kind": "full_sell", "portfolio_id": 999999}
        clients = [AsyncClient(transport=ASGITransport(app=app, client=(ip, 1234)), base_url="http://test")
                   for ip in ("198.51.100.1", "198.51.100.2")]
        try:
            for c in clients:
                for _ in range(30):
                    assert (await c.post("/trades/preview", json=body, headers=headers)).status_code != 429
            assert (await clients[0].post("/trades/preview", json=body, headers=headers)).status_code == 429
            # A different account on the same IP still has its own allowance.
            other = await auth_headers(session, await _user(session))
            assert (await clients[0].post("/trades/preview", json=body, headers=other)).status_code != 429
        finally:
            for c in clients:
                await c.aclose()

    def test_forged_token_counts_by_ip(self):
        from starlette.requests import Request
        from app.middleware.RateLimiters import user_key

        forged = jwt.encode({"sub": "12345", "typ": "access", "aud": JWT_AUDIENCE, "iss": JWT_ISSUER,
                             "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                             "iat": datetime.now(timezone.utc), "jti": "x"},
                            "not-the-real-secret-not-the-real-secret", algorithm="HS256")
        scope = {"type": "http", "headers": [(b"authorization", f"Bearer {forged}".encode())],
                 "client": ("198.51.100.4", 1234), "method": "GET", "path": "/"}
        assert user_key(Request(scope)) == "anon:198.51.100.4"

    async def test_valid_token_counts_by_user(self, session):
        from starlette.requests import Request
        from app.middleware.RateLimiters import user_key

        user = await _user(session)
        headers = await auth_headers(session, user)
        scope = {"type": "http", "headers": [(b"authorization", headers["Authorization"].encode())],
                 "client": ("198.51.100.4", 1234), "method": "GET", "path": "/"}
        assert user_key(Request(scope)) == f"user:{user.id}"


class TestLockout:

    async def test_failures_while_locked_dont_extend_the_lock(self, client, session):
        user = await _login_user(session)
        auth_db = AuthDbContext(session)
        old = datetime.now(timezone.utc) - timedelta(minutes=14)
        for _ in range(10):
            await auth_db.insert_login_audit(user.id, "203.0.113.9", "test", False, "bad_password")
        await session.flush()
        # Back-date the failures that caused the lock to just inside the window.
        for row in (await session.execute(select(LoginAudit).where(LoginAudit.user_id == user.id))).scalars():
            row.created_at = old
        await session.commit()

        # Locked now: an attacker keeps trying, as often as the per-IP limit allows.
        for _ in range(10):
            resp = await client.post("/auth/login", json={"email": user.email, "password": "Wrong-pass1!"})
            assert resp.status_code == 401
        reasons = (await session.execute(select(LoginAudit.reason).where(
            LoginAudit.user_id == user.id, LoginAudit.created_at > old))).scalars().all()
        assert set(reasons) == {"locked"}

        # Once the original failures age out, the real owner gets in.
        for row in (await session.execute(select(LoginAudit).where(
                LoginAudit.user_id == user.id, LoginAudit.reason == "bad_password"))).scalars():
            row.created_at = datetime.now(timezone.utc) - timedelta(minutes=16)
        await session.commit()
        limiter.reset()           # a new 15 minutes for the per-IP limit too
        ok = await client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
        assert ok.status_code == 200, ok.text


# ── 5. Logging & monitoring ─────────────────────────────────────────────────

class TestSecurityEvents:

    async def test_failed_login_logged_without_email(self, client, session):
        user = await _login_user(session)
        with capture_logs() as logs:
            await client.post("/auth/login", json={"email": user.email, "password": "Wrong-pass1!"})
            await client.post("/auth/login", json={"email": "nobody@twintrades.dev", "password": PASSWORD})
        failed = [e for e in logs if e["event"] == "auth_failed_login"]
        assert [e["reason"] for e in failed] == ["bad_password", "unknown_user"]
        assert failed[0]["user_id"] == user.id
        assert not any("@" in str(v) for e in failed for v in e.values())


class TestSecurityAlerts:

    async def _fail(self, session, ip, user_id=None, n=1):
        auth_db = AuthDbContext(session)
        for _ in range(n):
            await auth_db.insert_login_audit(user_id, ip, "bot", False, "bad_password")
        await session.commit()

    async def test_spike_from_one_ip_emails_admins_once(self, session, monkeypatch):
        admin = await _login_user(session, role=UserRole.admin)
        ip = f"198.51.100.{uuid.uuid4().int % 200 + 1}"
        await self._fail(session, ip, n=settings.SECURITY_ALERT_IP_FAILURES)
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")

        with patch("app.integrations.Mailer.send_email", new_callable=AsyncMock) as mail:
            alerts = await SecurityAlertService(session).run()
            assert any(a.rule == "failed_logins_ip" and a.key == ip for a in alerts)
            recipients = [c.args[0] for c in mail.call_args_list]
            assert admin.email in recipients
            body = mail.call_args.args[2]
            assert mask_ip(ip) in body and ip not in body

            # Still spiking a minute later: no second email within the hour.
            mail.reset_mock()
            again = await SecurityAlertService(session).run(datetime.now(timezone.utc) + timedelta(minutes=1))
            assert not any(a.key == ip for a in again)

    async def test_spike_against_one_account(self, session, monkeypatch):
        target = await _login_user(session)
        monkeypatch.setattr(settings, "SMTP_HOST", "")
        await self._fail(session, "203.0.113.50", user_id=target.id, n=settings.SECURITY_ALERT_ACCOUNT_FAILURES)
        with capture_logs() as logs:
            alerts = await SecurityAlertService(session).run()
        assert any(a.rule == "failed_logins_account" and a.key == str(target.id) for a in alerts)
        assert any(e["event"] == "security_alert" and e.get("target_user_id") == target.id for e in logs)

    async def test_quiet_below_threshold(self, session):
        ip = "192.0.2.77"
        await self._fail(session, ip, n=settings.SECURITY_ALERT_IP_FAILURES - 1)
        alerts = await SecurityAlertService(session).run()
        assert not any(a.key == ip for a in alerts)

    def test_mask_ip(self):
        assert mask_ip("185.220.101.7") == "185.220.x.x"
        assert mask_ip("2001:db8:1:2:3:4:5:6") == "2001:0db8:0001:0002::/64"
        assert mask_ip("not an ip") == "unknown"


# ── Apple purchases ─────────────────────────────────────────────────────────

class TestApplePurchaseBilling:

    async def test_each_transaction_billed_once(self, session, monkeypatch):
        from app.services.SubscriptionService import SubscriptionService

        user = await _user(session, subscription_exempt=False)
        original = f"o-{uuid.uuid4().hex}"
        txs = {t: {"bundleId": settings.APPLE_BUNDLE_ID, "productId": "com.twintrades.app.monthly",
                   "originalTransactionId": original, "transactionId": t,
                   "expiresDate": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp() * 1000)}
               for t in (f"t1-{original}", f"t2-{original}")}

        async def fake_verify(self, transaction_id):
            return txs[transaction_id]
        monkeypatch.setattr("app.services.StorekitService.StorekitService.verify_transaction", fake_verify)

        service = SubscriptionService(session)
        for t in [*txs, *txs, *txs]:          # renewal sent back and forth
            await service.verify_apple_transaction(user.id, t)
            await session.commit()

        rows = (await session.execute(select(SubscriptionBillingEvent).where(
            SubscriptionBillingEvent.user_id == user.id))).scalars().all()
        assert sorted(r.apple_transaction_id for r in rows) == sorted(txs)
