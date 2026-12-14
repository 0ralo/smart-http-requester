import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserCredentials(BaseModel):
    username: str = Field(min_length=1, max_length=50, pattern=r"^[^\x00-\x1f\x7f]+$")
    password_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$", repr=False)


class BaseModelFromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRegisterBody(UserCredentials): ...


class UserLoginBody(UserCredentials): ...


class UserRegisterResponse(BaseModelFromAttributes):
    user_id: int
    username: str


class AccessTokenResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: str = "Bearer"


class UserIdPassword(BaseModelFromAttributes):
    user_id: int
    password_hash: bytes = Field(repr=False)


class User(BaseModelFromAttributes):
    username: str
    id: int
    privileges: int


class UserMe(BaseModelFromAttributes):
    username: str
    valid_until: datetime.datetime | None
