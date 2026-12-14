from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from domain.auth import (
    PasswordIsIncorrect,
    UserAlreadyExists,
    UserDoesNotExists,
    create_user,
    delete_token,
    get_token,
    get_token_for_docs,
    get_user_info,
    refresh_token,
)
from middleware.auth import authorization, current_token
from schemas import (
    AccessTokenResponse,
    User,
    UserLoginBody,
    UserMe,
    UserRegisterBody,
    UserRegisterResponse,
)
from services.database import get_db
from services.metrics import auth_attempts_total

auth_router = APIRouter(prefix="/auth", tags=["auth"])
DB = Annotated[AsyncSession, Depends(get_db)]
Principal = Annotated[User, Depends(authorization())]
Token = Annotated[UUID, Depends(current_token)]


async def _authenticate(action, operation):
    result = "error"
    try:
        response = await operation
        result = "success"
        return response
    except UserAlreadyExists:
        result = "conflict"
        raise HTTPException(409, "Username already exists") from None
    except PasswordIsIncorrect:
        result = "unauthorized"
        raise HTTPException(401, "Invalid credentials") from None
    except UserDoesNotExists:
        result = "not_found"
        raise HTTPException(404, "User not found") from None
    finally:
        auth_attempts_total.labels(type=action, status=result).inc()


@auth_router.post("/register", summary="Register a new user")
async def auth_register(data: UserRegisterBody, session: DB) -> UserRegisterResponse:
    return await _authenticate("register", create_user(session, data))


@auth_router.post("/login", summary="Get a seven-day bearer token")
async def auth_login(data: UserLoginBody, session: DB) -> AccessTokenResponse:
    return await _authenticate("login", get_token(session, data))


@auth_router.post("/logout")
async def auth_logout(user: Principal, session: DB, token: Token) -> Response:
    try:
        await delete_token(session, user.id, token)
    except UserDoesNotExists:
        raise HTTPException(400, "Unknown user") from None
    return Response(status_code=200)


@auth_router.post("/refresh")
async def auth_refresh(
    user: Principal, session: DB, token: Token
) -> AccessTokenResponse:
    try:
        return await refresh_token(session, user.id, token)
    except UserDoesNotExists:
        raise HTTPException(404, "Unknown user") from None


@auth_router.get("/me")
async def auth_verify(user: Principal, session: DB, token: Token) -> UserMe:
    try:
        return await get_user_info(session, user.id, token)
    except UserDoesNotExists:
        raise HTTPException(404, "Unknown user") from None


@auth_router.post("/token", include_in_schema=False)
async def token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()], session: DB
) -> AccessTokenResponse:
    return await _authenticate(
        "login", get_token_for_docs(session, form_data.username, form_data.password)
    )
