from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from domain.tasks import (
    cancel_request_task,
    create_request_task,
    create_request_tasks_batch,
    get_request_task,
    get_user_request_tasks,
    update_request_task,
)
from middleware.auth import authorization
from schemas import TaskCreate, TaskResponse, TaskUpdate, User
from schemas.task import TaskBatch
from services.database import get_db

requests_router = APIRouter(prefix="/requests", tags=["requests"])
Principal = Annotated[User, Depends(authorization())]
DB = Annotated[AsyncSession, Depends(get_db)]


@requests_router.post("/", status_code=202, summary="Accept one HTTP task")
async def request_create(
    task_data: TaskCreate, user: Principal, session: DB
) -> TaskResponse:
    """Commit a pending task and its outbox event. The initial attempt counts toward max_attempts."""
    return await create_request_task(user.id, task_data, session)


@requests_router.post("/batch", status_code=202, summary="Accept a batch atomically")
async def request_create_batch(
    tasks_data: TaskBatch, user: Principal, session: DB
) -> list[TaskResponse]:
    return await create_request_tasks_batch(user.id, tasks_data, session)


@requests_router.get("/", summary="List your tasks, newest update first")
async def request_user_tasks(
    user: Principal,
    session: DB,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[TaskResponse]:
    return await get_user_request_tasks(user.id, skip, limit, session)


@requests_router.get("/{task_id}")
async def request_info(task_id: UUID, user: Principal, session: DB) -> TaskResponse:
    return await get_request_task(task_id, user.id, session)


@requests_router.delete("/{task_id}", summary="Cancel a pending task")
async def request_delete(task_id: UUID, user: Principal, session: DB) -> TaskResponse:
    return await cancel_request_task(task_id, user.id, session)


@requests_router.put(
    "/{task_id}", summary="Replace request data while a task is pending"
)
async def request_update(
    task_id: UUID, task_data: TaskUpdate, user: Principal, session: DB
) -> TaskResponse:
    return await update_request_task(task_id, user.id, task_data, session)
