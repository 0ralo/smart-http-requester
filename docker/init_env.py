"""Create local Compose credentials exactly once. Never overwrite an existing .env."""

import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
example = (root / ".env.example").read_text(encoding="utf-8")
for key in (
    "POSTGRES_PASSWORD",
    "RABBITMQ_PASSWORD",
    "REDIS_PASSWORD",
    "GRAFANA_PASSWORD",
):
    example = example.replace(key + "=\n", key + "=" + secrets.token_hex(24) + "\n")
with open(
    root / ".env",
    "x",
    encoding="utf-8",
    opener=lambda path, flags: os.open(path, flags, 0o600),
) as f:
    f.write(example)
