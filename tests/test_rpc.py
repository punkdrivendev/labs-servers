import pytest
from conftest import EXPENSE_URL, http


def rpc(method, params=None, request_id=1):
    return {
        "jsonrpc": "2.0",
        "method": method,
        "params": params if params is not None else {},
        "id": request_id,
    }


def test_single_and_batch(expense_data):
    d = expense_data
    alice = d["alice"]
    params = {"user_id": alice["id"], "category_id": d["global"]["id"], "amount": 100}
    status, result = http(
        EXPENSE_URL, "/rpc", "POST", rpc("create_record", params), alice["token"]
    )
    assert (
        status == 200 and result["id"] == 1 and result["result"]["status"] == "created"
    )
    record_id = result["result"]["record_id"]
    status, result = http(
        EXPENSE_URL,
        "/rpc",
        "POST",
        [
            rpc("get_record", [record_id], "read"),
            rpc("create_record", params, 2),
            rpc("missing", {}, 3),
        ],
        alice["token"],
    )
    assert status == 200
    by_id = {r["id"]: r for r in result}
    assert by_id["read"]["result"]["id"] == record_id
    assert by_id[2]["result"]["status"] == "created"
    assert by_id[3]["error"]["code"] == -32601


@pytest.mark.parametrize(
    "payload,code",
    [
        ([], -32600),
        ({"method": "get_record", "id": 1}, -32600),
        (rpc("missing"), -32601),
        (rpc("create_record"), -32602),
    ],
)
def test_rpc_errors(payload, code, admin):
    status, result = http(EXPENSE_URL, "/rpc", "POST", payload, admin)
    assert status == 200 and result["error"]["code"] == code


def test_parse_error(services_ready):
    status, result = http(EXPENSE_URL, "/rpc", "POST", raw=b"{")
    assert status == 200 and result["error"]["code"] == -32700


def test_rpc_authorization(expense_data):
    d = expense_data
    request = rpc("get_record", {"record_id": d["alice_record"]["id"]})
    assert http(EXPENSE_URL, "/rpc", "POST", request)[1]["error"]["code"] == -32001
    assert (
        http(EXPENSE_URL, "/rpc", "POST", request, d["bob"]["token"])[1]["error"][
            "code"
        ]
        == -32004
    )
    params = {
        "user_id": d["alice"]["id"],
        "category_id": d["global"]["id"],
        "amount": 5,
    }
    assert (
        http(
            EXPENSE_URL,
            "/rpc",
            "POST",
            rpc("create_record", params),
            d["auditor"]["token"],
        )[1]["error"]["code"]
        == -32003
    )


def test_notification(expense_data):
    d = expense_data
    request = rpc("get_record", {"record_id": d["alice_record"]["id"]})
    del request["id"]
    assert http(EXPENSE_URL, "/rpc", "POST", request, d["alice"]["token"]) == (
        204,
        None,
    )
    status, result = http(
        EXPENSE_URL,
        "/rpc",
        "POST",
        [request, rpc("get_record", [d["alice_record"]["id"]], 9)],
        d["alice"]["token"],
    )
    assert status == 200 and len(result) == 1 and result[0]["id"] == 9
