from decimal import Decimal

import grpc
import pytest
from conftest import EXPENSE_URL, GRPC_ADDRESS, PASSWORD, USER_URL, http

from proto import auth_pb2, auth_pb2_grpc
from user_service.auth import hash_password, verify_password


def test_argon2id():
    hashed = hash_password(PASSWORD)
    assert hashed.startswith("$argon2id$") and hashed != PASSWORD
    assert verify_password(PASSWORD, hashed)
    assert not verify_password("wrong password", hashed)


@pytest.mark.parametrize("base", [USER_URL, EXPENSE_URL])
def test_healthchecks(base, services_ready):
    assert http(base, "/healthz/live")[1]["status"] == "alive"
    assert http(base, "/healthz/ready")[1]["database"] == "connected"


@pytest.mark.parametrize(
    "base,path",
    [
        (USER_URL, "/users"),
        (EXPENSE_URL, "/category"),
        (EXPENSE_URL, "/record?user_id=1"),
    ],
)
def test_missing_token(base, path, services_ready):
    assert http(base, path)[0] == 401


def test_registration_and_rbac(actors):
    alice, auditor = actors["alice"], actors["auditor"]
    assert http(USER_URL, "/users", token=alice["token"])[0] == 403
    assert http(USER_URL, "/users", token=auditor["token"])[0] == 200
    assert http(USER_URL, f"/user/{alice['id']}", token=alice["token"])[0] == 200
    assert (
        http(USER_URL, f"/user/{actors['bob']['id']}", token=alice["token"])[0] == 404
    )
    assert http(USER_URL, "/users", token=actors["old_auditor_token"])[0] == 401
    assert (
        http(
            USER_URL,
            "/login",
            "POST",
            {"username": alice["username"], "password": "WrongPassword123"},
        )[0]
        == 401
    )
    assert (
        http(
            USER_URL,
            "/register",
            "POST",
            {
                "name": "Bad",
                "username": "invalid_admin",
                "password": PASSWORD,
                "role": "admin",
            },
        )[0]
        == 400
    )


def test_grpc_metadata_and_roles(actors):
    alice, bob, auditor = actors["alice"], actors["bob"], actors["auditor"]
    with grpc.insecure_channel(GRPC_ADDRESS) as channel:
        stub = auth_pb2_grpc.AuthServiceStub(channel)

        def metadata(token):
            return (("authorization", f"Bearer {token}"),)

        for user, role in ((alice, "user"), (auditor, "auditor")):
            result = stub.ValidateToken(
                auth_pb2.ValidateTokenRequest(),
                metadata=metadata(user["token"]),
                timeout=5,
            )
            assert (
                result.is_valid
                and result.user_id == str(user["id"])
                and list(result.roles) == [role]
            )
        for md in ((), metadata("invalid"), metadata(actors["old_auditor_token"])):
            with pytest.raises(grpc.RpcError) as exc:
                stub.ValidateToken(
                    auth_pb2.ValidateTokenRequest(), metadata=md, timeout=5
                )
            assert exc.value.code() == grpc.StatusCode.UNAUTHENTICATED
        assert stub.CheckUser(
            auth_pb2.CheckUserRequest(user_id=alice["id"]),
            metadata=metadata(alice["token"]),
            timeout=5,
        ).exists
        with pytest.raises(grpc.RpcError) as exc:
            stub.CheckUser(
                auth_pb2.CheckUserRequest(user_id=bob["id"]),
                metadata=metadata(alice["token"]),
                timeout=5,
            )
        assert exc.value.code() == grpc.StatusCode.PERMISSION_DENIED
        assert stub.CheckUser(
            auth_pb2.CheckUserRequest(user_id=bob["id"]),
            metadata=metadata(actors["admin"]),
            timeout=5,
        ).exists


def test_expense_ownership(expense_data):
    d = expense_data
    alice, bob, auditor = d["alice"], d["bob"], d["auditor"]
    status, categories = http(EXPENSE_URL, "/category", token=bob["token"])
    assert status == 200
    assert d["private"]["id"] not in {c["id"] for c in categories}
    assert d["global"]["id"] in {c["id"] for c in categories}
    status, record = http(
        EXPENSE_URL, f"/record/{d['alice_record']['id']}", token=alice["token"]
    )
    assert status == 200 and Decimal(record["amount"]) == Decimal("12.50")
    assert (
        http(EXPENSE_URL, f"/record/{d['alice_record']['id']}", token=bob["token"])[0]
        == 404
    )
    assert (
        http(EXPENSE_URL, f"/record/{d['alice_record']['id']}", token=auditor["token"])[
            0
        ]
        == 200
    )
    assert (
        http(
            EXPENSE_URL,
            "/record",
            "POST",
            {"user_id": bob["id"], "category_id": d["global"]["id"], "amount": 2},
            alice["token"],
        )[0]
        == 404
    )
    assert (
        http(
            EXPENSE_URL,
            "/record",
            "POST",
            {"user_id": bob["id"], "category_id": d["global"]["id"], "amount": 2},
            auditor["token"],
        )[0]
        == 403
    )
    assert (
        http(
            EXPENSE_URL,
            "/record",
            "POST",
            {"user_id": 2147483647, "category_id": d["global"]["id"], "amount": 2},
            d["admin"],
        )[0]
        == 404
    )


def test_cross_service_cascade(expense_data):
    d = expense_data
    alice, bob, admin = d["alice"], d["bob"], d["admin"]
    assert http(USER_URL, f"/user/{alice['id']}", "DELETE", token=admin)[0] == 204
    assert http(EXPENSE_URL, f"/record?user_id={alice['id']}", token=admin) == (200, [])
    assert (
        http(EXPENSE_URL, f"/record/{d['alice_record']['id']}", token=admin)[0] == 404
    )
    assert (
        http(EXPENSE_URL, f"/record/{d['bob_record']['id']}", token=bob["token"])[0]
        == 200
    )
    status, categories = http(EXPENSE_URL, "/category", token=admin)
    assert status == 200 and d["private"]["id"] not in {c["id"] for c in categories}
    assert d["global"]["id"] in {c["id"] for c in categories}
    assert http(EXPENSE_URL, "/category", token=alice["token"])[0] == 401
