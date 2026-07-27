import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class UserCredentials(BaseModel):
    username: str
    password_hash: str

    @field_validator("password_hash")
    def password_hash_validator(cls, value: str):
        if len(value) != 64:  # HEX of sha256
            raise ValueError("Password hash must be 64 characters long")
        return value


class BaseModelFromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRegisterBody(UserCredentials): ...


class UserLoginBody(UserRegisterBody): ...


class UserRegisterResponse(BaseModelFromAttributes):
    user_id: int
    username: str


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"


class UserIdPassword(BaseModelFromAttributes):
    user_id: int
    password_hash: bytes


class User(BaseModelFromAttributes):
    username: str
    id: int
    privileges: int | None


class UserMe(BaseModelFromAttributes):
    username: str
    valid_until: datetime.datetime | None
