from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.task import validate_targets
from repository.task import TaskRepository
from schemas import TaskCreate, TaskResponse, TaskUpdate
from schemas.task import MAX_BATCH
from services.metrics import tasks_completed_total, tasks_created_total


class TaskNotFoundError(Exception): ...


class AccessDeniedError(Exception): ...


class InvalidTaskStatusError(Exception): ...


class InvalidBatchError(Exception): ...


async def create_request_task(
    user_id: int, task_data: TaskCreate, session: AsyncSession
) -> TaskResponse:
    return (await create_request_tasks_batch(user_id, [task_data], session))[0]


async def create_request_tasks_batch(
    user_id: int, tasks_data: list[TaskCreate], session: AsyncSession
) -> list[TaskResponse]:
    if not 1 <= len(tasks_data) <= MAX_BATCH:
        raise InvalidBatchError
    await validate_targets([task.url for task in tasks_data])
    async with session.begin():
        created = await TaskRepository(session).create_tasks_batch(user_id, tasks_data)
    # The commit has succeeded. Broker availability is independent of acceptance.
    tasks_created_total.inc(len(created))
    return created


async def _explain_miss(repo: TaskRepository, key: UUID, owner: int):
    # This read is diagnostic only. It never authorizes a subsequent write.
    actual = await repo.owner(key)
    if actual is None:
        raise TaskNotFoundError
    if actual != owner:
        raise AccessDeniedError
    raise InvalidTaskStatusError


async def get_request_task(
    task_id: UUID, user_id: int, session: AsyncSession
) -> TaskResponse:
    async with session.begin():
        repo = TaskRepository(session)
        task = await repo.get(task_id, user_id)
        if task is None:
            await _explain_miss(repo, task_id, user_id)
        return task


async def get_user_request_tasks(
    user_id: int, skip: int, limit: int, session: AsyncSession
) -> list[TaskResponse]:
    async with session.begin():
        return await TaskRepository(session).get_user_tasks(user_id, skip, limit)


async def _change(
    key: UUID, owner: int, data: TaskUpdate | None, session: AsyncSession
) -> TaskResponse:
    async with session.begin():
        repo = TaskRepository(session)
        task = await repo.change(key, owner, data)
        if task is None:
            await _explain_miss(repo, key, owner)
        return task


async def cancel_request_task(
    task_id: UUID, user_id: int, session: AsyncSession
) -> TaskResponse:
    task = await _change(task_id, user_id, None, session)
    tasks_completed_total.labels(status="canceled").inc()
    return task


async def update_request_task(
    task_id: UUID, user_id: int, task_data: TaskUpdate, session: AsyncSession
) -> TaskResponse:
    await validate_targets([task_data.url])
    return await _change(task_id, user_id, task_data, session)
