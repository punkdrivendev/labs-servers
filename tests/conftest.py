import os
import secrets
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from auth import hash_password

ROOT = Path(__file__).resolve().parents[1]
TEST_PASSWORD = "OnlyForTests123"


@pytest.fixture(scope="session")
def test_app():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to the dedicated expense_test database")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or parsed.database != "expense_test":
        pytest.fail("Refusing to run integration tests outside PostgreSQL expense_test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url)
        patch.setenv("JWT_SECRET_KEY", secrets.token_hex(32))
        from app import app
        from database import engine

        if engine.url != parsed:
            pytest.fail(
                "Application engine is not connected to the dedicated test database"
            )
        with engine.connect() as connection:
            if connection.scalar(text("SELECT current_database()")) != "expense_test":
                pytest.fail("Unexpected database; refusing to run integration tests")
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        command.upgrade(config, "head")
        patch.setitem(app.config, "TESTING", True)
        try:
            yield app
        finally:
            engine.dispose()


@pytest.fixture
def client(test_app):
    from database import engine

    def clean():
        with engine.begin() as connection:
            if connection.scalar(text("SELECT current_database()")) != "expense_test":
                pytest.fail("Refusing to truncate non-test database")
            connection.execute(
                text("TRUNCATE records, categories, users RESTART IDENTITY")
            )

    clean()
    try:
        yield test_app.test_client()
    finally:
        clean()


@pytest.fixture(scope="session")
def test_password_hash():
    return hash_password(TEST_PASSWORD)


@pytest.fixture
def actors(client, test_password_hash):
    from database import SessionLocal
    from models import User

    result = {}
    with SessionLocal() as session:
        for username, role in [
            ("alice", "user"),
            ("bob", "user"),
            ("auditor", "auditor"),
            ("admin", "admin"),
        ]:
            user = User(
                name=username,
                username=username,
                password_hash=test_password_hash,
                role=role,
            )
            session.add(user)
            session.flush()
            result[username] = {"id": user.id, "role": role}
        session.commit()
    for username, actor in result.items():
        response = client.post(
            "/login", json={"username": username, "password": TEST_PASSWORD}
        )
        assert response.status_code == 200, response.get_json()
        actor["token"] = response.get_json()["access_token"]
        actor["headers"] = {"Authorization": f"Bearer {actor['token']}"}
    return result
