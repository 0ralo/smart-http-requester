"""Run with python -m outbox, or start relay.run in the API lifespan."""

import asyncio
import signal
import time

from config import settings
from repository import outbox
from services.database import async_session, engine
from services.logger import logger
from services.rabbitmq import Publisher


class Relay:
    def __init__(self):
        self.publisher = Publisher()
        self.stopping = asyncio.Event()
        self.next_sweep = 0.0

    async def dispatch(self) -> int:
        if time.monotonic() >= self.next_sweep:
            async with async_session.begin() as session:
                recovered = await outbox.recover(session)
            self.next_sweep = time.monotonic() + 10
            if recovered:
                logger.warning("Recovered %d interrupted tasks", recovered)
        await self.publisher.ready()
        async with async_session.begin() as session:
            events = await outbox.claim(session)
        if not events:
            return 0
        # The channel correlates confirms by delivery tag. No transaction spans I/O.
        results = await asyncio.gather(*(self._publish(event) for event in events))
        async with async_session.begin() as session:
            for event, error in zip(events, results, strict=True):
                await outbox.settle(session, event, error)
        if any(results):
            # Re-declare topology on next connection, including lost bindings.
            await self.publisher.close()
            logger.warning(
                "Unconfirmed outbox events rescheduled: %d",
                sum(bool(e) for e in results),
            )
        return len(events)

    async def _publish(self, event):
        try:
            async with asyncio.timeout(7):
                await self.publisher.publish(event)
        except Exception as exc:  # noqa: BLE001 - sanitize infrastructure errors at this boundary
            return type(exc).__name__  # No credentials or broker payloads in the DB.
        return None

    async def run(self):
        backoff = 1
        try:
            while not self.stopping.is_set():
                try:
                    count = await self.dispatch()
                    backoff = 1
                    if count:
                        continue
                    delay = settings.outbox_poll_seconds
                except Exception as exc:  # noqa: BLE001 - sanitize infrastructure errors at this boundary
                    logger.warning(
                        "Outbox unavailable (%s), retrying in %ds",
                        type(exc).__name__,
                        backoff,
                    )
                    await self.publisher.close()
                    delay = backoff
                    backoff = min(30, backoff * 2)
                try:
                    await asyncio.wait_for(self.stopping.wait(), timeout=delay)
                except TimeoutError:
                    pass
        finally:
            await self.publisher.close()


async def main():
    relay = Relay()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, relay.stopping.set)
        except NotImplementedError:
            break
    try:
        await relay.run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
