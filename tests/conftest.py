import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

USER_URL = "http://127.0.0.1:18082"
EXPENSE_URL = "http://127.0.0.1:18081"
GRPC_ADDRESS = "127.0.0.1:15051"
PASSWORD = "Lab5TestPassword123"


def http(base, path, method="GET", body=None, token=None, raw=None):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    data = (
        raw
        if raw is not None
        else (json.dumps(body).encode() if body is not None else None)
    )
    request = Request(base + path, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=15) as response:
            status, content = response.status, response.read()
    except HTTPError as exc:
        status, content = exc.code, exc.read()
    return status, json.loads(content) if content else None


def login(username, password=PASSWORD):
    status, result = http(
        USER_URL, "/login", "POST", {"username": username, "password": password}
    )
    assert status == 200, (status, result)
    return result["access_token"]


def register(prefix):
    username = f"{prefix}_{uuid4().hex[:12]}"
    status, result = http(
        USER_URL,
        "/register",
        "POST",
        {
            "name": prefix,
            "username": username,
            "password": PASSWORD,
        },
    )
    assert status == 201, (status, result)
    assert result["role"] == "user"
    return {"id": result["id"], "username": username, "token": login(username)}


@pytest.fixture(scope="session")
def services_ready():
    for base in (USER_URL, EXPENSE_URL):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                status, result = http(base, "/healthz/ready")
                if status == 200 and result["status"] == "ready":
                    break
            except (URLError, OSError):
                pass
            time.sleep(1)
        else:
            pytest.fail(f"Service not ready: {base}")


@pytest.fixture(scope="session")
def admin(services_ready):
    return login("testadmin")


@pytest.fixture
def actors(admin):
    users = [register(prefix) for prefix in ("alice", "bob", "auditor")]
    alice, bob, auditor = users
    old_auditor_token = auditor["token"]
    try:
        status, result = http(
            USER_URL, f"/user/{auditor['id']}/role", "PATCH", {"role": "auditor"}, admin
        )
        assert status == 200 and result["role"] == "auditor"
        auditor["token"] = login(auditor["username"])
        yield {
            "alice": alice,
            "bob": bob,
            "auditor": auditor,
            "old_auditor_token": old_auditor_token,
            "admin": admin,
        }
    finally:
        for user in users:
            status, _ = http(USER_URL, f"/user/{user['id']}", "DELETE", token=admin)
            assert status in (204, 404)


@pytest.fixture
def expense_data(actors):
    alice, bob = actors["alice"], actors["bob"]
    status, global_category = http(
        EXPENSE_URL,
        "/category/global",
        "POST",
        {"name": "Test global"},
        actors["admin"],
    )
    assert status == 201
    try:
        status, private_category = http(
            EXPENSE_URL, "/category", "POST", {"name": "Test private"}, alice["token"]
        )
        assert status == 201
        records = []
        for user, category in ((alice, private_category), (bob, global_category)):
            status, record = http(
                EXPENSE_URL,
                "/record",
                "POST",
                {
                    "user_id": user["id"],
                    "category_id": category["id"],
                    "amount": "12.50",
                },
                user["token"],
            )
            assert status == 201, (status, record)
            records.append(record)
        yield {
            **actors,
            "global": global_category,
            "private": private_category,
            "alice_record": records[0],
            "bob_record": records[1],
        }
    finally:
        status, _ = http(
            EXPENSE_URL,
            f"/category/{global_category['id']}",
            "DELETE",
            token=actors["admin"],
        )
        assert status == 204
