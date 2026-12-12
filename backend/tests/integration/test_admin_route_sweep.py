"""Every /admin route refuses callers without a token (401) and plain users (403).

The list is built from the app's own routes, so a new admin endpoint is covered
the moment it is registered. The server is the only source of truth for roles:
hiding screens in a client is not a control.
"""
import re
import uuid

import pytest
from fastapi.routing import APIRoute

from app.Server import create_app
from app.helper.Security import Security
from app.models.UserModel import User, UserRole
from tests.helpers import auth_headers

PASSWORD = "Correct-Horse1!"


def _walk(routes, prefix=""):
    """Every APIRoute, including those inside included routers (FastAPI 0.16x keeps
    them in a lazy wrapper with the router's own routes in `original_router`)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route.methods
        elif hasattr(route, "original_router"):
            ctx = getattr(route, "include_context", None)
            yield from _walk(route.original_router.routes, prefix + (getattr(ctx, "prefix", "") or ""))


def _admin_routes() -> list[tuple[str, str]]:
    routes = []
    for full_path, methods in _walk(create_app().routes):
        if full_path.startswith("/admin"):
            path = re.sub(r"\{[^}]+\}", "1", full_path)
            for method in sorted(methods - {"HEAD", "OPTIONS"}):
                routes.append((method, path))
    return sorted(set(routes))


ADMIN_ROUTES = _admin_routes()


async def _user(session, role=UserRole.user) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}",
                password_hash=Security.hash_password(PASSWORD), role=role)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _call(client, method, path, headers=None):
    kwargs = {"headers": headers or {}}
    if method in ("POST", "PUT", "PATCH"):
        kwargs["json"] = {}
    return await client.request(method, path, **kwargs)


def test_sweep_is_not_empty():
    # Guards against the sweep silently testing nothing (e.g. a renamed prefix).
    assert len(ADMIN_ROUTES) >= 37


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
async def test_no_token_is_401(client, method, path):
    resp = await _call(client, method, path)
    assert resp.status_code == 401, resp.text


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
async def test_bad_token_is_401(client, method, path):
    resp = await _call(client, method, path, {"Authorization": "Bearer not-a-real-token"})
    assert resp.status_code == 401, resp.text


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
async def test_user_role_is_403(client, session, method, path):
    user = await _user(session)
    resp = await _call(client, method, path, await auth_headers(session, user))
    assert resp.status_code == 403, resp.text


class TestSiteAdminOnly:
    """Actions only an ultimate_admin may take are refused to a plain admin."""

    @pytest.mark.parametrize("method,suffix", [
        ("DELETE", ""),
        ("GET", "/export"),
        ("POST", "/erase"),
    ])
    async def test_admin_refused(self, client, session, method, suffix):
        admin = await _user(session, UserRole.admin)
        target = await _user(session)
        resp = await _call(client, method, f"/admin/users/{target.id}{suffix}",
                           await auth_headers(session, admin, step_up=True))
        assert resp.status_code == 403, resp.text

    async def test_admin_cannot_list_deleted_accounts(self, client, session):
        admin = await _user(session, UserRole.admin)
        resp = await client.get("/admin/users?deleted=true", headers=await auth_headers(session, admin))
        assert resp.status_code == 403

    async def test_admin_cannot_grant_site_admin(self, client, session):
        admin = await _user(session, UserRole.admin)
        target = await _user(session)
        resp = await client.patch(f"/admin/users/{target.id}", json={"role": "ultimate_admin"},
                                  headers=await auth_headers(session, admin, step_up=True))
        assert resp.status_code == 403
        await session.refresh(target)
        assert target.role == UserRole.user

    async def test_admin_cannot_edit_a_site_admin(self, client, session):
        admin = await _user(session, UserRole.admin)
        site_admin = await _user(session, UserRole.ultimate_admin)
        resp = await client.patch(f"/admin/users/{site_admin.id}", json={"display_name": "Taken over"},
                                  headers=await auth_headers(session, admin, step_up=True))
        assert resp.status_code == 403
