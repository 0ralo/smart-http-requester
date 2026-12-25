"""Offline checks for rate limiting, startup, shutdown and degraded metrics."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

import application
from config import settings
from services import database, redis_service


async def test_rate_limit_reuses_script_reports_429_and_resets_on_close(
    client, monkeypatch
):
    # Stub only the Redis boundary. Keep the middleware and result conversion real.
    script = AsyncMock(side_effect=[[1, 1, 120], [0, 2, 120]])
    first = Mock(aclose=AsyncMock())
    first.register_script.return_value = script
    second = Mock(aclose=AsyncMock())
    create = Mock(side_effect=[first, second])
    monkeypatch.setattr(redis_service, "_redis_client", None)
    monkeypatch.setattr(redis_service, "script", None)
    monkeypatch.setattr(redis_service, "redis", SimpleNamespace(Redis=create))
    monkeypatch.setattr(redis_service, "time", SimpleNamespace(time=lambda: 91.5))
    monkeypatch.setattr(settings, "rate_limit", 2)
    monkeypatch.setattr(
        "middleware.rate_limit.check_rate_limit", redis_service.check_rate_limit
    )

    accepted = await client.get("/v1/metrics")
    denied = await client.get("/v1/metrics")
    assert accepted.status_code == 200
    assert accepted.headers["X-RateLimit-Remaining"] == "1"
    assert denied.status_code == 429
    assert denied.headers["X-RateLimit-Remaining"] == "0"
    assert denied.headers["X-RateLimit-Reset"] == "00:02:00"
    create.assert_called_once()
    first.register_script.assert_called_once()
    assert (
        script.await_args_list
        == [call(keys=["rate_limit:127.0.0.1"], args=[2, 60, 91])] * 2
    )

    await redis_service.close_redis()
    await redis_service.close_redis()
    first.aclose.assert_awaited_once()
    assert await redis_service.get_script() is second.register_script.return_value
    second.register_script.assert_called_once()
    await redis_service.close_redis()
    second.aclose.assert_awaited_once()


@pytest.fixture
def startup(monkeypatch):
    conn = AsyncMock()
    engine = Mock(dispose=AsyncMock())
    engine.connect.return_value = nullcontext(conn)
    redis = AsyncMock()
    relay = application.Relay()
    relay.run = AsyncMock()
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    monkeypatch.setattr(settings, "outbox_mode", "embedded")
    monkeypatch.setattr(application, "Relay", lambda: relay)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(application, "engine", engine)
    monkeypatch.setattr(application, "get_redis", AsyncMock(return_value=redis))
    monkeypatch.setattr(application, "close_redis", AsyncMock())
    monkeypatch.setattr(application.queue_depth, "close", AsyncMock())
    monkeypatch.setattr(application, "logger", Mock())
    return conn, redis, relay


@pytest.mark.parametrize("dependency", ["postgres", "redis"])
async def test_startup_failure_closes_resources_without_starting_relay(
    startup, dependency
):
    conn, redis, relay = startup
    check = conn.execute if dependency == "postgres" else redis.ping
    check.side_effect = ConnectionError("secret-in-connection-string")

    with pytest.raises(RuntimeError, match="Startup checks failed") as error:
        async with application.lifespan(application.app):
            pytest.fail("A failed dependency must prevent startup")

    assert "secret-in-connection-string" not in str(error.value)
    assert "secret-in-connection-string" not in str(application.logger.mock_calls)
    relay.run.assert_not_awaited()
    application.close_redis.assert_awaited_once()
    application.queue_depth.close.assert_awaited_once()
    application.engine.dispose.assert_awaited_once()


async def test_embedded_relay_finishes_before_pool_disposal(startup):
    _, _, relay = startup
    started, finished = asyncio.Event(), asyncio.Event()

    async def run():
        started.set()
        await relay.stopping.wait()
        application.engine.dispose.assert_not_awaited()
        finished.set()

    relay.run.side_effect = run
    async with asyncio.timeout(2):
        async with application.lifespan(application.app):
            await started.wait()
            assert not relay.stopping.is_set()
    relay.run.assert_awaited_once()
    assert finished.is_set()
    application.engine.dispose.assert_awaited_once()


async def test_metrics_distinguish_an_unavailable_queue_from_an_empty_outbox(
    client, monkeypatch
):
    monkeypatch.setattr(
        "api.v1.metrics.queue_depth.read", AsyncMock(side_effect=TimeoutError)
    )
    response = await client.get("/v1/metrics")
    assert response.status_code == 200
    assert "tasks_in_queue NaN" in response.text.splitlines()
    assert "outbox_pending 0.0" in response.text.splitlines()
