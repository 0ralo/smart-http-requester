from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from repository import AuthRepository
from schemas import User
from services.database import get_db

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/v1/auth/token")


def invalid_session():
    return HTTPException(
        401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
    )


async def current_token(token: Annotated[str, Depends(oauth2_scheme)]) -> UUID:
    try:
        return UUID(token)
    except ValueError:
        raise invalid_session() from None


def authorization(privileges=0):
    async def wrapper(
        token: Annotated[UUID, Depends(current_token)],
        session: Annotated[AsyncSession, Depends(get_db)],
    ) -> User:
        async with session.begin():
            user = await AuthRepository(session).get_user_by_token(token)
        if user is None:
            raise invalid_session()
        if user.privileges & privileges != privileges:
            raise HTTPException(403, "Access denied")
        return User.model_validate(user)

    return wrapper
