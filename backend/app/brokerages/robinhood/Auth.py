"""Robinhood sign-in, step by step (ported from JonathanEDressel/TwinTrades RobinhoodAuth).

robin_stocks' own login() asks for codes with input(), blocks while waiting for app
approval and pickles the session to disk, none of which works on a server. This runs the
same requests one step at a time so the app can ask the user for each code.

Unlike the desktop app, nothing is kept in memory between steps: each step returns the
non-secret challenge state (device token, workflow and challenge ids), which the API seals
and hands back to the phone, so the next step can land on any worker. Only runs inside a
DirectSession child process (app/direct/Session.py), which can reach robinhood.com only.

What Twin Trades keeps afterwards is the session (access and refresh tokens), never the
password.
"""
import time
from typing import Optional

import requests

API = "https://api.robinhood.com"
CLIENT_ID = "c82SH0WZOsabOXGP2sxqcj34FxkvfnWRZBKlBjFS"   # robin_stocks' public client id
HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=1",
    "X-Robinhood-API-Version": "1.431.4",
    "User-Agent": "Trader",
}
TOKEN_LIFETIME = 86400
TIMEOUT = 20


class AuthError(Exception):
    """kind: sign_in_failed | unavailable | relink."""

    def __init__(self, kind: str):
        self.kind = kind
        super().__init__(kind)


def new_http() -> requests.Session:
    http = requests.Session()
    http.headers.update(HEADERS)
    return http


def new_device_token() -> str:
    from robin_stocks.robinhood.authentication import generate_device_token
    return generate_device_token()


def _json(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _token_payload(username: str, password: str, device_token: str, mfa_code: Optional[str]) -> dict:
    payload = {
        "client_id": CLIENT_ID, "expires_in": TOKEN_LIFETIME, "grant_type": "password", "password": password,
        "scope": "internal", "username": username, "device_token": device_token, "try_passkeys": False,
        "token_request_path": "/login", "create_read_only_secondary_token": True,
    }
    if mfa_code:
        payload["mfa_code"] = mfa_code
    return payload


def _session_from(data: dict, device_token: str) -> dict:
    return {
        "access_token": data["access_token"], "refresh_token": data.get("refresh_token"),
        "token_type": data.get("token_type") or "Bearer", "device_token": device_token,
        "expires_at": int(time.time()) + int(data.get("expires_in") or TOKEN_LIFETIME),
    }


def _attempt(http, username: str, password: str, state: dict, mfa_code: Optional[str]) -> dict:
    try:
        data = _json(http.post(f"{API}/oauth2/token/", timeout=TIMEOUT,
                               data=_token_payload(username, password, state["device_token"], mfa_code)))
    except requests.RequestException:
        raise AuthError("unavailable") from None

    if data.get("access_token"):
        return {"status": "connected", "session": _session_from(data, state["device_token"])}
    if data.get("mfa_required"):
        return {"status": "needs_code", "state": {**state, "stage": "mfa", "kind": "app"}}
    workflow = (data.get("verification_workflow") or {}).get("id")
    if workflow:
        return _start_workflow(http, state, workflow)
    raise AuthError("sign_in_failed")


def _start_workflow(http, state: dict, workflow_id: str) -> dict:
    try:
        machine = _json(http.post(f"{API}/pathfinder/user_machine/", timeout=TIMEOUT, json={
            "device_id": state["device_token"], "flow": "suv", "input": {"workflow_id": workflow_id}}))
        machine_id = machine.get("id")
        if not machine_id:
            raise AuthError("unavailable")
        # The challenge can take a few seconds to appear.
        for _ in range(6):
            view = _json(http.get(f"{API}/pathfinder/inquiries/{machine_id}/user_view/", timeout=TIMEOUT))
            challenge = (view.get("context") or {}).get("sheriff_challenge") or {}
            if challenge.get("id"):
                step = {**state, "machine_id": machine_id, "challenge_id": challenge["id"]}
                if challenge.get("type") == "prompt":
                    return {"status": "needs_approval", "state": {**step, "stage": "prompt", "kind": "prompt"}}
                kind = "sms" if challenge.get("type") == "sms" else "email"
                return {"status": "needs_code", "state": {**step, "stage": "challenge", "kind": kind}}
            time.sleep(2)
    except requests.RequestException:
        raise AuthError("unavailable") from None
    raise AuthError("unavailable")


def _finish_workflow(http, username: str, password: str, state: dict) -> dict:
    url = f"{API}/pathfinder/inquiries/{state['machine_id']}/user_view/"
    try:
        for _ in range(10):
            data = _json(http.post(url, timeout=TIMEOUT, json={"sequence": 0, "user_input": {"status": "continue"}}))
            result = (data.get("type_context") or {}).get("result")
            status = (data.get("verification_workflow") or {}).get("workflow_status")
            if "workflow_status_approved" in (result, status):
                return _attempt(http, username, password, state, mfa_code=None)
            time.sleep(2)
    except requests.RequestException:
        raise AuthError("unavailable") from None
    # Approved on the phone but the workflow hasn't caught up: let the user try again.
    return {"status": "needs_approval", "state": state}


def start(http, username: str, password: str, device_token: Optional[str] = None) -> dict:
    """First step. {'status': 'connected', 'session'} or a step that needs the user:
    {'status': 'needs_code' | 'needs_approval', 'state': {...}}."""
    return _attempt(http, username, password, {"device_token": device_token or new_device_token()}, mfa_code=None)


def resume(http, username: str, password: str, state: dict, code: Optional[str]) -> dict:
    """The next step, from the state an earlier step returned."""
    stage, code = state.get("stage"), (code or "").strip()
    if not state.get("device_token") or stage not in ("mfa", "challenge", "prompt"):
        return start(http, username, password)
    try:
        if stage == "mfa":
            if not code:
                return {"status": "needs_code", "state": state}
            return _attempt(http, username, password, state, mfa_code=code)
        if stage == "challenge":
            if not code:
                return {"status": "needs_code", "state": state}
            answer = _json(http.post(f"{API}/challenge/{state['challenge_id']}/respond/", timeout=TIMEOUT,
                                     data={"response": code}))
            if answer.get("status") != "validated":
                return {"status": "needs_code", "state": state, "wrong_code": True}
            return _finish_workflow(http, username, password, state)
        prompt = _json(http.get(f"{API}/push/{state['challenge_id']}/get_prompts_status/", timeout=TIMEOUT))
        if prompt.get("challenge_status") != "validated":
            return {"status": "needs_approval", "state": state}
        return _finish_workflow(http, username, password, state)
    except requests.RequestException:
        raise AuthError("unavailable") from None


def refresh(http, session: dict) -> Optional[dict]:
    """A new session from the refresh token, or None if Robinhood wants a full sign-in."""
    if not session or not session.get("refresh_token"):
        return None
    try:
        data = _json(http.post(f"{API}/oauth2/token/", timeout=TIMEOUT, data={
            "client_id": CLIENT_ID, "expires_in": TOKEN_LIFETIME, "grant_type": "refresh_token",
            "refresh_token": session["refresh_token"], "scope": "internal",
            "device_token": session.get("device_token", ""),
        }))
    except requests.RequestException:
        raise AuthError("unavailable") from None
    if not data.get("access_token"):
        return None
    return _session_from(data, session.get("device_token", ""))
