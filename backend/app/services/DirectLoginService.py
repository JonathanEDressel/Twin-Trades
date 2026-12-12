"""Linking a direct (user-present) brokerage and opening it for one confirmation.

What signs in is sealed per account with DataKeyService.seal_with_device: a key derived
from the user's data key AND the device key held in their phone's keychain behind Face ID,
bound to that one broker and account. The server keeps only that ciphertext and never
stores the device key, a broker session, cookies or (for Robinhood) the password.

  * Fidelity: the login (username, password, optional authenticator secret). Fidelity
    sessions end after ~30 idle minutes, so each approval signs in again.
  * Robinhood: the session tokens from a sign-in done step by step (password, then a code
    or approval in the Robinhood app). Refreshed tokens are sealed again at each approval.
"""
import hashlib
import json
import time
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brokerages.Factory import BrokerageFactory
from app.direct.Session import DirectError, DirectSession
from app.helper import Crypto
from app.helper.Config import settings
from app.helper.ErrorHandler import AppError, BadRequestError
from app.helper.Logger import logger
from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection, DirectConsent
from app.services.DataKeyService import DIRECT_LOGIN, DIRECT_PENDING, DataKeyService, parse_device_key

BROKERS = {"fidelity": "Fidelity", "robinhood": "Robinhood"}
FLAGS = {"fidelity": "FIDELITY_DIRECT_ENABLED", "robinhood": "ROBINHOOD_DIRECT_ENABLED"}
PENDING_SECONDS = 600            # a multi-step sign-in must finish within 10 minutes
PAD_TO = 512                     # sealed logins are padded so their size doesn't hint at the password

_COMMON = (
    "Your sign-in is encrypted with a key that only this phone holds, so Twin Trades can use it only while "
    "you approve trades with Face ID. Orders are placed only after you review and swipe to approve them. "
    "You can disconnect at any time, which deletes what was stored."
)
CONSENT_TEXT = {
    "fidelity": (
        "Fidelity doesn't offer an official trading API, so Twin Trades connects with your own Fidelity "
        "login through an unofficial interface. Using it may go against Fidelity's terms of use, and "
        "Fidelity could ask you to verify your identity, limit, or lock your account. Twin Trades keeps your "
        "login (needed to sign in each time) and never stores your Fidelity session. Orders are whole shares. "
        + _COMMON
    ),
    "robinhood": (
        "Robinhood doesn't offer an official trading API for apps like this, so Twin Trades connects through "
        "an unofficial interface with a Robinhood sign-in you approve. Using it may go against Robinhood's "
        "terms of use, and Robinhood could ask you to verify your identity, limit, or lock your account. "
        "Twin Trades never stores your Robinhood password: it keeps the sign-in session Robinhood issues "
        "and renews it while you approve trades. If it expires, you link again. " + _COMMON
    ),
}


def _enabled(broker: str) -> bool:
    return broker in FLAGS and bool(getattr(settings, FLAGS[broker], False))


def _problem(e: DirectError, extra: Optional[dict] = None) -> AppError:
    if e.kind == "needs_code":
        return AppError(409, e.message, code="DIRECT_CODE_REQUIRED", extra=extra)
    if e.kind == "needs_approval":
        return AppError(409, e.message, code="DIRECT_APPROVAL_REQUIRED", extra=extra)
    if e.kind == "relink":
        return AppError(409, e.message, code="DIRECT_RELINK_REQUIRED")
    if e.kind == "sign_in_failed":
        # Repeated failures here would mean someone guessing a broker login through us.
        from app.helper.Logger import logger
        logger.warning("direct_sign_in_failed")
        return AppError(400, e.message, code="DIRECT_SIGN_IN_FAILED")
    if e.kind == "unavailable":
        return AppError(503, e.message, code="DIRECT_UNAVAILABLE")
    return AppError(502, e.message, code="DIRECT_BROKER_ERROR")


def _device_key(value: Optional[str]) -> bytes:
    if not value:
        raise AppError(400, "Approve with Face ID on your phone to use this account.", code="DEVICE_KEY_REQUIRED")
    try:
        return parse_device_key(value)
    except Crypto.CryptoError:
        raise AppError(400, "This phone's key isn't valid. Link the account again.", code="DEVICE_KEY_INVALID") from None


def account_ref(user_id: int, broker: str, number: str) -> str:
    """An opaque, stable id: the full account number is only inside the sealed login."""
    return hashlib.sha256(f"{user_id}:{broker}:{number}".encode()).hexdigest()[:32]


def _context(broker: str, ref: str) -> str:
    return f"{broker}:{ref}"


def _padded(data: dict) -> str:
    text = json.dumps(data, separators=(",", ":"))
    return text + " " * (-len(text) % PAD_TO)      # JSON ignores trailing spaces


def _username_tag(username: str) -> str:
    return hashlib.sha256(username.strip().lower().encode()).hexdigest()[:16]


class DirectLoginService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.keys = DataKeyService(session)

    @staticmethod
    def consent(broker: str) -> dict:
        if broker not in BROKERS:
            raise BadRequestError("Unknown brokerage")
        return {"broker": broker, "version": settings.DIRECT_CONSENT_VERSION, "text": CONSENT_TEXT[broker],
                "enabled": _enabled(broker)}

    # ── Linking ─────────────────────────────────────────────────────────────

    async def link(self, user, broker: str, *, username: str, password: str, totp_secret: Optional[str],
                   code: Optional[str], device_key: Optional[str], consented: bool, consent_version: str,
                   ip_address: Optional[str], user_agent: Optional[str],
                   pending: Optional[str] = None) -> list[BrokerageConnection]:
        if broker not in BROKERS:
            raise BadRequestError("Unknown brokerage")
        if not _enabled(broker):
            raise AppError(403, f"{BROKERS[broker]} connections are turned off right now.", code="DIRECT_DISABLED")
        if not consented or consent_version != settings.DIRECT_CONSENT_VERSION:
            raise AppError(400, "Please read and accept the notice first.", code="CONSENT_REQUIRED")
        key = _device_key(device_key)

        if broker == "robinhood":
            login = {"username": username, "password": password,
                     "state": await self._open_pending(user.id, username, pending)}
        else:
            login = {"username": username, "password": password, "totp_secret": totp_secret or None}

        session = None
        try:
            session = await DirectSession.open(broker, login, code)
            accounts = await session.call("accounts")
            state = await session.call("session_state") if broker == "robinhood" else None
        except DirectError as e:
            extra = None
            if e.kind in ("needs_code", "needs_approval") and e.detail:
                extra = {"step": e.detail.get("kind"),
                         "pending": await self._seal_pending(user.id, username, e.detail)}
            raise _problem(e, extra) from None
        finally:
            if session is not None:
                await session.close()
        if not accounts:
            raise BadRequestError(f"No {BROKERS[broker]} brokerage accounts were found to trade in.")
        if broker == "robinhood" and not state:
            raise AppError(503, "Robinhood didn't finish the sign-in. Try again.", code="DIRECT_UNAVAILABLE")

        self.session.add(DirectConsent(user_id=user.id, broker=broker, version=consent_version,
                                       ip_address=(ip_address or "")[:64] or None,
                                       user_agent=(user_agent or "")[:255] or None))
        stored = ({"session": state} if broker == "robinhood"
                  else {"username": username, "password": password, "totp_secret": totp_secret or None})
        linked = []
        for account in accounts:
            number = str(account["number"])
            ref = account_ref(user.id, broker, number)
            row = (await self.session.execute(select(BrokerageConnection).where(
                BrokerageConnection.user_id == user.id, BrokerageConnection.brokerage_slug == broker,
                BrokerageConnection.account_id == ref,
            ))).scalar_one_or_none()
            if row is None:
                row = BrokerageConnection(user_id=user.id, brokerage_slug=broker, account_id=ref)
                self.session.add(row)
            row.brokerage_name = BROKERS[broker]
            row.account_name = account.get("name")
            row.account_number_masked = Security.mask_account_number(number)
            row.can_trade = True
            row.is_active = True
            row.revoked_at = None        # linking again reconnects it
            row.direct_login_enc = await self.keys.seal_with_device(
                user.id, DIRECT_LOGIN, _padded({**stored, "account_number": number}), key, _context(broker, ref))
            linked.append(row)
        await self.session.commit()
        logger.info("direct_login_linked", broker=broker, accounts=len(linked))
        return linked

    async def _seal_pending(self, user_id: int, username: str, detail: dict) -> str:
        data = {**detail, "who": _username_tag(username), "at": int(time.time())}
        return await self.keys.seal(user_id, DIRECT_PENDING, json.dumps(data))

    async def _open_pending(self, user_id: int, username: str, pending: Optional[str]) -> Optional[dict]:
        if not pending:
            return None
        try:
            data = json.loads(await self.keys.unseal(user_id, DIRECT_PENDING, pending))
        except (Crypto.CryptoError, ValueError):
            raise AppError(400, "This sign-in has expired. Start again.", code="DIRECT_PENDING_INVALID") from None
        if data.pop("who", None) != _username_tag(username) or time.time() - data.pop("at", 0) > PENDING_SECONDS:
            raise AppError(400, "This sign-in has expired. Start again.", code="DIRECT_PENDING_INVALID")
        return data

    # ── Opening for one confirmation ────────────────────────────────────────

    async def open_for(self, user_id: int, connections: list[BrokerageConnection], device_key: Optional[str],
                       code: Optional[str]) -> dict[int, DirectSession]:
        """Sign in to each user-present account in a batch. Raises (and closes whatever
        opened) before anything is claimed, so the review can be retried."""
        present = [c for c in connections if BrokerageFactory.get(c.brokerage_slug).USER_PRESENT]
        if not present:
            return {}
        key = _device_key(device_key)
        opened: dict[int, DirectSession] = {}
        try:
            for conn in present:
                broker = conn.brokerage_slug
                if not _enabled(broker):
                    raise AppError(403, f"{BROKERS.get(broker, 'This brokerage')} trading is turned "
                                        "off right now.", code="DIRECT_DISABLED")
                if not conn.direct_login_enc or conn.user_id != user_id:
                    raise AppError(400, "Link this account again to trade in it.", code="DIRECT_NOT_LINKED")
                context = _context(broker, conn.account_id or "")
                try:
                    login = json.loads(await self.keys.unseal_with_device(
                        user_id, DIRECT_LOGIN, conn.direct_login_enc, key, context))
                except Crypto.CryptoError:
                    raise AppError(400, "This phone can't unlock that account. Link it again from this phone.",
                                   code="DEVICE_KEY_INVALID") from None
                try:
                    opened[conn.id] = await DirectSession.open(broker, login, code)
                    if broker == "robinhood":
                        await self._reseal(conn, login, await opened[conn.id].call("session_state"), key, context)
                except DirectError as e:
                    raise _problem(e) from None
                finally:
                    login.clear()
            return opened
        except BaseException:
            await close_all(opened)
            raise

    async def _reseal(self, conn: BrokerageConnection, login: dict, state: Optional[dict], key: bytes,
                      context: str) -> None:
        """Robinhood refreshed the tokens while signing in: keep the new ones, in this account
        and in every other account linked through the same login (they all hold the same
        session, and the old refresh token may no longer work)."""
        old_session = login.get("session")
        if not state or state == old_session:
            return
        conn.direct_login_enc = await self.keys.seal_with_device(
            conn.user_id, DIRECT_LOGIN, _padded({**login, "session": state}), key, context)
        siblings = (await self.session.execute(select(BrokerageConnection).where(
            BrokerageConnection.user_id == conn.user_id, BrokerageConnection.brokerage_slug == conn.brokerage_slug,
            BrokerageConnection.id != conn.id, BrokerageConnection.revoked_at.is_(None),
            BrokerageConnection.direct_login_enc.is_not(None),
        ))).scalars().all()
        for other in siblings:
            other_context = _context(other.brokerage_slug, other.account_id or "")
            try:
                other_login = json.loads(await self.keys.unseal_with_device(
                    other.user_id, DIRECT_LOGIN, other.direct_login_enc, key, other_context))
            except (Crypto.CryptoError, ValueError):
                continue   # linked from another phone, or a different login
            try:
                if other_login.get("session") == old_session:
                    other.direct_login_enc = await self.keys.seal_with_device(
                        other.user_id, DIRECT_LOGIN, _padded({**other_login, "session": state}), key, other_context)
            finally:
                other_login.clear()
        await self.session.commit()


async def close_all(sessions: dict[int, DirectSession]) -> None:
    for s in sessions.values():
        try:
            await s.close()
        except Exception:  # noqa: BLE001
            pass
    sessions.clear()
