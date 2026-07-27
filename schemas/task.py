import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class BaseModelFromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TaskCreate(BaseModel):
    url: HttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None
    max_attempts: int = Field(default=5, le=20)


class TaskUpdate(BaseModel):
    url: HttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None


class TaskResponse(BaseModelFromAttributes):
    id: UUID
    url: HttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"]
    headers: dict[str, str] | None
    body: str | None
    status: str
    attempt_count: int
    max_attempts: int
    result: dict | None
    created_at: datetime.datetime
    updated_at: datetime.datetime | None
