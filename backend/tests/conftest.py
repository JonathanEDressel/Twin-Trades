import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.Server import create_app
from app.helper.Database import get_session
from app.models.Base import Base
from app.middleware.RateLimiters import limiter

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture(scope="session")
async def engine():
    eng = create_async_engine(TEST_DB_URL, echo=False)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session(engine):
    TestSession = async_sessionmaker(engine, expire_on_commit=False)
    async with TestSession() as s:
        yield s
        await s.rollback()


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    """Each test starts with empty rate-limit counters (they are per-process)."""
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture(autouse=True)
def _no_login_throttle(monkeypatch):
    """The account-wide sign-in brake sleeps; tests that check it patch it back in."""
    from app.services import AuthService as auth_module
    monkeypatch.setattr(auth_module, "THROTTLE_STEP_SECONDS", 0.0)
    monkeypatch.setattr(auth_module, "THROTTLE_MAX_SECONDS", 0.0)


@pytest_asyncio.fixture
async def client(session: AsyncSession):
    app = create_app()

    async def _override_get_session():
        yield session

    app.dependency_overrides[get_session] = _override_get_session

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
