"""Linking a direct (user-present) brokerage login and opening it for one confirmation.

The login (username, password, optional authenticator secret, account number) is sealed
per account with DataKeyService.seal_with_device: a key derived from the user's data key
AND the device key held in their phone's keychain behind Face ID. The server keeps only
that ciphertext and never stores the device key, a broker session or its cookies.
"""
import hashlib
import json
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
from app.services.DataKeyService import DIRECT_LOGIN, DataKeyService, parse_device_key

BROKERS = {"fidelity": "Fidelity"}

CONSENT_TEXT = {
    "fidelity": (
        "Fidelity doesn't offer an official trading API, so Twin Trades connects with your own Fidelity "
        "login through an unofficial interface. Using it may go against Fidelity's terms of use, and "
        "Fidelity could ask you to verify your identity, limit, or lock your account. Your login is "
        "encrypted with a key that only your phone holds; Twin Trades can use it only while you approve "
        "trades with Face ID, and never stores your Fidelity session. Orders are whole shares, placed "
        "only after you review and swipe to approve them. You can disconnect at any time, which deletes "
        "the encrypted login."
    ),
}


def _enabled(broker: str) -> bool:
    return broker == "fidelity" and bool(settings.FIDELITY_DIRECT_ENABLED)


def _problem(e: DirectError) -> AppError:
    if e.kind == "needs_code":
        return AppError(409, e.message, code="DIRECT_CODE_REQUIRED")
    if e.kind == "sign_in_failed":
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

    async def link(self, user, broker: str, *, username: str, password: str, totp_secret: Optional[str],
                   code: Optional[str], device_key: Optional[str], consented: bool, consent_version: str,
                   ip_address: Optional[str], user_agent: Optional[str]) -> list[BrokerageConnection]:
        if broker not in BROKERS:
            raise BadRequestError("Unknown brokerage")
        if not _enabled(broker):
            raise AppError(403, f"{BROKERS[broker]} connections are turned off right now.", code="DIRECT_DISABLED")
        if not consented or consent_version != settings.DIRECT_CONSENT_VERSION:
            raise AppError(400, "Please read and accept the notice first.", code="CONSENT_REQUIRED")
        key = _device_key(device_key)

        login = {"username": username, "password": password, "totp_secret": totp_secret or None}
        session = None
        try:
            session = await DirectSession.open(broker, login, code)
            accounts = await session.call("accounts")
        except DirectError as e:
            raise _problem(e) from None
        finally:
            if session is not None:
                await session.close()
        if not accounts:
            raise BadRequestError(f"No {BROKERS[broker]} brokerage accounts were found to trade in.")

        self.session.add(DirectConsent(user_id=user.id, broker=broker, version=consent_version,
                                       ip_address=(ip_address or "")[:64] or None,
                                       user_agent=(user_agent or "")[:255] or None))
        linked = []
        for account in accounts:
            number = str(account["number"])
            # An opaque, stable id: the full account number is only inside the sealed login.
            ref = hashlib.sha256(f"{user.id}:{broker}:{number}".encode()).hexdigest()[:32]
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
            row.revoked_at = None        # linking again with the login reconnects it
            row.direct_login_enc = await self.keys.seal_with_device(
                user.id, DIRECT_LOGIN, json.dumps({**login, "account_number": number}), key)
            linked.append(row)
        await self.session.commit()
        logger.info("direct_login_linked", broker=broker, accounts=len(linked))
        return linked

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
                if not _enabled(conn.brokerage_slug):
                    raise AppError(403, f"{BROKERS.get(conn.brokerage_slug, 'This brokerage')} trading is turned "
                                        "off right now.", code="DIRECT_DISABLED")
                if not conn.direct_login_enc or conn.user_id != user_id:
                    raise AppError(400, "Link this account again to trade in it.", code="DIRECT_NOT_LINKED")
                try:
                    login = json.loads(await self.keys.unseal_with_device(
                        user_id, DIRECT_LOGIN, conn.direct_login_enc, key))
                except Crypto.CryptoError:
                    raise AppError(400, "This phone can't unlock that account. Link it again from this phone.",
                                   code="DEVICE_KEY_INVALID") from None
                try:
                    opened[conn.id] = await DirectSession.open(conn.brokerage_slug, login, code)
                except DirectError as e:
                    raise _problem(e) from None
                finally:
                    login.clear()
            return opened
        except BaseException:
            await close_all(opened)
            raise


async def close_all(sessions: dict[int, DirectSession]) -> None:
    for s in sessions.values():
        try:
            await s.close()
        except Exception:  # noqa: BLE001
            pass
    sessions.clear()
