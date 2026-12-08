"""Append-only, hash-chained brokerage audit log (LEGAL.md 3: every execution
is logged with the user's confirmed_at).

entry_hash = SHA-256(prev_hash + canonical JSON of the row's fields), so
changing or removing any row breaks every hash after it. `verify_chain`
re-computes the chain and reports the first broken row.
"""
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.OrderModel import BrokerageAuditLog

GENESIS = "0" * 64
_FIELDS = (
    "user_id", "batch_id", "batch_order_id", "brokerage_connection_id", "confirmed_at",
    "event", "ticker", "action", "amount", "broker_order_id", "detail", "created_at",
)


def _canonical(fields: dict) -> str:
    def norm(value):
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return value
    return json.dumps({k: norm(fields.get(k)) for k in _FIELDS}, sort_keys=True, separators=(",", ":"))


def compute_hash(prev_hash: str, fields: dict) -> str:
    return hashlib.sha256((prev_hash + _canonical(fields)).encode()).hexdigest()


async def append(session: AsyncSession, **fields) -> BrokerageAuditLog:
    """Add one entry. Locks the current last entry so concurrent writers chain
    one after the other instead of forking."""
    last = (await session.execute(
        select(BrokerageAuditLog.entry_hash).order_by(BrokerageAuditLog.id.desc()).limit(1).with_for_update()
    )).scalar_one_or_none()
    prev_hash = last or GENESIS
    # Microsecond precision is kept by MySQL only with DATETIME(6); store whole
    # seconds so the hash recomputes identically after a round trip.
    fields["created_at"] = datetime.now(timezone.utc).replace(microsecond=0)
    if fields.get("confirmed_at") is not None:
        fields["confirmed_at"] = fields["confirmed_at"].replace(microsecond=0)
    if fields.get("detail"):
        fields["detail"] = str(fields["detail"])[:255]
    entry = BrokerageAuditLog(**fields, prev_hash=prev_hash, entry_hash=compute_hash(prev_hash, fields))
    session.add(entry)
    await session.flush()
    return entry


async def verify_chain(session: AsyncSession) -> int | None:
    """Return the id of the first entry that doesn't match, or None if intact."""
    prev = GENESIS
    rows = (await session.execute(select(BrokerageAuditLog).order_by(BrokerageAuditLog.id))).scalars()
    for row in rows:
        fields = {k: getattr(row, k) for k in _FIELDS}
        if row.prev_hash != prev or compute_hash(prev, fields) != row.entry_hash:
            return row.id
        prev = row.entry_hash
    return None
