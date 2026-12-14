from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    rate_limit: int = Field(default=100, ge=1)
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: str | None = Field(default=None, repr=False)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_database: str = "development"
    postgres_user: str = "dev"
    postgres_password: str | None = Field(default=None, repr=False)

    rabbitmq_host: str = "localhost"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = "guest"
    rabbitmq_password: str = Field(default="guest", repr=False)
    rabbitmq_vhost: str = "/"
    outbox_mode: Literal["embedded", "external"] = "embedded"
    outbox_poll_seconds: float = Field(default=0.5, ge=0.05, le=30)
    hash_workers: int = Field(default=2, ge=1, le=16)
    use_argon: bool = False
    dns_timeout: float = Field(default=3, gt=0, le=10)
    dns_concurrency: int = Field(default=16, ge=1, le=128)
    allowed_domains: list[str] = Field(default_factory=list)
    allowed_ports: list[int] = Field(default_factory=lambda: [80, 443])


settings = Settings()
