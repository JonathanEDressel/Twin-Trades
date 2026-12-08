"""Run a scheduled job on one worker at a time (MySQL GET_LOCK).

Every API worker runs the scheduler, so without this a job would run once per
worker. MySQL ties the lock to the connection that took it, so the lock gets a
dedicated connection held for the whole job: the job's own session can commit
(and hand its connection back to the pool) as often as it likes.
On databases without GET_LOCK (SQLite in tests) the job simply runs.
"""
from contextlib import asynccontextmanager

from sqlalchemy import text


@asynccontextmanager
async def single_flight(session, name: str):
    engine = session.bind
    if engine.dialect.name != "mysql":
        yield True
        return
    lock_name = f"twintrades:{name}"
    async with engine.connect() as conn:
        got = (await conn.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": lock_name})).scalar()
        try:
            yield bool(got)
        finally:
            if got:
                await conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
