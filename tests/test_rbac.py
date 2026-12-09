from decimal import Decimal

import pytest


def test_profile_access(client, actors):
    alice, bob = actors["alice"], actors["bob"]
    assert (
        client.get(f"/user/{alice['id']}", headers=alice["headers"]).status_code == 200
    )
    assert client.get(f"/user/{bob['id']}", headers=alice["headers"]).status_code == 404
    assert client.get("/users", headers=alice["headers"]).status_code == 403
    for name in ("auditor", "admin"):
        headers = actors[name]["headers"]
        response = client.get("/users", headers=headers)
        assert response.status_code == 200
        assert {item["id"] for item in response.json} == {
            actor["id"] for actor in actors.values()
        }
        assert all("password_hash" not in item for item in response.json)
        assert client.get(f"/user/{bob['id']}", headers=headers).status_code == 200


@pytest.mark.parametrize("actor", ["alice", "auditor"])
def test_admin_only_routes(client, actors, actor):
    headers = actors[actor]["headers"]
    bob_id = actors["bob"]["id"]
    assert (
        client.post(
            "/category/global", json={"name": "Global"}, headers=headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/user",
            json={"name": "New", "username": "newuser", "password": "OnlyForTests123"},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/user/{bob_id}/role", json={"role": "admin"}, headers=headers
        ).status_code
        == 403
    )
    assert client.delete(f"/user/{bob_id}", headers=headers).status_code == 403


@pytest.fixture
def resources(client, actors):
    def create(path, actor, payload):
        response = client.post(path, headers=actors[actor]["headers"], json=payload)
        assert response.status_code == 201, response.json
        return response.json["id"]

    alice_id = actors["alice"]["id"]
    bob_id = actors["bob"]["id"]
    global_id = create("/category/global", "admin", {"name": "Global"})
    alice_cat = create("/category", "alice", {"name": "Alice private"})
    bob_cat = create("/category", "bob", {"name": "Bob private"})
    alice_record = create(
        "/record",
        "alice",
        {"user_id": alice_id, "category_id": alice_cat, "amount": "12.34"},
    )
    bob_record = create(
        "/record", "bob", {"user_id": bob_id, "category_id": bob_cat, "amount": "45.67"}
    )
    alice_global = create(
        "/record",
        "alice",
        {"user_id": alice_id, "category_id": global_id, "amount": "10.00"},
    )
    bob_global = create(
        "/record",
        "bob",
        {"user_id": bob_id, "category_id": global_id, "amount": "20.00"},
    )
    return {
        "global": global_id,
        "alice_cat": alice_cat,
        "bob_cat": bob_cat,
        "alice_record": alice_record,
        "bob_record": bob_record,
        "alice_global": alice_global,
        "bob_global": bob_global,
    }


def test_category_visibility_and_ownership(client, actors, resources):
    alice, bob = actors["alice"], actors["bob"]
    for actor, own in [(alice, "alice_cat"), (bob, "bob_cat")]:
        response = client.get("/category", headers=actor["headers"])
        assert response.status_code == 200
        assert {cat["id"] for cat in response.json} == {
            resources["global"],
            resources[own],
        }
    for name in ("admin", "auditor"):
        response = client.get("/category", headers=actors[name]["headers"])
        assert response.status_code == 200
        assert {cat["id"] for cat in response.json} == {
            resources["global"],
            resources["alice_cat"],
            resources["bob_cat"],
        }
    assert (
        client.get(
            f"/category?user_id={bob['id']}", headers=alice["headers"]
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/category",
            json={"name": "Foreign", "user_id": bob["id"]},
            headers=alice["headers"],
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/category/{resources['bob_cat']}", headers=alice["headers"]
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/category/{resources['global']}", headers=alice["headers"]
        ).status_code
        == 403
    )


def test_record_ownership_and_filtering(client, actors, resources):
    alice, bob = actors["alice"], actors["bob"]
    headers = alice["headers"]
    response = client.get(f"/record/{resources['alice_record']}", headers=headers)
    assert response.status_code == 200
    assert Decimal(str(response.json["amount"])) == Decimal("12.34")
    assert (
        client.get(f"/record/{resources['bob_record']}", headers=headers).status_code
        == 404
    )
    assert (
        client.delete(f"/record/{resources['bob_record']}", headers=headers).status_code
        == 404
    )
    assert (
        client.post(
            "/record",
            json={
                "user_id": bob["id"],
                "category_id": resources["global"],
                "amount": 1,
            },
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/record",
            json={
                "user_id": alice["id"],
                "category_id": resources["bob_cat"],
                "amount": 1,
            },
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.get(f"/record?user_id={bob['id']}", headers=headers).status_code == 404
    )
    response = client.get(f"/record?category_id={resources['global']}", headers=headers)
    assert response.status_code == 200
    assert [r["id"] for r in response.json] == [resources["alice_global"]]
    response = client.get(f"/record?user_id={alice['id']}", headers=headers)
    assert response.status_code == 200
    assert {r["id"] for r in response.json} == {
        resources["alice_record"],
        resources["alice_global"],
    }
    assert client.get("/record", headers=headers).status_code == 400
    assert client.get("/record?user_id=abc", headers=headers).status_code == 400
    assert (
        client.delete(
            f"/record/{resources['alice_record']}", headers=headers
        ).status_code
        == 204
    )
    assert (
        client.get(f"/record/{resources['alice_record']}", headers=headers).status_code
        == 404
    )


def test_auditor_read_only(client, actors, resources):
    headers = actors["auditor"]["headers"]
    bob_id = actors["bob"]["id"]
    assert (
        client.get(f"/record/{resources['bob_record']}", headers=headers).status_code
        == 200
    )
    response = client.get(f"/record?category_id={resources['global']}", headers=headers)
    assert response.status_code == 200
    assert {r["id"] for r in response.json} == {
        resources["alice_global"],
        resources["bob_global"],
    }
    assert (
        client.post(
            "/record",
            json={"user_id": bob_id, "category_id": resources["global"], "amount": 1},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/record/{resources['bob_record']}", headers=headers).status_code
        == 403
    )
    assert (
        client.post(
            "/category", json={"name": "Forbidden"}, headers=headers
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/category/{resources['bob_cat']}", headers=headers).status_code
        == 403
    )


def test_admin_full_access_and_cascade(client, actors, resources):
    headers = actors["admin"]["headers"]
    bob_id = actors["bob"]["id"]
    response = client.post(
        "/record",
        json={"user_id": bob_id, "category_id": resources["global"], "amount": "1.50"},
        headers=headers,
    )
    assert response.status_code == 201
    assert (
        client.delete(f"/record/{response.json['id']}", headers=headers).status_code
        == 204
    )
    assert (
        client.delete(f"/category/{resources['global']}", headers=headers).status_code
        == 204
    )
    for key in ("alice_global", "bob_global"):
        assert (
            client.get(f"/record/{resources[key]}", headers=headers).status_code == 404
        )
    assert client.delete(f"/user/{bob_id}", headers=headers).status_code == 204
    assert (
        client.get(f"/record/{resources['bob_record']}", headers=headers).status_code
        == 404
    )
    response = client.get("/category", headers=headers)
    assert response.status_code == 200
    assert resources["bob_cat"] not in {cat["id"] for cat in response.json}
