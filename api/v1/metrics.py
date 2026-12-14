import asyncio
import os

from fastapi import APIRouter
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    generate_latest,
    multiprocess,
)
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import text
from starlette.responses import Response

from services.database import engine
from services.rabbitmq import queue_depth

metrics_router = APIRouter(tags=["metrics"])


async def backlog():
    async with asyncio.timeout(2), engine.connect() as conn:
        return await conn.scalar(text("SELECT count(*) FROM task_outbox"))


@metrics_router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    registry = REGISTRY
    if os.getenv("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
    data = generate_latest(registry)
    # Live measurements are sampled once per scrape, never summed across API processes.
    values = await asyncio.gather(queue_depth.read(), backlog(), return_exceptions=True)

    class Snapshot:
        def collect(self):
            for value, name, help_text in zip(
                values,
                ("tasks_in_queue", "outbox_pending"),
                (
                    "Ready messages in tasks.queue",
                    "Outbox rows including leased and delayed events",
                ),
                strict=True,
            ):
                yield GaugeMetricFamily(
                    name,
                    help_text,
                    value=value if isinstance(value, int) else float("nan"),
                )

    snapshot = CollectorRegistry()
    snapshot.register(Snapshot())
    return Response(
        data + generate_latest(snapshot), headers={"Content-Type": CONTENT_TYPE_LATEST}
    )
