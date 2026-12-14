import datetime
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from core.task import target_host

MAX_REQUEST_BYTES = 1 << 20
MAX_BODY_BYTES = 256 << 10
MAX_HEADER_BYTES = 16 << 10
MAX_BATCH = 50
_HEADER = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
_MANAGED = {
    "host",
    "connection",
    "keep-alive",
    "upgrade",
    "te",
    "trailer",
    "content-length",
    "transfer-encoding",
    "expect",
    "forwarded",
    "via",
    "x-real-ip",
    "http2-settings",
}


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH"] = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None

    @field_validator("url", mode="before")
    @classmethod
    def clean_url(cls, value):
        if isinstance(value, str) and (
            not value.lower().startswith(("http://", "https://"))
            or "\\" in value
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
        ):
            raise ValueError("Invalid URL syntax")
        return value

    @field_validator("url")
    @classmethod
    def destination(cls, value: HttpUrl):
        target_host(value)
        return value

    @field_validator("headers")
    @classmethod
    def check_headers(cls, headers):
        if headers is None:
            return None
        if len(headers) > 32:
            raise ValueError("Too many headers")
        size = 0
        names = set()
        for name, value in headers.items():
            key = name.lower()
            if (
                not _HEADER.fullmatch(name)
                or key in _MANAGED
                or key in names
                or key.startswith(("proxy-", "x-forwarded-"))
                or any(ord(c) < 32 or ord(c) == 127 for c in value)
            ):
                raise ValueError("Invalid or reserved header")
            names.add(key)
            size += len(name) + len(value.encode()) + 4
        if size > MAX_HEADER_BYTES:
            raise ValueError("Headers too large")
        return headers

    @field_validator("body")
    @classmethod
    def check_body(cls, body):
        if body is not None and ("\0" in body or len(body.encode()) > MAX_BODY_BYTES):
            raise ValueError("Invalid body or body too large")
        return body


class TaskCreate(TaskUpdate):
    max_attempts: int = Field(default=5, ge=1, le=20, strict=True)


TaskBatch = Annotated[list[TaskCreate], Field(min_length=1, max_length=MAX_BATCH)]


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    url: HttpUrl
    method: str
    headers: dict[str, str] | None
    body: str | None
    status: str
    attempt_count: int
    max_attempts: int
    result: dict | None
    created_at: datetime.datetime
    updated_at: datetime.datetime | None

    @field_validator("status")
    @classmethod
    def public_status(cls, status: str) -> str:
        # A legacy producer may have crashed at an ambiguous point before deployment.
        return "needs_review" if status == "BEFORE RMQ" else status
