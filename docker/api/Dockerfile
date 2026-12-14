FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM python:3.14-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY . .
RUN useradd --system --no-create-home --uid 10001 requester
USER requester
CMD ["sh", "docker/api/start.sh"]
