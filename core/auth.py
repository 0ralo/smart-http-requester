import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import argon2
import bcrypt

from config import settings

_hasher = argon2.PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
_pool = ThreadPoolExecutor(
    max_workers=settings.hash_workers, thread_name_prefix="password"
)
_slots = asyncio.Semaphore(settings.hash_workers)


def hash_password(password: str) -> bytes:
    if settings.use_argon:
        return _hasher.hash(password).encode()
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12))


def check_password(password: str, hashed_password: bytes) -> bool:
    # Continue to verify existing credentials after changing USE_ARGON.
    try:
        if hashed_password.startswith(b"$argon2"):
            return _hasher.verify(hashed_password, password)
        return bcrypt.checkpw(password.encode(), hashed_password)
    except (
        ValueError,
        argon2.exceptions.VerificationError,
        argon2.exceptions.InvalidHashError,
    ):
        return False


async def password_job(func, *args):
    # Bound submissions too. Cancellation of an HTTP request cannot stop a hash
    # already running in a thread, so release capacity only on actual completion.
    await _slots.acquire()
    try:
        result = asyncio.get_running_loop().run_in_executor(_pool, partial(func, *args))
    except BaseException:
        _slots.release()
        raise
    result.add_done_callback(lambda _: _slots.release())
    return await asyncio.shield(result)
