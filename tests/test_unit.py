from decimal import Decimal

import pytest
from pydantic import ValidationError

from auth import hash_password, verify_password
from schemas import RecordCreate, RegisterCreate, RoleUpdate


def test_argon2id_hash_and_verify():
    password = "OnlyForTests123"
    first = hash_password(password)
    second = hash_password(password)
    assert first.startswith("$argon2id$")
    assert first != second
    assert password not in first
    assert verify_password(password, first)
    assert not verify_password("IncorrectPassword", first)
    assert not verify_password(password, None)
    assert not verify_password(password, "invalid-hash")


@pytest.mark.parametrize(
    "extra", [{"role": "admin"}, {"password": "short"}, {"username": "invalid login"}]
)
def test_registration_schema_rejects_invalid_input(extra):
    data = {"name": "Test", "username": "valid", "password": "OnlyForTests123"}
    with pytest.raises(ValidationError):
        RegisterCreate.model_validate(data | extra)


@pytest.mark.parametrize("amount", [0, -1, "NaN", "Infinity", "invalid"])
def test_record_amount_validation(amount):
    with pytest.raises(ValidationError):
        RecordCreate.model_validate({"user_id": 1, "category_id": 1, "amount": amount})


def test_decimal_amount_preserved():
    record = RecordCreate.model_validate(
        {"user_id": 1, "category_id": 1, "amount": "12.34"}
    )
    assert record.amount == Decimal("12.34")


def test_role_validation():
    with pytest.raises(ValidationError):
        RoleUpdate.model_validate({"role": "superuser"})
