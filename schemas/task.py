import datetime
from typing import Optional, Literal, Annotated
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, ConfigDict, HttpUrl, AfterValidator

from core.task import validate_for_field
from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class BaseModelFromAttributes(BaseModel):
    model_config = ConfigDict(
        from_attributes=True
    )


SafeHttpUrl = Annotated[HttpUrl, AfterValidator(validate_for_field)]


class TaskCreate(BaseModel):
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: Optional[dict[str, str]] = None
    body: Optional[str] = None
    max_attempts: int = Field(default=5, le=20)


class TaskUpdate(BaseModel):
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: Optional[dict[str, str]] = None
    body: Optional[str] = None


class TaskResponse(BaseModelFromAttributes):
    id: UUID
    url: SafeHttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"]
    headers: Optional[dict[str, str]]
    body: Optional[str]
    status: str
    attempt_count: int
    max_attempts: int
    result: Optional[dict]
    created_at: datetime.datetime
    updated_at: Optional[datetime.datetime]
