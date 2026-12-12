"""Security rules for admin user management (Phase 1.2)."""
import uuid

import pytest

from sqlalchemy import select, update

from app.helper.Security import Security
from app.models.AdminModel import ChangeLog
from app.models.UserModel import RefreshToken, User, UserRole
from tests.helpers import auth_headers

PASSWORD = "Correct-Horse1!"
ADMIN_SET_PASSWORD = "Temp-Pass-99!"


async def _user(session, role=UserRole.user, **kw) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(
        email=f"{tag}@twintrades.dev",
        username=f"u{tag}",
        password_hash=Security.hash_password(PASSWORD),
        role=role,
        **kw,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _patch(client, session, actor, target, body):
    headers = await auth_headers(session, actor, step_up=True)
    return await client.patch(f"/admin/users/{target.id}", json=body, headers=headers)


async def _only_site_admin(session, keep: User) -> None:
    """Make `keep` the only active site admin (the test DB is shared across tests)."""
    await session.execute(
        update(User)
        .where(User.role == UserRole.ultimate_admin, User.id != keep.id)
        .values(is_active=False)
    )
    await session.commit()


class TestAdminLimits:

    async def test_admin_cannot_change_another_admins_password(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, target, {"password": ADMIN_SET_PASSWORD})
        assert resp.status_code == 403
        await session.refresh(target)
        assert Security.verify_password(PASSWORD, target.password_hash)

    async def test_admin_cannot_change_another_admins_email(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, target, {"email": "taken-over@twintrades.dev"})
        assert resp.status_code == 403

    async def test_admin_cannot_demote_or_deactivate_another_admin(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.admin)
        assert (await _patch(client, session, actor, target, {"role": "user"})).status_code == 403
        assert (await _patch(client, session, actor, target, {"is_active": False})).status_code == 403

    async def test_admin_can_still_rename_another_admin(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, target, {"display_name": "New Name"})
        assert resp.status_code == 200

    async def test_resending_unchanged_role_is_not_a_change(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, target, {"role": "admin", "display_name": "X"})
        assert resp.status_code == 200

    async def test_admin_cannot_edit_site_admin(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session, UserRole.ultimate_admin)
        resp = await _patch(client, session, actor, target, {"display_name": "x"})
        assert resp.status_code == 403

    async def test_admin_cannot_grant_site_admin(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session)
        resp = await _patch(client, session, actor, target, {"role": "ultimate_admin"})
        assert resp.status_code == 403

    async def test_site_admin_can_change_admin_password(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, target, {"password": ADMIN_SET_PASSWORD})
        assert resp.status_code == 200

    @pytest.mark.parametrize("body", [
        {"role": "admin"},
        {"is_active": False},
        {"email": f"target-{uuid.uuid4().hex[:8]}@example.com"},
        {"password": "An0ther-Strong-Pass!"},
        {"display_name": "x", "sim_trading_enabled": True, "subscription_exempt": True},
    ])
    async def test_no_password_check_needed(self, client, session, body):
        # No password prompt: an authenticator code (step-up) and the role are the gate.
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        headers = await auth_headers(session, actor, step_up=True)
        resp = await client.patch(f"/admin/users/{target.id}", json=body, headers=headers)
        assert resp.status_code == 200, resp.text

    async def test_edits_still_need_admin(self, client, session):
        actor = await _user(session)
        target = await _user(session)
        headers = await auth_headers(session, actor)
        resp = await client.patch(f"/admin/users/{target.id}", json={"sim_trading_enabled": True}, headers=headers)
        assert resp.status_code == 403

    async def test_unknown_fields_refused(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        resp = await _patch(client, session, actor, target, {"password_hash": "x"})
        assert resp.status_code == 422

    async def test_weak_password_refused(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        resp = await _patch(client, session, actor, target, {"password": "password"})
        assert resp.status_code == 422


class TestSelfEdits:

    async def test_cannot_change_own_role_or_status(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        await _user(session, UserRole.ultimate_admin)  # so the last-admin guard isn't what stops it
        assert (await _patch(client, session, actor, actor, {"role": "user"})).status_code == 403
        assert (await _patch(client, session, actor, actor, {"is_active": False})).status_code == 403

    async def test_cannot_set_own_password_here(self, client, session):
        actor = await _user(session, UserRole.admin)
        resp = await _patch(client, session, actor, actor, {"password": ADMIN_SET_PASSWORD})
        assert resp.status_code == 403


class TestAdminSetPassword:

    async def test_forces_change_and_ends_sessions(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        target_headers = await auth_headers(session, target)
        assert (await client.get("/users/me", headers=target_headers)).status_code == 200

        resp = await _patch(client, session, actor, target, {"password": ADMIN_SET_PASSWORD})
        assert resp.status_code == 200

        await session.refresh(target)
        assert target.must_change_password is True
        assert Security.verify_password(ADMIN_SET_PASSWORD, target.password_hash)
        # The old access token and every refresh token are dead.
        assert (await client.get("/users/me", headers=target_headers)).status_code == 401
        live = await session.execute(
            select(RefreshToken).where(RefreshToken.user_id == target.id, RefreshToken.revoked_at.is_(None))
        )
        assert live.first() is None

        # Signing in with the admin-set password gives a change-password-only token.
        login = await client.post("/auth/login", json={"email": target.email, "password": ADMIN_SET_PASSWORD})
        assert login.status_code == 200
        token = login.json()["access_token"]
        me = await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 403

    async def test_role_change_ends_sessions(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session, UserRole.admin)
        target_headers = await auth_headers(session, target)
        assert (await _patch(client, session, actor, target, {"role": "user"})).status_code == 200
        assert (await client.get("/users/me", headers=target_headers)).status_code == 401

    async def test_display_name_change_keeps_sessions(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        target_headers = await auth_headers(session, target)
        assert (await _patch(client, session, actor, target, {"display_name": "Kept"})).status_code == 200
        assert (await client.get("/users/me", headers=target_headers)).status_code == 200


class TestLastSiteAdmin:

    async def test_can_demote_a_site_admin_while_another_remains(self, client, session):
        target = await _user(session, UserRole.ultimate_admin)
        actor = await _user(session, UserRole.ultimate_admin)
        await _only_site_admin(session, keep=actor)
        target.is_active = True
        await session.commit()
        assert (await _patch(client, session, actor, target, {"role": "admin"})).status_code == 200

    async def test_guard_on_demotion_and_deactivation(self, session):
        """Service-level: with one active site admin, nobody can demote or deactivate them."""
        from app.helper.ErrorHandler import BadRequestError
        from app.schemas.User import AdminUserUpdatePayload
        from app.services.AdminService import AdminService

        only = await _user(session, UserRole.ultimate_admin)
        await _only_site_admin(session, keep=only)
        only_id = only.id
        service = AdminService(session)
        for body in ({"role": "admin"}, {"is_active": False}):
            try:
                await service.update_user(999_999, "ultimate_admin", only_id, AdminUserUpdatePayload(**body))
            except BadRequestError:
                await session.rollback()
            else:
                raise AssertionError(f"{body} removed the last site admin")
        await session.refresh(only)
        assert only.role == UserRole.ultimate_admin and only.is_active

    async def test_cannot_delete_last_site_admin(self, client, session):
        only = await _user(session, UserRole.ultimate_admin)
        await _only_site_admin(session, keep=only)
        only_id = only.id
        from app.helper.ErrorHandler import BadRequestError
        from app.services.AdminService import AdminService
        try:
            await AdminService(session).delete_user(999_999, only_id)
        except BadRequestError:
            await session.rollback()
        else:
            raise AssertionError("deleted the last site admin")


class TestChangeLog:

    async def test_detail_has_no_personal_data(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        new_email = f"{uuid.uuid4().hex[:8]}@example.org"
        body = {"email": new_email, "password": ADMIN_SET_PASSWORD, "role": "admin"}
        assert (await _patch(client, session, actor, target, body)).status_code == 200

        row = (await session.execute(
            select(ChangeLog)
            .where(ChangeLog.entity_type == "user", ChangeLog.entity_id == target.id)
            .order_by(ChangeLog.id.desc())
        )).scalars().first()
        assert row is not None
        assert new_email not in row.detail
        assert ADMIN_SET_PASSWORD not in row.detail
        assert "email changed" in row.detail
        assert "password changed" in row.detail
        assert "role: user -> admin" in row.detail


class TestOnlySiteAdminsChangeRoles:
    """One admin can't mint another: only a site admin grants or removes admin rights."""

    async def test_admin_cannot_promote_a_user(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session)
        resp = await _patch(client, session, actor, target, {"role": "admin"})
        assert resp.status_code == 403
        await session.refresh(target)
        assert target.role == UserRole.user

    async def test_admin_cannot_take_over_then_promote(self, client, session):
        actor = await _user(session, UserRole.admin)
        target = await _user(session)
        resp = await _patch(client, session, actor, target,
                            {"email": f"{uuid.uuid4().hex[:8]}@example.org", "password": ADMIN_SET_PASSWORD,
                             "role": "admin"})
        assert resp.status_code == 403
        await session.refresh(target)
        assert target.role == UserRole.user and Security.verify_password(PASSWORD, target.password_hash)

    async def test_site_admin_promotes_and_the_password_must_change_before_2fa(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        assert (await _patch(client, session, actor, target, {"role": "admin"})).status_code == 200
        await session.refresh(target)
        assert target.role == UserRole.admin and target.must_change_password

        login = await client.post("/auth/login", json={"email": target.email, "password": PASSWORD})
        assert login.status_code == 200
        restricted = {"Authorization": f"Bearer {login.json()['access_token']}"}
        # Whoever only knows the old password can't enrol an authenticator.
        assert (await client.post("/auth/mfa/totp/setup", headers=restricted)).status_code == 403

    async def test_reset_mfa_forces_a_password_change(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session, UserRole.admin)
        assert (await _patch(client, session, actor, target, {"reset_mfa": True})).status_code == 200
        await session.refresh(target)
        assert target.must_change_password

    async def test_demotion_doesnt_force_a_password_change(self, client, session):
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session, UserRole.admin)
        assert (await _patch(client, session, actor, target, {"role": "user"})).status_code == 200
        await session.refresh(target)
        assert not target.must_change_password


class TestAccountAlerts:

    async def test_previous_address_told_when_an_admin_changes_email_or_password(self, client, session, monkeypatch):
        from unittest.mock import AsyncMock, patch
        from app.helper.Config import settings
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
        actor = await _user(session, UserRole.admin)
        target = await _user(session)
        old_email = target.email
        new_email = f"{uuid.uuid4().hex[:8]}@example.org"
        with patch("app.integrations.Mailer.send_email", new_callable=AsyncMock) as mail:
            resp = await _patch(client, session, actor, target, {"email": new_email, "password": ADMIN_SET_PASSWORD})
        assert resp.status_code == 200
        (to, subject, body), _ = mail.await_args
        assert to == old_email
        assert new_email not in body and ADMIN_SET_PASSWORD not in body

    async def test_site_admins_told_about_role_changes(self, client, session, monkeypatch):
        from unittest.mock import AsyncMock, patch
        from app.helper.Config import settings
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        with patch("app.integrations.Mailer.send_email", new_callable=AsyncMock) as mail:
            assert (await _patch(client, session, actor, target, {"role": "admin"})).status_code == 200
        recipients = {call.args[0] for call in mail.await_args_list}
        assert actor.email in recipients
        assert all("role" in call.args[1] for call in mail.await_args_list)

    async def test_a_failing_mailer_doesnt_fail_the_edit(self, client, session, monkeypatch):
        from unittest.mock import AsyncMock, patch
        from app.helper.Config import settings
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
        actor = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        with patch("app.integrations.Mailer.send_email", new=AsyncMock(side_effect=OSError("down"))):
            assert (await _patch(client, session, actor, target, {"role": "admin"})).status_code == 200


class TestDeletedAccountDetail:

    async def test_only_site_admins_see_a_deleted_account(self, client, session):
        from datetime import datetime, timezone
        admin = await _user(session, UserRole.admin)
        site_admin = await _user(session, UserRole.ultimate_admin)
        gone = await _user(session, deleted_at=datetime.now(timezone.utc), is_active=False)
        url = f"/admin/users/{gone.id}"
        assert (await client.get(url, headers=await auth_headers(session, admin))).status_code == 404
        assert (await client.get(url, headers=await auth_headers(session, site_admin))).status_code == 200
