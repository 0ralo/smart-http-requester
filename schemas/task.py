import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl

from core.task import validate_for_field


class BaseModelFromAttributes(BaseModel):
    model_config = ConfigDict(
        from_attributes=True
    )


SafeHttpUrl = Annotated[HttpUrl, AfterValidator(validate_for_field)]


class TaskCreate(BaseModel):
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None
    max_attempts: int = Field(default=5, le=20)


class TaskUpdate(BaseModel):
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None


class TaskResponse(BaseModelFromAttributes):
    id: UUID
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"]
    headers: dict[str, str] | None
    body: str | None
    status: str
    attempt_count: int
    max_attempts: int
    result: dict | None
    created_at: datetime.datetime
    updated_at: datetime.datetime | None
