"""Run a scheduled job on one worker at a time (MySQL GET_LOCK).

Every API worker runs the scheduler, so without this a job would run once per
worker. The lock is tied to the database connection and released on exit.
On databases without GET_LOCK (SQLite in tests) the job simply runs.
"""
from contextlib import asynccontextmanager

from sqlalchemy import text


@asynccontextmanager
async def single_flight(session, name: str):
    if session.bind.dialect.name != "mysql":
        yield True
        return
    got = (await session.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": f"twintrades:{name}"})).scalar()
    try:
        yield bool(got)
    finally:
        if got:
            await session.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": f"twintrades:{name}"})
