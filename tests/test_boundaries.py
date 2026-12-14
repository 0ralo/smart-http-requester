from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from schemas import User
from schemas.task import MAX_REQUEST_BYTES
from services.database import engine
from services.metrics import get_endpoint_name, tasks_created_total


async def test_body_limit_on_content_length_and_chunked(client):
    response = await client.post(
        "/v1/requests/", content=b"x" * (MAX_REQUEST_BYTES + 1)
    )
    assert response.status_code == 413

    async def stream():
        yield b"x" * MAX_REQUEST_BYTES
        yield b"x"

    response = await client.post("/v1/requests/", content=stream())
    assert response.status_code == 413


@pytest.mark.parametrize(
    "failure,expected", [(ConnectionRefusedError, 503), (RuntimeError, 500)]
)
async def test_error_redaction_and_status(
    client, monkeypatch, capsys, failure, expected
):
    secret = "SENSITIVE_MARKER_489"
    assert not engine.echo and engine.sync_engine.hide_parameters
    before = tasks_created_total._value.get()
    monkeypatch.setattr(
        "middleware.auth.AuthRepository.get_user_by_token",
        AsyncMock(return_value=User(id=1, username="mock", privileges=0)),
    )
    monkeypatch.setattr(
        "api.v1.requests.create_request_task",
        AsyncMock(side_effect=failure("SELECT password_hash FROM users " + secret)),
    )
    token = str(uuid4())
    resp = await client.post(
        "/v1/requests/",
        json={"url": "https://example.org/?secret=" + secret},
        headers={"Authorization": "Bearer " + token},
    )
    assert resp.status_code == expected
    error = capsys.readouterr().err + resp.text
    for private in [secret, token, "SELECT password_hash", "example.org"]:
        assert private not in error
    assert before == tasks_created_total._value.get()
    invalid = await client.post(
        "/v1/auth/login", json={"username": "user", "password_hash": secret}
    )
    assert invalid.status_code == 422 and secret not in invalid.text


async def test_fixed_labels_and_no_fake_endpoint(client):
    assert (await client.get("/v1/fake_status")).status_code == 404
    assert {get_endpoint_name("/" + str(uuid4())) for _ in range(100)} == {"unmatched"}
    assert get_endpoint_name("/v1/requests/" + str(uuid4())) == "/v1/requests/{task_id}"


@pytest.mark.parametrize("use_argon", [True, False])
async def test_rotation_keeps_existing_hashes(
    use_argon, monkeypatch, valid_password_hash
):
    from config import settings
    from core.auth import check_password, hash_password, password_job

    monkeypatch.setattr(settings, "use_argon", use_argon)
    stored = await password_job(hash_password, valid_password_hash)
    monkeypatch.setattr(settings, "use_argon", not use_argon)
    assert await password_job(check_password, valid_password_hash, stored)
    assert not await password_job(check_password, "a" * 64, stored)
    assert not await password_job(check_password, valid_password_hash, b"corrupt")


async def test_external_lifespan_never_starts_publisher(monkeypatch):
    from application import app, lifespan
    from config import settings
    from outbox import Relay

    monkeypatch.setattr(settings, "outbox_mode", "external")
    monkeypatch.setattr("application.database_ping", AsyncMock(return_value=True))
    monkeypatch.setattr("application.get_redis", AsyncMock(return_value=AsyncMock()))
    run = AsyncMock()
    monkeypatch.setattr(Relay, "run", run)
    async with lifespan(app):
        run.assert_not_called()
    run.assert_not_called()


async def test_unknown_input_keys_stay_private(client, monkeypatch):
    tag = "SECRET_MARKER"
    monkeypatch.setattr(
        "middleware.auth.AuthRepository.get_user_by_token",
        AsyncMock(return_value=User(id=1, username="mock", privileges=0)),
    )
    r = await client.post(
        "/v1/requests/",
        headers={"Authorization": "Bearer " + str(uuid4())},
        json={"url": "https://example.org/", tag: tag},
    )
    assert r.status_code == 422 and tag not in r.text


async def test_batch_error_keeps_index_without_leaking_input(client, monkeypatch):
    monkeypatch.setattr(
        "middleware.auth.AuthRepository.get_user_by_token",
        AsyncMock(return_value=User(id=1, username="mock", privileges=0)),
    )
    r = await client.post(
        "/v1/requests/batch",
        headers={"Authorization": "Bearer " + str(uuid4())},
        json=[{"url": "https://example.org/"}, {"url": "http://127.0.0.1/?secret"}],
    )
    assert r.status_code == 422 and "secret" not in r.text
    assert r.json()["detail"][0]["loc"] == ["body", 1, "url"]


async def test_docs_form_rejects_bad_username(client):
    r = await client.post(
        "/v1/auth/token", data={"username": "invalid\0login", "password": "demo-value"}
    )
    assert r.status_code == 401 and "demo-value" not in r.text
