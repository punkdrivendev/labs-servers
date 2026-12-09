from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

PositiveId = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


Name = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)
]


class InputSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreate(InputSchema):
    name: Name

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if "\x00" in value:
            raise ValueError("Name must not contain null characters")
        return value


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PositiveId
    name: Name
    username: str | None = None
    role: Literal["user", "auditor", "admin"]


Username = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=3,
        max_length=80,
        pattern=r"^[a-zA-Z0-9_.-]+$",
    ),
]


Password = Annotated[str, StringConstraints(strict=True, min_length=8, max_length=128)]


class RegisterCreate(UserCreate):
    username: Username
    password: Password


class LoginCreate(InputSchema):
    username: Username
    password: Password


class AuthUserDTO(UserDTO):
    username: Username
    role: Literal["user", "auditor", "admin"]


class RoleUpdate(InputSchema):
    role: Literal["user", "auditor", "admin"]
