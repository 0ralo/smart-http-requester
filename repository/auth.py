from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from schemas import User, UserIdPassword, UserMe, UserRegisterResponse


class AuthRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_new_user(
        self, username: str, password: bytes
    ) -> UserRegisterResponse | None:
        row = (
            await self.session.execute(
                text("""
            INSERT INTO users(username,password_hash,role_id) VALUES (:name,:hashed,1)
            ON CONFLICT (username) DO NOTHING RETURNING id AS user_id, username
        """),
                {"name": username, "hashed": password},
            )
        ).one_or_none()
        return UserRegisterResponse.model_validate(row) if row else None

    async def get_user_id_password(self, username: str) -> UserIdPassword | None:
        row = (
            await self.session.execute(
                text("""
            SELECT id AS user_id,password_hash FROM users WHERE username=:name
        """),
                {"name": username},
            )
        ).one_or_none()
        return UserIdPassword.model_validate(row) if row else None

    async def get_access_token_by_user_id(self, user_id: int) -> UUID:
        return (
            await self.session.execute(
                text("SELECT get_or_create_user_token(:id)"), {"id": user_id}
            )
        ).scalar_one()

    async def get_user_by_token(self, token: UUID) -> User | None:
        row = (
            await self.session.execute(
                text("""
            SELECT u.id,u.username,coalesce(r.permissions,0) AS privileges
            FROM tokens t JOIN users u ON u.id=t.user_id
            LEFT JOIN roles r ON r.id=u.role_id
            WHERE t.access_token=:token AND t.valid_until>now()
        """),
                {"token": token},
            )
        ).one_or_none()
        return User.model_validate(row) if row else None

    async def delete_token(self, user_id: int, token: UUID) -> int | None:
        return await self.session.scalar(
            text("""
            DELETE FROM tokens WHERE user_id=:id AND access_token=:token RETURNING user_id
        """),
            {"id": user_id, "token": token},
        )

    async def refresh_user_token(self, user_id: int, token: UUID) -> UUID | None:
        return await self.session.scalar(
            text("""
            UPDATE tokens SET access_token=gen_random_uuid(),valid_until=now()+interval '7 days'
            WHERE user_id=:id AND access_token=:token AND valid_until>now()
            RETURNING access_token
        """),
            {"id": user_id, "token": token},
        )

    async def get_user_info(self, user_id: int, token: UUID) -> UserMe | None:
        row = (
            await self.session.execute(
                text("""
            SELECT u.username,t.valid_until FROM users u JOIN tokens t ON t.user_id=u.id
            WHERE u.id=:id AND t.access_token=:token AND t.valid_until>now()
        """),
                {"id": user_id, "token": token},
            )
        ).one_or_none()
        return UserMe.model_validate(row) if row else None
