"""A stand-in for the Fidelity connector, for tests of the direct, user-present flow.
State is per username on the class, so in-process tests can inspect it."""
from app.direct.Session import DirectError


class FakeDirectConnector:
    accounts_by_user: dict = {}
    holdings: dict = {}            # (username, account) -> {ticker: quantity}
    cash: dict = {}                # (username, account) -> str
    placed: list = []
    statuses: dict = {}            # broker_order_id -> status
    open_sessions: int = 0
    signins: list = []

    def __init__(self, login: dict):
        self.login = dict(login)
        self.account = login.get("account_number")
        self.signed_in = False

    @classmethod
    def reset(cls):
        cls.accounts_by_user, cls.holdings, cls.cash = {}, {}, {}
        cls.placed, cls.statuses, cls.signins = [], {}, []
        cls.open_sessions = 0

    def sign_in(self, code=None):
        user = self.login.get("username")
        if self.login.get("password") != "right-password":
            raise DirectError("sign_in_failed")
        if user.startswith("code-") and not (self.login.get("totp_secret") or code):
            raise DirectError("needs_code")
        self.signed_in = True
        FakeDirectConnector.signins.append(user)
        FakeDirectConnector.open_sessions += 1

    def close(self):
        if self.signed_in:
            FakeDirectConnector.open_sessions -= 1
            self.signed_in = False

    def accounts(self):
        user = self.login["username"]
        if user == "net-probe":
            import socket
            try:
                socket.getaddrinfo("example.com", 443)
                reached = "example.com"
            except OSError:
                reached = "blocked"
            return [{"number": "Z12345678", "name": reached, "retirement": False}]
        return self.accounts_by_user.get(user, [{"number": "X98765432", "name": "Individual", "retirement": False}])

    def positions(self):
        held = self.holdings.get((self.login["username"], self.account), {})
        return [{"ticker": t, "quantity": str(q), "price": "100"} for t, q in held.items()]

    def buying_power(self):
        return self.cash.get((self.login["username"], self.account), "100000")

    def place(self, ticker, action, units):
        order_id = f"F-{len(self.placed) + 1}"
        FakeDirectConnector.placed.append({"account": self.account, "ticker": ticker, "action": action,
                                           "units": units, "id": order_id})
        FakeDirectConnector.statuses[order_id] = "filled"
        return {"broker_order_id": order_id, "status": "submitted"}

    def order_status(self, broker_order_id):
        status = self.statuses.get(broker_order_id)
        if status is None:
            return None
        units = next((p["units"] for p in self.placed if p["id"] == broker_order_id), None)
        return {"status": status, "filled_units": units, "filled_price": "100"}


class FakeRobinhoodConnector:
    """Robinhood's shape: linking signs in step by step and keeps tokens, never the password;
    trading signs in with the stored tokens and may refresh them."""
    placed: list = []
    refreshed: int = 0
    approved: bool = False

    def __init__(self, login: dict):
        self.login = dict(login)
        self.session = login.get("session")
        self.changed = False

    @classmethod
    def reset(cls):
        cls.placed, cls.refreshed, cls.approved = [], 0, False

    def sign_in(self, code=None):
        if self.session:
            if self.session["refresh_token"] == "dead":
                raise DirectError("relink")
            if self.session["access_token"] == "expired":
                FakeRobinhoodConnector.refreshed += 1
                self.session = {**self.session, "access_token": "fresh", "refresh_token": "r2"}
                self.changed = True
            return
        user, state = self.login.get("username", ""), self.login.get("state")
        if self.login.get("password") != "right-password":
            raise DirectError("sign_in_failed")
        step = {"device_token": "D1", "machine_id": "M1", "challenge_id": "C1"}
        if user.startswith("sms-"):
            if not state:
                raise DirectError("needs_code", detail={**step, "stage": "challenge", "kind": "sms"})
            if state.get("challenge_id") != "C1" or code != "111111":
                raise DirectError("needs_code", detail=state)
        if user.startswith("prompt-"):
            if not state or not FakeRobinhoodConnector.approved:
                raise DirectError("needs_approval", detail={**step, "stage": "prompt", "kind": "prompt"})
        self.session = {"access_token": "a1", "refresh_token": "r1", "token_type": "Bearer",
                        "device_token": "D1", "expires_at": 9999999999}
        self.changed = True

    def close(self):
        self.session = None

    def session_state(self):
        return dict(self.session) if self.changed and self.session else None

    def accounts(self):
        return [{"number": "5RH123456", "name": "Individual", "retirement": False}]

    def positions(self):
        return []

    def buying_power(self):
        return "100000"

    def place(self, ticker, action, units=None, notional=None):
        order_id = f"R-{len(self.placed) + 1}"
        FakeRobinhoodConnector.placed.append({"ticker": ticker, "action": action, "units": units,
                                              "notional": notional, "id": order_id,
                                              "account": self.login.get("account_number"),
                                              "token": self.session["access_token"]})
        return {"broker_order_id": order_id, "status": "submitted"}

    def order_status(self, broker_order_id):
        placed = next((p for p in self.placed if p["id"] == broker_order_id), None)
        if placed is None:
            return None
        units = placed["units"] or "1.5"
        return {"status": "filled", "filled_units": units, "filled_price": "100"}
