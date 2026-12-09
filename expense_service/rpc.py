"""JSON-RPC 2.0 transport for Expense Service operations."""

import json
import math

import grpc
from flask import current_app, jsonify

ERRORS = {
    -32700: "Parse error",
    -32600: "Invalid Request",
    -32601: "Method not found",
    -32602: "Invalid params",
    -32603: "Internal error",
    -32001: "Unauthorized",
    -32003: "Forbidden",
    -32004: "Not found",
    -32009: "Conflict",
    -32053: "Service unavailable",
}


def error(code, request_id=None, data=None):
    detail = {"code": code, "message": ERRORS[code]}
    if data is not None:
        detail["data"] = data
    return {"jsonrpc": "2.0", "error": detail, "id": request_id}


def valid_id(value):
    return (
        value is None
        or isinstance(value, str)
        or type(value) is int
        or (type(value) is float and math.isfinite(value))
    )


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def rest_result(response, request_id, method):
    response = current_app.make_response(response)
    payload = response.get_json(silent=True)
    status = response.status_code
    if 200 <= status < 300:
        result = payload
        if method == "create_record":
            result = {"record_id": payload["id"], "status": "created"}
        return {"jsonrpc": "2.0", "result": result, "id": request_id}
    code = {
        400: -32602,
        401: -32001,
        403: -32003,
        404: -32004,
        409: -32009,
        503: -32053,
    }.get(status, -32603)
    return error(code, request_id, payload if status < 500 else None)


def normalize_params(params, names):
    if isinstance(params, dict):
        return params
    if isinstance(params, list) and len(params) == len(names):
        return dict(zip(names, params, strict=True))
    raise ValueError("Invalid method parameters")


def dispatch_one(item, authenticate, create_record, get_record, grpc_error):
    if not isinstance(item, dict):
        return error(-32600)
    request_id = item.get("id")
    if (
        item.get("jsonrpc") != "2.0"
        or not isinstance(item.get("method"), str)
        or not valid_id(request_id)
    ):
        return error(-32600)
    notification = "id" not in item
    method = item["method"]
    params = item.get("params", {})
    try:
        if method not in {"create_record", "get_record"}:
            result = error(-32601, request_id)
        else:
            auth_failure = authenticate()
            if auth_failure is not None:
                result = rest_result(auth_failure, request_id, method)
            elif method == "create_record":
                values = normalize_params(params, ("user_id", "category_id", "amount"))
                result = rest_result(create_record(values), request_id, method)
            else:
                values = normalize_params(params, ("record_id",))
                record_id = values.get("record_id")
                if (
                    set(values) != {"record_id"}
                    or type(record_id) is not int
                    or not 0 < record_id <= 2147483647
                ):
                    result = error(-32602, request_id)
                else:
                    result = rest_result(get_record(record_id), request_id, method)
    except grpc.RpcError as exc:
        result = rest_result(grpc_error(exc), request_id, method)
    except ValueError:
        result = error(-32602, request_id)
    except Exception:
        current_app.logger.exception("JSON-RPC operation failed")
        result = error(-32603, request_id)
    return None if notification else result


def dispatch_rpc(raw, authenticate, create_record, get_record, grpc_error):
    try:
        payload = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        return jsonify(error(-32700))

    def dispatch(item):
        return dispatch_one(item, authenticate, create_record, get_record, grpc_error)

    if isinstance(payload, list):
        if not payload:
            return jsonify(error(-32600))
        responses = []
        for item in payload:
            response = dispatch(item)
            if response is not None:
                responses.append(response)
        return jsonify(responses) if responses else ("", 204)
    response = dispatch(payload)
    return jsonify(response) if response is not None else ("", 204)
