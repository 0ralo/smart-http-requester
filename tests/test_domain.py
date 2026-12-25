"""Exercise domain decisions and repository mapping with no database connection."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from core.task import UnsafeTarget
from domain import auth, tasks
from middleware.auth import authorization
from schemas import TaskCreate
from schemas.task import MAX_BATCH


@pytest.fixture
async def session():
    # Keep real SQLAlchemy transaction scopes. No engine is bound to this session.
    async with AsyncSession() as db:
        db.execute = AsyncMock()
        db.scalar = AsyncMock()
        yield db


def single_row(row):
    result = Mock(spec=Result)
    result.one_or_none.return_value = row
    return result


@pytest.mark.parametrize("duplicate", [False, True])
async def test_register_hashes_before_opening_transaction(
    session, monkeypatch, register_body, mock_user_response, duplicate
):
    async def hash_job(func, digest):
        assert not session.in_transaction()
        assert func is auth.hash_password
        assert digest == register_body.password_hash
        return b"stored-hash"

    monkeypatch.setattr(auth, "password_job", hash_job)
    row = None if duplicate else mock_user_response.model_dump()
    session.execute.return_value = single_row(row)
    if duplicate:
        with pytest.raises(auth.UserAlreadyExists):
            await auth.create_user(session, register_body)
    else:
        assert await auth.create_user(session, register_body) == mock_user_response

    assert not session.in_transaction()
    assert session.execute.await_args.args[1] == {
        "name": register_body.username,
        "hashed": b"stored-hash",
    }


async def test_docs_login_releases_connection_before_password_check(
    session, monkeypatch, valid_username, valid_password, valid_password_hash
):
    token = uuid4()
    token_row = Mock(spec=Result)
    token_row.scalar_one.return_value = token
    session.execute.side_effect = [
        single_row({"user_id": 17, "password_hash": b"stored-hash"}),
        token_row,
    ]

    async def verify(func, digest, stored):
        assert not session.in_transaction()
        assert func is auth.check_password
        assert (digest, stored) == (valid_password_hash, b"stored-hash")
        return True

    monkeypatch.setattr(auth, "password_job", verify)
    result = await auth.get_token_for_docs(session, valid_username, valid_password)
    assert result.access_token == str(token)
    assert result.token_type == "Bearer"
    assert [c.args[1] for c in session.execute.await_args_list] == [
        {"name": valid_username},
        {"id": 17},
    ]


@pytest.mark.parametrize(
    "row, error",
    [
        (None, auth.UserDoesNotExists),
        ({"user_id": 17, "password_hash": b"wrong"}, auth.PasswordIsIncorrect),
    ],
)
async def test_rejected_login_never_issues_token(
    session, monkeypatch, login_body, row, error
):
    session.execute.return_value = single_row(row)
    monkeypatch.setattr(auth, "password_job", AsyncMock(return_value=False))
    with pytest.raises(error):
        await auth.get_token(session, login_body)
    session.execute.assert_awaited_once()
    session.scalar.assert_not_awaited()


@pytest.mark.parametrize(
    "operation", [auth.delete_token, auth.refresh_token, auth.get_user_info]
)
async def test_expired_session_is_rejected(session, operation):
    session.scalar.return_value = None
    session.execute.return_value = single_row(None)
    with pytest.raises(auth.SessionExpired):
        await operation(session, 17, uuid4())
    assert not session.in_transaction()


async def test_token_rotation_and_logout_use_current_token(session, mock_user_me):
    old, new = uuid4(), uuid4()
    session.scalar.side_effect = [new, 17]
    session.execute.return_value = single_row(mock_user_me.model_dump())

    rotated = await auth.refresh_token(session, 17, old)
    assert rotated.access_token == str(new)
    assert await auth.get_user_info(session, 17, new) == mock_user_me
    await auth.delete_token(session, 17, new)
    assert session.execute.await_args.args[1] == {"id": 17, "token": new}
    assert [c.args[1] for c in session.scalar.await_args_list] == [
        {"id": 17, "token": old},
        {"id": 17, "token": new},
    ]


@pytest.mark.parametrize("granted, allowed", [(0b101, False), (0b111, True)])
async def test_authorization_requires_every_requested_bit(session, granted, allowed):
    token = uuid4()
    session.execute.return_value = single_row(
        {"id": 17, "username": "alice", "privileges": granted}
    )
    authorize = authorization(0b011)
    if allowed:
        assert (await authorize(token, session)).id == 17
    else:
        with pytest.raises(HTTPException) as exc:
            await authorize(token, session)
        assert exc.value.status_code == 403
    assert session.execute.await_args.args[1] == {"token": token}


@pytest.mark.parametrize("size", [0, MAX_BATCH + 1])
async def test_batch_size_checked_before_dns_or_sql(
    session, offline_dns, task_create_body, size
):
    with pytest.raises(tasks.InvalidBatchError):
        await tasks.create_request_tasks_batch(17, [task_create_body] * size, session)
    offline_dns.assert_not_awaited()
    session.execute.assert_not_awaited()


async def test_unsafe_dns_answer_prevents_entire_batch(
    session, offline_dns, task_create_body, monkeypatch
):
    def lookup(host, kind, **kwargs):
        if kind == "AAAA":
            return []
        ip = "127.0.0.1" if host == "blocked.example.org." else "93.184.216.34"
        return [SimpleNamespace(address=ip)]

    offline_dns.side_effect = lookup
    counter = Mock()
    monkeypatch.setattr(tasks, "tasks_created_total", counter)
    batch = [task_create_body, TaskCreate(url="https://blocked.example.org/")]
    with pytest.raises(UnsafeTarget):
        await tasks.create_request_tasks_batch(17, batch, session)
    session.execute.assert_not_awaited()
    counter.inc.assert_not_called()


@pytest.fixture
def insert_rows(session, mock_task_response):
    # PostgreSQL may return the inserted rows in any order.
    async def insert(statement, params):
        assert session.in_transaction()
        assert params["owner"] == 17
        return [
            SimpleNamespace(
                **{
                    **mock_task_response.model_dump(),
                    **item,
                    "id": UUID(item["id"]),
                }
            )
            for item in reversed(params["items"])
        ]

    session.execute.side_effect = insert


async def test_batch_preserves_order_and_counts_after_commit(
    session, insert_rows, task_create_body, monkeypatch
):
    counter = Mock()
    monkeypatch.setattr(tasks, "tasks_created_total", counter)
    items = [task_create_body, TaskCreate(url="https://example.com/2", max_attempts=2)]
    result = await tasks.create_request_tasks_batch(17, items, session)
    session.execute.assert_awaited_once()
    assert [row.url for row in result] == [item.url for item in items]
    assert [row.max_attempts for row in result] == [5, 2]
    assert result[0].id != result[1].id
    assert result[1].headers is None and result[1].body is None
    counter.inc.assert_called_once_with(2)


async def test_failed_commit_does_not_count_an_accepted_task(
    session, insert_rows, task_create_body, monkeypatch
):
    counter = Mock()
    monkeypatch.setattr(tasks, "tasks_created_total", counter)

    @event.listens_for(session.sync_session, "before_commit")
    def fail_commit(_):
        raise RuntimeError("commit failed")

    with pytest.raises(RuntimeError, match="commit failed"):
        await tasks.create_request_task(17, task_create_body, session)
    counter.inc.assert_not_called()
    assert not session.in_transaction()


async def test_single_create_and_list_pagination(
    session, insert_rows, task_create_body, monkeypatch
):
    monkeypatch.setattr(tasks, "tasks_created_total", Mock())
    created = await tasks.create_request_task(17, task_create_body, session)
    assert created.url == task_create_body.url
    session.execute.side_effect = None
    session.execute.return_value = [created.model_dump()]
    assert await tasks.get_user_request_tasks(17, 20, 10, session) == [created]
    assert session.execute.await_args.args[1] == {"owner": 17, "skip": 20, "limit": 10}


@pytest.mark.parametrize(
    "owner, error",
    [
        (None, tasks.TaskNotFoundError),
        (99, tasks.AccessDeniedError),
        (17, tasks.InvalidTaskStatusError),
    ],
)
async def test_cancel_miss_diagnoses_without_a_second_write(
    session, monkeypatch, owner, error
):
    key = uuid4()
    counter = Mock()
    monkeypatch.setattr(tasks, "tasks_completed_total", counter)
    session.execute.return_value = single_row(None)
    session.scalar.return_value = owner
    with pytest.raises(error):
        await tasks.cancel_request_task(key, 17, session)
    session.execute.assert_awaited_once()
    assert session.execute.await_args.args[1] == {"id": key, "owner": 17}
    assert session.scalar.await_args.args[1] == {"id": key}
    counter.labels.assert_not_called()


async def test_cancel_counts_only_successful_cancellation(
    session, mock_task_response, monkeypatch
):
    counter = Mock()
    monkeypatch.setattr(tasks, "tasks_completed_total", counter)
    row = mock_task_response.model_dump()
    row["status"] = "canceled"
    session.execute.return_value = single_row(row)
    result = await tasks.cancel_request_task(row["id"], 17, session)
    assert result.status == "canceled"
    counter.labels.assert_called_once_with(status="canceled")
    counter.labels.return_value.inc.assert_called_once_with()


async def test_read_and_update_check_owner_and_only_update_resolves_dns(
    session, mock_task_response, task_update_body, offline_dns
):
    key = mock_task_response.id
    row = mock_task_response.model_dump()
    session.execute.side_effect = [
        single_row(row),
        single_row({**row, **task_update_body.model_dump()}),
    ]
    assert await tasks.get_request_task(key, 17, session) == mock_task_response
    offline_dns.assert_not_awaited()
    updated = await tasks.update_request_task(key, 17, task_update_body, session)
    assert updated.url == task_update_body.url
    assert offline_dns.await_count == 2
    params = {"owner": 17, "id": key}
    assert [c.args[1] for c in session.execute.await_args_list] == [
        params,
        {**params, **task_update_body.model_dump(mode="json")},
    ]


async def test_reading_another_users_task_is_denied(session):
    session.execute.return_value = single_row(None)
    session.scalar.return_value = 99
    with pytest.raises(tasks.AccessDeniedError):
        await tasks.get_request_task(uuid4(), 17, session)
