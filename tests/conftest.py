"""Offline defaults. Integration tests opt into real services but still stub DNS."""

import datetime
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import HttpUrl

from application import app as fastapi_app
from config import settings
from schemas import (
    AccessTokenResponse,
    TaskCreate,
    TaskResponse,
    TaskUpdate,
    User,
    UserLoginBody,
    UserMe,
    UserRegisterBody,
    UserRegisterResponse,
)
from services.database import engine
from services.rabbitmq import queue_depth
from services.redis_service import close_redis


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch):
    monkeypatch.setattr(settings, "allowed_domains", [])
    monkeypatch.setattr(settings, "allowed_ports", [80, 443])

    async def lookup(host, kind, **kwargs):
        return [SimpleNamespace(address="93.184.216.34")] if kind == "A" else []

    mock = AsyncMock(side_effect=lookup)
    monkeypatch.setattr("dns.asyncresolver.resolve", mock)
    return mock


@pytest.fixture(autouse=True)
async def services(request, monkeypatch):
    if request.node.get_closest_marker("integration"):
        yield
        await queue_depth.close()
        await engine.dispose()
        await close_redis()
    else:
        monkeypatch.setattr(
            "middleware.rate_limit.check_rate_limit",
            AsyncMock(return_value=(True, 1, 1234567)),
        )
        monkeypatch.setattr(
            "api.v1.metrics.queue_depth.read", AsyncMock(return_value=4)
        )
        monkeypatch.setattr("api.v1.metrics.backlog", AsyncMock(return_value=0))
        yield


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def valid_username() -> str:
    """Fixture for a valid username."""
    return "testuser"


@pytest.fixture
def valid_password() -> str:
    """Fixture for a valid password."""
    return "securepassword123"


@pytest.fixture
def valid_password_hash(valid_password: str) -> str:
    """Fixture for a valid SHA256 password hash (64 hex characters)."""
    return hashlib.sha256(valid_password.encode()).hexdigest()


@pytest.fixture
def invalid_password_hash() -> str:
    """Fixture for an invalid password hash (wrong length)."""
    return "abc"  # Too short, must be 64 chars


@pytest.fixture
def register_body(valid_username: str, valid_password_hash: str) -> UserRegisterBody:
    """Fixture for a valid registration request body."""
    return UserRegisterBody(username=valid_username, password_hash=valid_password_hash)


@pytest.fixture
def login_body(valid_username: str, valid_password_hash: str) -> UserLoginBody:
    """Fixture for a valid login request body."""
    return UserLoginBody(username=valid_username, password_hash=valid_password_hash)


@pytest.fixture
def mock_user_response() -> UserRegisterResponse:
    """Fixture for a mocked user registration response."""
    return UserRegisterResponse(user_id=1, username="testuser")


@pytest.fixture
def mock_token_response() -> AccessTokenResponse:
    """Fixture for a mocked token response."""
    return AccessTokenResponse(
        access_token="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.test", token_type="Bearer"
    )


@pytest.fixture
def task_create_body() -> TaskCreate:
    """Fixture for a valid task creation payload."""
    return TaskCreate(
        url=HttpUrl("https://example.com"),
        method="GET",
        headers={"Accept": "application/json"},
        body="body payload",
        max_attempts=5,
    )


@pytest.fixture
def task_update_body() -> TaskUpdate:
    """Fixture for a valid task update payload."""
    return TaskUpdate(
        url=HttpUrl("https://example.com/updated"),
        method="POST",
        headers={"Accept": "application/json"},
        body="updated payload",
    )


@pytest.fixture
def mock_task_response() -> TaskResponse:
    """Fixture for a mocked task response."""
    return TaskResponse(
        id=uuid4(),
        url=HttpUrl("https://example.com"),
        method="GET",
        headers={"Accept": "application/json"},
        body="body payload",
        status="pending",
        attempt_count=0,
        max_attempts=5,
        result=None,
        created_at=datetime.datetime.now(datetime.UTC),
        updated_at=None,
    )


@pytest.fixture
def mock_task_response_list(mock_task_response: TaskResponse) -> list[TaskResponse]:
    """Fixture for a list of mocked tasks."""
    return [mock_task_response]


@pytest.fixture
def mock_metrics():
    """Mock the metrics module."""
    mock_obj = MagicMock()
    mock_obj.labels.return_value.inc = MagicMock()
    with patch("api.v1.auth.auth_attempts_total", mock_obj):
        yield mock_obj


@pytest.fixture
def app() -> FastAPI:
    """Provide FastAPI app instance."""
    return fastapi_app


@pytest.fixture
def valid_token() -> str:
    """Fixture for a valid UUID token for authorization."""
    return str(uuid4())


@pytest.fixture
def mock_user(valid_username: str) -> User:
    """Fixture for a mocked user object."""
    return User(id=1, username=valid_username, privileges=0)


@pytest.fixture
def mock_user_me(valid_username: str) -> UserMe:
    """Fixture for a mocked UserMe response."""
    return UserMe(
        username=valid_username,
        valid_until=datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=7),
    )
