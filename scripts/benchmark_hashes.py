"""Linux microbenchmark. Run each password algorithm in a separate process."""

import asyncio
import resource
import secrets
import statistics

from config import settings
from core.auth import check_password, hash_password, password_job


async def run():
    digest = secrets.token_hex(32)
    stored = await password_job(hash_password, digest)
    loop = asyncio.get_running_loop()
    delays = []
    start = loop.time()
    batch = asyncio.gather(
        *(password_job(check_password, digest, stored) for _ in range(4))
    )
    while not batch.done():
        target = loop.time() + 0.005
        await asyncio.sleep(0.005)
        delays.append(max(0, loop.time() - target) * 1000)
    if not all(await batch):
        raise RuntimeError("Password verification failed")
    print(
        "argon2" if settings.use_argon else "bcrypt",
        f"workers={settings.hash_workers}",
        f"4 checks in {loop.time() - start:.3f}s",
        f"max RSS={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.1f} MiB",
        f"loop lag p95={statistics.quantiles(delays, n=100, method='inclusive')[94]:.2f}ms",
        f"max={max(delays):.2f}ms",
    )


if __name__ == "__main__":
    asyncio.run(run())
