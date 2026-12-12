"""Users can give their linked accounts a nickname, shown wherever the account is named."""
from tests.helpers import auth_headers
from tests.integration.test_copies_per_account import _start
from tests.integration.test_trade_safety import _confirm, _connection, _portfolio, _user


async def test_rename_shows_everywhere_and_clears(client, session):
    user = await _user(session)
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    conn = await _connection(session, user, account="roth-ira")
    headers = await auth_headers(session, user)
    pid, cid = portfolio.id, conn.id

    r = await client.patch(f"/brokerages/connections/{cid}", json={"nickname": "  My   Roth IRA "}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["nickname"] == "My Roth IRA"          # trimmed, spaces collapsed

    listed = await client.get("/brokerages/connections", headers=headers)
    assert [c["nickname"] for c in listed.json() if c["id"] == cid] == ["My Roth IRA"]

    preview = await _start(client, headers, pid, cid)
    body = preview.json()
    assert {o["account_label"] for o in body["orders"]} == {"My Roth IRA"}
    assert all(o["brokerage_slug"] for o in body["orders"])
    assert (await _confirm(client, headers, body["batch_token"])).status_code == 200

    copies = (await client.get(f"/portfolios/{pid}", headers=headers)).json()["my_copies"]
    assert copies[0]["account_label"] == "My Roth IRA" and copies[0]["brokerage_slug"]

    # Blank clears it: the broker's own name shows again.
    r = await client.patch(f"/brokerages/connections/{cid}", json={"nickname": "   "}, headers=headers)
    assert r.status_code == 200 and r.json()["nickname"] is None
    copies = (await client.get(f"/portfolios/{pid}", headers=headers)).json()["my_copies"]
    assert copies[0]["account_label"] != "My Roth IRA"


async def test_rename_rules(client, session):
    user = await _user(session)
    other = await _user(session)
    mine = await _connection(session, user, account="a")
    theirs = await _connection(session, other, account="b")
    headers = await auth_headers(session, user)

    too_long = await client.patch(f"/brokerages/connections/{mine.id}", json={"nickname": "x" * 41}, headers=headers)
    assert too_long.status_code == 422
    extra = await client.patch(f"/brokerages/connections/{mine.id}", json={"nickname": "a", "account_id": "z"},
                               headers=headers)
    assert extra.status_code == 422
    # Names are unique among the user's accounts (case ignored), so a review never shows two alike.
    second = await _connection(session, user, account="c")
    assert (await client.patch(f"/brokerages/connections/{mine.id}", json={"nickname": "IRA"},
                               headers=headers)).status_code == 200
    taken = await client.patch(f"/brokerages/connections/{second.id}", json={"nickname": "ira"}, headers=headers)
    assert taken.status_code == 409 and taken.json().get("code") == "NICKNAME_TAKEN", taken.text
    # Renaming an account to its own name is fine.
    assert (await client.patch(f"/brokerages/connections/{mine.id}", json={"nickname": "IRA"},
                               headers=headers)).status_code == 200
    # Someone else's account looks like a missing one.
    assert (await client.patch(f"/brokerages/connections/{theirs.id}", json={"nickname": "mine now"},
                               headers=headers)).status_code == 404
    assert (await client.patch("/brokerages/connections/999999", json={"nickname": "x"},
                               headers=headers)).status_code == 404
