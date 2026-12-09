from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
)

PositiveId = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Name = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)
]
Amount = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]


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


class CategoryCreate(UserCreate):
    user_id: PositiveId | None = None


class RecordCreate(InputSchema):
    user_id: PositiveId
    category_id: PositiveId
    amount: Amount


class UserFilter(InputSchema):
    user_id: PositiveId | None = None

    @field_validator("user_id", "category_id", mode="before", check_fields=False)
    @classmethod
    def parse_id(cls, value):
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError as exc:
                raise ValueError("Filter parameters must be positive integers") from exc
        return value


class RecordFilter(UserFilter):
    category_id: PositiveId | None = None


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PositiveId
    name: Name
    username: str | None = None
    role: Literal["user", "auditor", "admin"]


class CategoryDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PositiveId
    name: Name
    user_id: PositiveId | None = None


class RecordDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: PositiveId
    user_id: PositiveId
    category_id: PositiveId
    created_at: AwareDatetime
    amount: Amount

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat()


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
