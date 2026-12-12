"""Seal and unseal user secrets with that user's own data key.

This is the only way application code should encrypt or decrypt a stored
secret. See app/helper/Crypto.py for the key layout.
"""
import asyncio

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper import Crypto
from app.models.UserModel import User

# Every sealed column, as (table, column) — the column name used in the
# associated data drops the "_enc" suffix so it names the secret, not storage.
PHONE_NUMBER = ("users", "phone_number")
TOTP_SECRET = ("users", "totp_secret")
TOTP_PENDING = ("users", "totp_pending")
ACCESS_TOKEN = ("brokerage_connections", "access_token")
REFRESH_TOKEN = ("brokerage_connections", "refresh_token")
SEALED_FIELDS = (PHONE_NUMBER, ACCESS_TOKEN, REFRESH_TOKEN, TOTP_SECRET, TOTP_PENDING)
# Sealed with a key that also needs the phone's device key (not re-wrappable by
# rotate_keys without the phone, and deliberately absent from SEALED_FIELDS).
DIRECT_LOGIN = ("brokerage_connections", "direct_login")
# A multi-step brokerage sign-in in progress (Robinhood): non-secret step state, sealed
# with the user's data key so the phone can carry it between steps untampered.
DIRECT_PENDING = ("brokerage_connections", "direct_pending")


def parse_device_key(value: str | None) -> bytes:
    """The phone's device key, base64url without padding (43 characters)."""
    import base64
    import binascii
    import re
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise Crypto.CryptoError("Bad device key")
    try:
        raw = base64.urlsafe_b64decode(value + "=")
    except (binascii.Error, ValueError):
        raise Crypto.CryptoError("Bad device key") from None
    if len(raw) != Crypto.DEVICE_KEY_BYTES:
        raise Crypto.CryptoError("Bad device key")
    return raw


class DataKeyService:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def _load_dek(self, user_id: int, lock: bool = False) -> bytes | None:
        stmt = select(User.dek_wrapped, User.dek_kek_id).where(User.id == user_id)
        if lock:
            stmt = stmt.with_for_update()
        row = (await self.session.execute(stmt)).first()
        if row is None or not row.dek_wrapped:
            return None
        return await asyncio.to_thread(Crypto.unwrap_dek, row.dek_wrapped, row.dek_kek_id, user_id)

    async def _dek_for_write(self, user_id: int) -> bytes:
        dek = await self._load_dek(user_id)
        if dek is not None:
            return dek
        dek = Crypto.new_dek()
        wrapped, kek_id = await asyncio.to_thread(Crypto.wrap_dek, dek, user_id)
        result = await self.session.execute(
            update(User)
            .where(User.id == user_id, User.dek_wrapped.is_(None))
            .values(dek_wrapped=wrapped, dek_kek_id=kek_id)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            return dek
        # Another request created the key first; use theirs (locking read so
        # we see their committed row rather than our transaction's snapshot).
        dek = await self._load_dek(user_id, lock=True)
        if dek is None:
            raise Crypto.CryptoError(f"User {user_id} does not exist")
        return dek

    async def seal(self, user_id: int, field: tuple[str, str], plaintext: str) -> str:
        dek = await self._dek_for_write(user_id)
        return Crypto.seal(dek, plaintext, field[0], field[1], user_id)

    async def seal_optional(self, user_id: int, field: tuple[str, str], plaintext: str | None) -> str | None:
        return None if plaintext is None else await self.seal(user_id, field, plaintext)

    async def unseal(self, user_id: int, field: tuple[str, str], token: str) -> str:
        if not Crypto.is_sealed(token):
            # Written before envelope encryption; re-encrypted by the migration.
            return Crypto.legacy_decrypt(token)
        dek = await self._load_dek(user_id)
        if dek is None:
            raise Crypto.CryptoError("No data key for this user")
        return Crypto.unseal(dek, token, field[0], field[1], user_id)

    async def unseal_optional(self, user_id: int, field: tuple[str, str], token: str | None) -> str | None:
        return None if token is None else await self.unseal(user_id, field, token)

    # ── Device-bound secrets (need the user's phone) ────────────────────────

    async def seal_with_device(self, user_id: int, field: tuple[str, str], plaintext: str, device_key: bytes,
                               context: str = "") -> str:
        """`context` (e.g. "fidelity:<account ref>") goes into both the key derivation and
        the associated data, so a sealed login only opens for the one account it was
        sealed for: copied to another row, broker or user, it won't decrypt."""
        dek = await self._dek_for_write(user_id)
        column = f"{field[1]}:{context}" if context else field[1]
        key = Crypto.device_bound_key(dek, device_key, user_id, f"{field[0]}:{column}")
        return Crypto.seal(key, plaintext, field[0], column, user_id)

    async def unseal_with_device(self, user_id: int, field: tuple[str, str], token: str, device_key: bytes,
                                 context: str = "") -> str:
        """Raises CryptoError for a wrong device key or context as for any tampering."""
        dek = await self._load_dek(user_id)
        if dek is None:
            raise Crypto.CryptoError("No data key for this user")
        column = f"{field[1]}:{context}" if context else field[1]
        key = Crypto.device_bound_key(dek, device_key, user_id, f"{field[0]}:{column}")
        return Crypto.unseal(key, token, field[0], column, user_id)
