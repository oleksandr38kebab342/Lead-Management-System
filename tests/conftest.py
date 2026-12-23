"""Shared test fixtures — async DB session with SQLite, test client, test user."""

import asyncio
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.rate_limiter import RateLimiter, set_rate_limiter
from app.core.security import hash_password
from app.models import AIEvaluation, AuditLog, Lead, LeadActivity, Sale, User  # noqa
from app.models.base import Base

# ── In-memory SQLite for tests ────────────────────────────────────
TEST_DB_URL = "sqlite+aiosqlite:///:memory:"

engine = create_async_engine(TEST_DB_URL, echo=False)
TestSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
def fresh_rate_limiter():
    """Each test gets empty in-memory counters and never touches a real Redis."""
    set_rate_limiter(RateLimiter(None))
    yield
    set_rate_limiter(None)


@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    """Create all tables before each test, drop after."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with TestSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        name="Test Manager",
        email="manager@test.com",
        hashed_password=hash_password("password123"),
        role="manager",
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def test_admin(db_session: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        name="Test Admin",
        email="admin@test.com",
        hashed_password=hash_password("adminpass"),
        role="admin",
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, test_user: User) -> AsyncGenerator[AsyncClient, None]:
    """HTTP test client with auth (manager role) and injected DB session."""
    from app.core.database import get_db
    from app.core.security import create_access_token
    from app.main import app

    # Override DB dependency
    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db

    token = create_access_token({"sub": str(test_user.id), "role": test_user.role})

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_client(
    db_session: AsyncSession, test_admin: User
) -> AsyncGenerator[AsyncClient, None]:
    """HTTP test client with admin role auth and injected DB session."""
    from app.core.database import get_db
    from app.core.security import create_access_token
    from app.main import app

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db

    token = create_access_token({"sub": str(test_admin.id), "role": test_admin.role})

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def sales_user(db_session: AsyncSession) -> User:
    user = User(
        id=uuid.uuid4(),
        name="Test Sales",
        email="sales@test.com",
        hashed_password=hash_password("salespass"),
        role="sales",
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def sales_client(
    db_session: AsyncSession, sales_user: User
) -> AsyncGenerator[AsyncClient, None]:
    """HTTP test client with sales role auth and injected DB session."""
    from app.core.database import get_db
    from app.core.security import create_access_token
    from app.main import app

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db

    token = create_access_token({"sub": str(sales_user.id), "role": sales_user.role})

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as ac:
        yield ac

    app.dependency_overrides.clear()
