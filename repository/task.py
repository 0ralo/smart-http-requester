from uuid import UUID, uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from schemas import TaskCreate, TaskResponse, TaskUpdate

_INSERT = text("""
    INSERT INTO tasks(id,user_id,url,method,headers,body,max_attempts,status,attempt_count,updated_at)
    SELECT item.id,:owner,item.url,item.method,item.headers,item.body,item.max_attempts,
           'pending',0,timezone('UTC', now())
    FROM jsonb_to_recordset(:items) AS item(
        id uuid, url text, method text, headers jsonb, body text, max_attempts int
    )
    RETURNING *
""").bindparams(bindparam("items", type_=JSONB))
_UPDATE = text("""
    UPDATE tasks SET url=:url, method=:method, headers=:headers, body=:body,
                     updated_at=timezone('UTC', now())
    WHERE id=:id AND user_id=:owner AND status='pending'
    RETURNING *
""").bindparams(bindparam("headers", type_=JSONB(none_as_null=True)))
_CANCEL = text("""
    UPDATE tasks SET status='canceled',updated_at=timezone('UTC', now())
    WHERE id=:id AND user_id=:owner AND status='pending'
    RETURNING *
""")


class TaskRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_tasks_batch(
        self, user_id: int, tasks_data: list[TaskCreate]
    ) -> list[TaskResponse]:
        # Migration 0006 enqueues every returned row in the same transaction.
        ids = [uuid4() for _ in tasks_data]
        items = [
            dict(id=str(key), **task.model_dump(mode="json"))
            for key, task in zip(ids, tasks_data, strict=True)
        ]
        result = await self.session.execute(_INSERT, {"owner": user_id, "items": items})
        by_id = {row.id: TaskResponse.model_validate(row) for row in result}
        return [by_id[key] for key in ids]

    async def owner(self, key: UUID) -> int | None:
        return await self.session.scalar(
            text("SELECT user_id FROM tasks WHERE id=:id"), {"id": key}
        )

    async def get(self, key: UUID, owner: int) -> TaskResponse | None:
        row = (
            await self.session.execute(
                text("SELECT * FROM tasks WHERE id=:id AND user_id=:owner"),
                {"id": key, "owner": owner},
            )
        ).one_or_none()
        return TaskResponse.model_validate(row) if row else None

    async def get_user_tasks(
        self, owner: int, skip: int, limit: int
    ) -> list[TaskResponse]:
        rows = await self.session.execute(
            text("""
            SELECT * FROM tasks WHERE user_id=:owner
            ORDER BY updated_at DESC NULLS LAST,id DESC LIMIT :limit OFFSET :skip
        """),
            {"owner": owner, "limit": limit, "skip": skip},
        )
        return [TaskResponse.model_validate(row) for row in rows]

    async def change(
        self, key: UUID, owner: int, data: TaskUpdate | None
    ) -> TaskResponse | None:
        params = {"id": key, "owner": owner}
        if data is not None:
            params.update(data.model_dump(mode="json"))
        row = (
            await self.session.execute(_UPDATE if data is not None else _CANCEL, params)
        ).one_or_none()
        return TaskResponse.model_validate(row) if row else None
