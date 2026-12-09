"""Direct broker sessions that only exist while the user is present (plan 4.2).

Robinhood and Fidelity have no official trading API for apps like this, so orders go
through unofficial clients (robin_stocks, fidelity-trader-api) with the user's own login.
What signs in (Fidelity's login, Robinhood's session tokens) is sealed with a key that
also needs the user's phone (DataKeyService.seal_with_device), so the server can only
open it while the user is confirming a batch with Face ID.

Each session runs in its own short-lived child process:
  * it gets the decrypted login and nothing else: no database, no app settings, no keys;
    Robinhood's linking steps run here too, so a password never reaches a broker from
    the API process;
  * it can only resolve the broker's own hosts (everything else fails to connect);
  * it signs in once, answers a fixed set of calls over a pipe, and exits when closed,
    after SESSION_SECONDS, or when killed after a call runs too long;
  * broker cookies stay in that process and die with it. Nothing is stored.
"""
import asyncio
import importlib
import multiprocessing as mp
import os
from typing import Any, Optional

CALL_TIMEOUT_SECONDS = 90
SESSION_SECONDS = 600
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024

# broker -> (module, class, hosts it may reach). Only these are ever started.
CONNECTORS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "fidelity": ("app.brokerages.fidelity.Connector", "FidelityConnector", ("fidelity.com",)),
    "robinhood": ("app.brokerages.robinhood.Connector", "RobinhoodConnector", ("robinhood.com",)),
}
# The only calls a session answers. session_state returns what must be sealed again
# after signing in (Robinhood's refreshed tokens); None when nothing changed.
OPERATIONS = frozenset({"accounts", "positions", "buying_power", "place", "order_status", "session_state"})


class DirectError(Exception):
    """A problem a user can act on. `kind`: needs_code | needs_approval | sign_in_failed |
    relink | broker_error | unavailable. The message never carries broker text, which may
    hold personal data. `detail` is a small dict of non-secret step data (which kind of
    code, the broker's challenge ids) for multi-step sign-ins."""

    MESSAGES = {
        "needs_code": "Enter the code from your authenticator app or text message.",
        "needs_approval": "Approve this sign-in in the brokerage's app, then continue.",
        "relink": "Your brokerage sign-in has ended. Link the account again.",
        "sign_in_failed": "The brokerage didn't accept the sign-in. Check your details and try again.",
        "broker_error": "The brokerage didn't accept the request.",
        "unavailable": "The brokerage connection isn't available right now.",
    }

    def __init__(self, kind: str, message: Optional[str] = None, detail: Optional[dict] = None):
        self.kind = kind if kind in self.MESSAGES else "broker_error"
        self.message = message or self.MESSAGES[self.kind]
        self.detail = _clean_detail(detail)
        super().__init__(self.message)


def _clean_detail(detail) -> Optional[dict]:
    """Only short strings under known keys cross the pipe."""
    if not isinstance(detail, dict):
        return None
    allowed = ("kind", "stage", "machine_id", "challenge_id", "device_token")
    out = {k: str(detail[k])[:200] for k in allowed if detail.get(k) not in (None, "")}
    return out or None


def _isolated() -> bool:
    # Tests can run connectors in-process.
    return os.environ.get("DIRECT_ISOLATE", "1") != "0"


def _restrict_hosts(allowed: tuple[str, ...]) -> None:
    """Every outbound connection resolves its host through getaddrinfo (requests, httpx
    and socket.create_connection all do); refuse any host but the broker's own."""
    import socket

    real = socket.getaddrinfo

    def guarded(host, *args, **kwargs):
        name = (host.decode() if isinstance(host, bytes) else str(host or "")).lower().rstrip(".")
        if not any(name == d or name.endswith("." + d) for d in allowed):
            raise OSError("connection to this host is not allowed")
        return real(host, *args, **kwargs)

    socket.getaddrinfo = guarded


def _limit_resources() -> None:
    try:
        import resource  # POSIX only
    except ImportError:
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))


def _connector(target: tuple[str, str], login: dict):
    module, cls = target
    return getattr(importlib.import_module(module), cls)(login)


def _error_reply(exc: Exception) -> tuple:
    if isinstance(exc, DirectError):
        return ("error", exc.kind, exc.detail)
    return ("error", "broker_error", None)


def _serve(conn, target: tuple[str, str], allowed: tuple[str, ...], login: dict, code: Optional[str]) -> None:
    """The child: sign in, then answer calls until told to close."""
    connector = None
    try:
        _restrict_hosts(allowed)
        _limit_resources()
        connector = _connector(target, login)
        login.clear()
        connector.sign_in(code)
        conn.send(("ok", None))
        while conn.poll(SESSION_SECONDS):
            message = conn.recv()
            if not message or message[0] == "close":
                break
            _, op, kwargs = message
            if op not in OPERATIONS:
                conn.send(("error", "broker_error", None))
                continue
            try:
                conn.send(("ok", getattr(connector, op)(**kwargs)))
            except Exception as exc:  # noqa: BLE001 - reported by kind only
                conn.send(_error_reply(exc))
    except Exception as exc:  # noqa: BLE001
        try:
            # A connector maps the broker's refusals to DirectError; anything else is a fault
            # here (or at the broker), not a wrong password.
            conn.send(_error_reply(exc) if isinstance(exc, DirectError) else ("error", "unavailable", None))
        except Exception:  # noqa: BLE001 - parent already gone
            pass
    finally:
        if connector is not None:
            try:
                connector.close()
            except Exception:  # noqa: BLE001
                pass
        conn.close()


class DirectSession:
    """The parent's handle on one signed-in session. Use `open`, then `call`, and always
    `close` (OrderGateway and DirectLoginService do so in `finally`)."""

    def __init__(self, broker: str):
        self.broker = broker
        self._process = None
        self._conn = None
        self._local = None          # in-process connector (tests)
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, broker: str, login: dict, code: Optional[str] = None) -> "DirectSession":
        if broker not in CONNECTORS:
            raise DirectError("unavailable")
        module, klass, hosts = CONNECTORS[broker]
        session = cls(broker)
        if not _isolated():
            session._local = _connector((module, klass), dict(login))
            try:
                await asyncio.to_thread(session._local.sign_in, code)
            except DirectError:
                raise
            except Exception:
                raise DirectError("unavailable") from None
            return session

        ctx = mp.get_context("spawn")   # no inherited sockets, threads or DB connections
        parent, child = ctx.Pipe(duplex=True)
        process = ctx.Process(target=_serve, args=(child, (module, klass), hosts, dict(login), code), daemon=True)
        process.start()
        child.close()
        session._process, session._conn = process, parent
        await session._reply()          # the sign-in result
        return session

    async def _reply(self) -> Any:
        conn = self._conn
        ready = await asyncio.to_thread(conn.poll, CALL_TIMEOUT_SECONDS)
        if not ready:
            self._kill()
            raise DirectError("unavailable")
        try:
            reply = await asyncio.to_thread(conn.recv)
        except (EOFError, OSError):
            self._kill()
            raise DirectError("unavailable") from None
        if reply[0] == "ok":
            return reply[1]
        kind, detail = reply[1], (reply[2] if len(reply) > 2 else None)
        if kind in ("needs_code", "needs_approval", "sign_in_failed", "relink"):
            self._kill()
        raise DirectError(kind, detail=detail)

    async def call(self, op: str, **kwargs) -> Any:
        if op not in OPERATIONS:
            raise ValueError(f"unknown operation {op!r}")
        async with self._lock:
            if self._local is not None:
                try:
                    return await asyncio.to_thread(getattr(self._local, op), **kwargs)
                except DirectError:
                    raise
                except Exception:
                    raise DirectError("broker_error") from None
            if self._conn is None:
                raise DirectError("unavailable")
            try:
                self._conn.send(("call", op, kwargs))
            except (BrokenPipeError, OSError):
                self._kill()
                raise DirectError("unavailable") from None
            return await self._reply()

    async def close(self) -> None:
        if self._local is not None:
            try:
                await asyncio.to_thread(self._local.close)
            finally:
                self._local = None
            return
        if self._conn is not None:
            try:
                self._conn.send(("close",))
            except (BrokenPipeError, OSError):
                pass
        process = self._process
        if process is not None:
            await asyncio.to_thread(process.join, 5)
        self._kill()

    def _kill(self) -> None:
        if self._process is not None and self._process.is_alive():
            self._process.kill()
            self._process.join(1)
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        self._process, self._conn = None, None
