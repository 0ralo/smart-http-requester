import hashlib
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import check_password, hash_password, password_job
from repository import AuthRepository
from schemas import (
    AccessTokenResponse,
    UserLoginBody,
    UserMe,
    UserRegisterBody,
    UserRegisterResponse,
)


class UserAlreadyExists(Exception): ...


class UserDoesNotExists(Exception): ...


class PasswordIsIncorrect(Exception): ...


class SessionExpired(Exception): ...


async def create_user(
    session: AsyncSession, data: UserRegisterBody
) -> UserRegisterResponse:
    hashed = await password_job(hash_password, data.password_hash)
    async with session.begin():
        user = await AuthRepository(session).create_new_user(data.username, hashed)
        if user is None:
            raise UserAlreadyExists
        return user


async def _login(
    session: AsyncSession, username: str, digest: str
) -> AccessTokenResponse:
    repo = AuthRepository(session)
    async with session.begin():
        user = await repo.get_user_id_password(username)
    if user is None:
        raise UserDoesNotExists
    # Return the connection to the pool before waiting for a hashing slot.
    if not await password_job(check_password, digest, user.password_hash):
        raise PasswordIsIncorrect
    async with session.begin():
        token = await repo.get_access_token_by_user_id(user.user_id)
        return AccessTokenResponse(access_token=str(token))


async def get_token(session: AsyncSession, data: UserLoginBody) -> AccessTokenResponse:
    return await _login(session, data.username, data.password_hash)


async def get_token_for_docs(
    session: AsyncSession, login: str, password: str
) -> AccessTokenResponse:
    try:
        credentials = UserLoginBody(
            username=login, password_hash=hashlib.sha256(password.encode()).hexdigest()
        )
    except ValidationError:
        raise PasswordIsIncorrect from None
    return await get_token(session, credentials)


async def delete_token(session: AsyncSession, user_id: int, token: UUID) -> None:
    async with session.begin():
        if await AuthRepository(session).delete_token(user_id, token) is None:
            raise SessionExpired


async def refresh_token(
    session: AsyncSession, user_id: int, token: UUID
) -> AccessTokenResponse:
    async with session.begin():
        new = await AuthRepository(session).refresh_user_token(user_id, token)
        if new is None:
            raise SessionExpired
        return AccessTokenResponse(access_token=str(new))


async def get_user_info(session: AsyncSession, user_id: int, token: UUID) -> UserMe:
    async with session.begin():
        info = await AuthRepository(session).get_user_info(user_id, token)
        if not info:
            raise SessionExpired
        return info
