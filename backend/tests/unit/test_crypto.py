"""Envelope encryption (Phase 1.3)."""
import base64
import os
import uuid

import pytest
from sqlalchemy import select

from app.helper import Crypto
from app.helper.Config import settings
from app.helper.Security import Security
from app.models.UserModel import User
from app.services.DataKeyService import (
    DataKeyService, ACCESS_TOKEN, PHONE_NUMBER, REFRESH_TOKEN, SNAPTRADE_SECRET,
)


async def _user(session) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}", password_hash="x")
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@pytest.fixture
def fresh_cache():
    Crypto.clear_dek_cache()
    yield
    Crypto.clear_dek_cache()


class TestSealing:

    async def test_round_trip(self, session):
        user = await _user(session)
        keys = DataKeyService(session)
        token = await keys.seal(user.id, SNAPTRADE_SECRET, "s3cret")
        assert token.startswith("v1:")
        assert "s3cret" not in token
        assert await keys.unseal(user.id, SNAPTRADE_SECRET, token) == "s3cret"

    async def test_each_seal_uses_a_fresh_nonce(self, session):
        user = await _user(session)
        keys = DataKeyService(session)
        a = await keys.seal(user.id, ACCESS_TOKEN, "same")
        b = await keys.seal(user.id, ACCESS_TOKEN, "same")
        assert a != b

    async def test_users_get_different_data_keys(self, session):
        a, b = await _user(session), await _user(session)
        keys = DataKeyService(session)
        await keys.seal(a.id, PHONE_NUMBER, "+15555550100")
        await keys.seal(b.id, PHONE_NUMBER, "+15555550100")
        await session.commit()
        rows = (await session.execute(
            select(User.id, User.dek_wrapped).where(User.id.in_([a.id, b.id]))
        )).all()
        assert len({r.dek_wrapped for r in rows}) == 2
        assert all(r.dek_wrapped for r in rows)

    async def test_ciphertext_cannot_move_to_another_user(self, session):
        a, b = await _user(session), await _user(session)
        keys = DataKeyService(session)
        await keys.seal(b.id, ACCESS_TOKEN, "b-token")  # b has a data key too
        token = await keys.seal(a.id, ACCESS_TOKEN, "a-token")
        with pytest.raises(Crypto.CryptoError):
            await keys.unseal(b.id, ACCESS_TOKEN, token)

    async def test_ciphertext_cannot_move_to_another_column(self, session):
        user = await _user(session)
        keys = DataKeyService(session)
        token = await keys.seal(user.id, REFRESH_TOKEN, "refresh")
        with pytest.raises(Crypto.CryptoError):
            await keys.unseal(user.id, ACCESS_TOKEN, token)

    async def test_tampering_is_detected(self, session):
        user = await _user(session)
        keys = DataKeyService(session)
        token = await keys.seal(user.id, SNAPTRADE_SECRET, "s3cret")
        blob = bytearray(base64.b64decode(token[3:]))
        blob[-1] ^= 0x01
        with pytest.raises(Crypto.CryptoError):
            await keys.unseal(user.id, SNAPTRADE_SECRET, "v1:" + base64.b64encode(bytes(blob)).decode())

    async def test_dek_is_wrapped_not_stored_plain(self, session, fresh_cache):
        user = await _user(session)
        await DataKeyService(session).seal(user.id, SNAPTRADE_SECRET, "x")
        await session.commit()
        row = (await session.execute(select(User.dek_wrapped, User.dek_kek_id).where(User.id == user.id))).one()
        assert row.dek_kek_id == f"local:{settings.BROKERAGE_ENCRYPTION_KEY_VERSION}"
        # The wrapped key is bound to its user: unwrapping it as anyone else fails.
        with pytest.raises(Crypto.CryptoError):
            Crypto.unwrap_dek(row.dek_wrapped, row.dek_kek_id, user.id + 1)

    async def test_legacy_ciphertext_still_readable(self, session):
        user = await _user(session)
        legacy = Crypto.legacy_encrypt("old-secret")
        assert not Crypto.is_sealed(legacy)
        assert await DataKeyService(session).unseal(user.id, SNAPTRADE_SECRET, legacy) == "old-secret"


class TestKeyRotation:

    async def test_rewrap_keeps_field_ciphertext_readable(self, session, monkeypatch, fresh_cache):
        user = await _user(session)
        keys = DataKeyService(session)
        token = await keys.seal(user.id, SNAPTRADE_SECRET, "rotate-me")
        await session.commit()
        old_row = (await session.execute(select(User.dek_wrapped, User.dek_kek_id).where(User.id == user.id))).one()

        old_key = settings.BROKERAGE_ENCRYPTION_KEY
        old_version = settings.BROKERAGE_ENCRYPTION_KEY_VERSION
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_KEY", os.urandom(32).hex())
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_KEY_VERSION", old_version + 1)
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_RETIRED_KEYS", f"{old_version}:{old_key}")
        Crypto.clear_dek_cache()

        dek = Crypto.unwrap_dek(old_row.dek_wrapped, old_row.dek_kek_id, user.id)
        wrapped, kek_id = Crypto.wrap_dek(dek, user.id)
        assert kek_id == f"local:{old_version + 1}"
        user.dek_wrapped, user.dek_kek_id = wrapped, kek_id
        await session.commit()

        # Drop the old key entirely: the field still decrypts via the new wrap.
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_RETIRED_KEYS", "")
        Crypto.clear_dek_cache()
        assert await DataKeyService(session).unseal(user.id, SNAPTRADE_SECRET, token) == "rotate-me"

    def test_missing_retired_key_fails_closed(self, monkeypatch, fresh_cache):
        dek = Crypto.new_dek()
        wrapped, kek_id = Crypto.wrap_dek(dek, 42)
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_KEY", os.urandom(32).hex())
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_KEY_VERSION", 99)
        Crypto.clear_dek_cache()
        with pytest.raises(Crypto.CryptoError):
            Crypto.unwrap_dek(wrapped, kek_id, 42)


class TestConfiguration:

    @pytest.mark.parametrize("bad", ["", "abc", "zz" * 32, "00" * 16, "00" * 33])
    def test_bad_master_key_stops_startup(self, monkeypatch, bad):
        monkeypatch.setattr(settings, "BROKERAGE_ENCRYPTION_KEY", bad)
        with pytest.raises(ValueError):
            Crypto.validate_configuration()

    def test_good_key_passes(self):
        Crypto.validate_configuration()


class TestAccountNumbers:

    @pytest.mark.parametrize("raw,masked", [
        ("123456789", "••••6789"),
        ("12-34 5678", "••••5678"),
        ("••••6789", "••••6789"),
        (None, None),
        ("", None),
    ])
    def test_only_last_four_kept(self, raw, masked):
        assert Security.mask_account_number(raw) == masked

    async def test_sync_stores_masked_number(self, session):
        from app.controllers.BrokerageDbContext import BrokerageDbContext
        user = await _user(session)
        conn = await BrokerageDbContext(session).upsert_snaptrade_account(
            user.id, f"acct-{uuid.uuid4().hex[:6]}", "Robinhood", "Individual", "987654321",
        )
        assert conn.account_number_masked == "••••4321"


class TestPhoneNumber:

    async def test_phone_is_sealed_at_rest(self, client, session):
        from tests.helpers import auth_headers
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.patch("/users/me", json={"phone_number": "+15555550123"}, headers=headers)
        assert resp.status_code == 200
        await session.refresh(user)
        assert user.phone_number.startswith("v1:")
        assert await DataKeyService(session).unseal(user.id, PHONE_NUMBER, user.phone_number) == "+15555550123"

    async def test_bad_phone_refused(self, client, session):
        from tests.helpers import auth_headers
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.patch("/users/me", json={"phone_number": "call me"}, headers=headers)
        assert resp.status_code == 422
