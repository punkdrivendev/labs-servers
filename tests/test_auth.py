from datetime import UTC, datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token, decode_token
from sqlalchemy import select

from auth import verify_password


def test_healthcheck_is_public(client):
    live = client.get("/healthz/live")
    ready = client.get("/healthz/ready")
    assert live.status_code == ready.status_code == 200
    assert live.json["status"] == "alive"
    assert ready.json["database"] == "connected"
    assert ready.json["status"] == "ready"
    for response in (live, ready):
        timestamp = datetime.fromisoformat(response.json["timestamp"])
        assert timestamp.utcoffset() == timedelta(0)
        assert abs((datetime.now(UTC) - timestamp).total_seconds()) < 10


@pytest.mark.freeze_time("2026-10-05 12:00:00")
def test_frozen_liveness_timestamp(client):
    response = client.get("/healthz/live")
    assert response.status_code == 200
    assert response.json["timestamp"] == "2026-10-05T12:00:00+00:00"


def test_register_and_login(client, test_app):
    from database import SessionLocal
    from models import User

    payload = {"name": "Example", "username": "example", "password": "OnlyForTests123"}
    response = client.post("/register", json=payload)
    assert response.status_code == 201
    assert response.json["role"] == "user"
    assert "password" not in response.json and "password_hash" not in response.json
    user_id = response.json["id"]
    with SessionLocal() as session:
        user = session.scalar(select(User).where(User.id == user_id))
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password(payload["password"], user.password_hash)
    assert client.post("/register", json=payload).status_code == 409
    response = client.post(
        "/login",
        json={"username": payload["username"], "password": payload["password"]},
    )
    assert response.status_code == 200
    token = response.json["access_token"]
    with test_app.app_context():
        claims = decode_token(token)
    assert claims["sub"] == str(user_id)
    assert claims["roles"] == ["user"]
    assert claims["exp"] - claims["iat"] == 3600
    assert (
        client.get(
            f"/user/{user_id}", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 200
    )
    for credentials in [
        {"username": "example", "password": "WrongPassword123"},
        {"username": "unknown", "password": payload["password"]},
    ]:
        response = client.post("/login", json=credentials)
        assert response.status_code == 401
        assert response.json["error"] == "unauthorized"


def test_register_rejects_admin_role(client):
    response = client.post(
        "/register",
        json={
            "name": "Fake Admin",
            "username": "fakeadmin",
            "password": "OnlyForTests123",
            "role": "admin",
        },
    )
    assert response.status_code == 400
    assert response.json["error"] == "invalid_request"


@pytest.mark.parametrize(
    "path", ["/users", "/user/1", "/category", "/record/1", "/record?user_id=1"]
)
def test_missing_token(client, path):
    response = client.get(path)
    assert response.status_code == 401
    assert response.json["error"] == "unauthorized"


def test_invalid_token(client):
    response = client.get(
        "/users", headers={"Authorization": "Bearer invalid.token.value"}
    )
    assert response.status_code == 401


def test_expired_token(client, test_app, actors):
    with test_app.app_context():
        token = create_access_token(
            identity=str(actors["alice"]["id"]),
            additional_claims={"roles": ["user"]},
            expires_delta=timedelta(seconds=-1),
        )
    assert (
        client.get(
            "/category", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 401
    )


def test_role_change_invalidates_old_token(client, actors):
    alice, admin = actors["alice"], actors["admin"]
    response = client.patch(
        f"/user/{alice['id']}/role", json={"role": "auditor"}, headers=admin["headers"]
    )
    assert response.status_code == 200
    assert client.get("/category", headers=alice["headers"]).status_code == 401
    login = client.post(
        "/login", json={"username": "alice", "password": "OnlyForTests123"}
    )
    assert login.status_code == 200
    assert (
        client.get(
            "/users", headers={"Authorization": f"Bearer {login.json['access_token']}"}
        ).status_code
        == 200
    )


def test_deleted_account_token_rejected(client, actors):
    alice, admin = actors["alice"], actors["admin"]
    assert (
        client.delete(f"/user/{alice['id']}", headers=admin["headers"]).status_code
        == 204
    )
    assert client.get("/category", headers=alice["headers"]).status_code == 401
