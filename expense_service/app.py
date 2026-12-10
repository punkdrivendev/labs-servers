from datetime import UTC, datetime
from functools import wraps

import grpc
from flask import Flask, g, jsonify, request
from opentelemetry import metrics
from pydantic import ValidationError
from sqlalchemy import or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.routing import IntegerConverter

from .database import SessionLocal, engine
from .grpc_client import check_user, validate_token
from .models import Category, Record
from .rpc import dispatch_rpc
from .schemas import (
    CategoryCreate,
    CategoryDTO,
    RecordCreate,
    RecordDTO,
    RecordFilter,
    UserCreate,
    UserFilter,
)


class PositiveIdConverter(IntegerConverter):
    def __init__(self, url_map):
        super().__init__(url_map, min=1, max=2147483647)


app = Flask(__name__, static_folder=None)
expenses_created = metrics.get_meter("expense_service").create_counter(
    "app.expenses.created", description="Successfully committed expense records"
)
app.url_map.converters["id"] = PositiveIdConverter
PUBLIC_ENDPOINTS = {"liveness_check", "readiness_check"}


@app.errorhandler(grpc.RpcError)
def grpc_error(exc):
    status = exc.code()
    if status == grpc.StatusCode.UNAUTHENTICATED:
        return error_response("unauthorized", "Invalid access token", 401)
    if status == grpc.StatusCode.PERMISSION_DENIED:
        return error_response(
            "forbidden", "Access denied: insufficient privileges", 403
        )
    if status == grpc.StatusCode.INVALID_ARGUMENT:
        return invalid_request("Invalid user ID")
    return error_response("user_service_unavailable", "User Service unavailable", 503)


@app.before_request
def authenticate_request():
    if (
        request.endpoint is None
        or request.endpoint in PUBLIC_ENDPOINTS
        or request.endpoint == "rpc_endpoint"
    ):
        return None
    return authenticate_actor()


def authenticate_actor():
    authorization = request.headers.get("Authorization", "")
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return error_response("unauthorized", "Access token required", 401)
    g.authorization = f"Bearer {parts[1]}"
    result = validate_token(g.authorization)
    if (
        not result.is_valid
        or len(result.roles) != 1
        or result.roles[0] not in {"user", "auditor", "admin"}
    ):
        return error_response("unauthorized", "Invalid access token", 401)
    try:
        actor_id = int(result.user_id)
    except (ValueError, TypeError):
        return error_response("unauthorized", "Invalid access token", 401)
    if not 0 < actor_id <= 2147483647:
        return error_response("unauthorized", "Invalid access token", 401)
    g.actor_id = actor_id
    g.actor_role = result.roles[0]
    return None


def roles_required(*roles):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if g.actor_role not in roles:
                return error_response(
                    "forbidden", "Access denied: insufficient privileges", 403
                )
            return fn(*args, **kwargs)

        return wrapped

    return decorate


def error_response(code, message, status):
    return jsonify({"error": code, "message": message}), status


def invalid_request(message):
    return error_response("invalid_request", message, 400)


def validation_error(exc):
    errors = exc.errors(include_url=False, include_context=False, include_input=False)
    message = "; ".join(
        f"{'.'.join(map(str, error['loc'])) or 'body'}: {error['msg']}"
        for error in errors
    )
    return invalid_request(message)


def serialize_category(category):
    return CategoryDTO.model_validate(category).model_dump(mode="json")


def serialize_record(record):
    return RecordDTO.model_validate(record).model_dump(mode="json")


@app.get("/healthz/live")
def liveness_check():
    return jsonify({"status": "alive", "timestamp": datetime.now(UTC).isoformat()})


@app.get("/healthz/ready")
def readiness_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return jsonify(
            {
                "status": "not_ready",
                "database": "disconnected",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ), 503

    return jsonify(
        {
            "status": "ready",
            "database": "connected",
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ), 200


@app.get("/category")
def list_categories():
    try:
        filters = UserFilter.model_validate(request.args.to_dict())
    except ValidationError as exc:
        return validation_error(exc)

    user_id = filters.user_id
    if g.actor_role == "user":
        if user_id is not None and user_id != g.actor_id:
            return error_response("user_not_found", "User not found", 404)
        user_id = g.actor_id
    query = select(Category).order_by(Category.id)
    with SessionLocal() as session:
        if user_id is not None:
            if not check_user(user_id, g.authorization):
                return error_response("user_not_found", "User not found", 404)
            query = query.where(
                or_(Category.user_id.is_(None), Category.user_id == user_id)
            )
        categories = session.scalars(query).all()
        return jsonify([serialize_category(category) for category in categories]), 200


@app.post("/category")
@roles_required("user", "admin")
def create_category():
    try:
        data = CategoryCreate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)
    owner_id = data.user_id if data.user_id is not None else g.actor_id
    if g.actor_role == "user" and owner_id != g.actor_id:
        return error_response("user_not_found", "User not found", 404)
    with SessionLocal() as session:
        if not check_user(owner_id, g.authorization):
            return error_response("user_not_found", "User not found", 404)
        category = Category(name=data.name, user_id=owner_id)
        session.add(category)
        session.commit()
        return jsonify(serialize_category(category)), 201


@app.post("/category/global")
@roles_required("admin")
def create_global_category():
    try:
        data = UserCreate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)
    with SessionLocal() as session:
        category = Category(name=data.name, user_id=None)
        session.add(category)
        session.commit()
        return jsonify(serialize_category(category)), 201


@app.delete("/category/<id:category_id>")
@roles_required("user", "admin")
def delete_category(category_id):
    try:
        filters = UserFilter.model_validate(request.args.to_dict())
    except ValidationError as exc:
        return validation_error(exc)
    if g.actor_role == "user" and filters.user_id not in (None, g.actor_id):
        return error_response("category_not_found", "Category not found", 404)
    with SessionLocal() as session:
        category = session.get(Category, category_id)
        if category is None:
            return error_response("category_not_found", "Category not found", 404)
        if g.actor_role == "user":
            if category.user_id is None:
                return error_response(
                    "forbidden", "Only admin may delete global categories", 403
                )
            if category.user_id != g.actor_id:
                return error_response("category_not_found", "Category not found", 404)
        session.delete(category)
        session.commit()
        return "", 204


@app.post("/record")
def create_record():
    return create_record_data(request.get_json(silent=True))


@roles_required("user", "admin")
def create_record_data(payload):
    try:
        data = RecordCreate.model_validate(payload)
    except ValidationError as exc:
        return validation_error(exc)

    if g.actor_role == "user" and data.user_id != g.actor_id:
        return error_response("user_not_found", "User not found", 404)
    with SessionLocal() as session:
        if not check_user(data.user_id, g.authorization):
            return error_response("user_not_found", "User not found", 404)
        category = session.get(Category, data.category_id)
        if category is None:
            return error_response("category_not_found", "Category not found", 404)
        if category.user_id is not None and category.user_id != data.user_id:
            if g.actor_role == "user":
                return error_response("category_not_found", "Category not found", 404)
            return invalid_request("Category belongs to another user")

        record = Record(**data.model_dump())
        session.add(record)
        session.commit()
        expenses_created.add(1)
        return jsonify(serialize_record(record)), 201


@app.get("/record/<id:record_id>")
def get_record(record_id):
    with SessionLocal() as session:
        record = session.get(Record, record_id)
        if record is None or (g.actor_role == "user" and record.user_id != g.actor_id):
            return error_response("record_not_found", "Record not found", 404)
        return jsonify(serialize_record(record)), 200


@app.delete("/record/<id:record_id>")
@roles_required("user", "admin")
def delete_record(record_id):
    with SessionLocal() as session:
        record = session.get(Record, record_id)
        if record is None or (g.actor_role == "user" and record.user_id != g.actor_id):
            return error_response("record_not_found", "Record not found", 404)
        session.delete(record)
        session.commit()
        return "", 204


@app.get("/record")
def filter_records():
    user_id = request.args.get("user_id")
    category_id = request.args.get("category_id")

    if user_id is None and category_id is None:
        return invalid_request(
            "At least one query parameter ('user_id' or 'category_id') "
            "is required for filtration"
        )

    try:
        filters = RecordFilter.model_validate(
            {
                key: request.args[key]
                for key in ("user_id", "category_id")
                if key in request.args
            }
        )
    except ValidationError as exc:
        return validation_error(exc)

    user_id = filters.user_id
    category_id = filters.category_id
    if g.actor_role == "user":
        if user_id is not None and user_id != g.actor_id:
            return error_response("user_not_found", "User not found", 404)
        user_id = g.actor_id

    query = select(Record).order_by(Record.id)
    if user_id is not None:
        query = query.where(Record.user_id == user_id)
    if category_id is not None:
        query = query.where(Record.category_id == category_id)

    with SessionLocal() as session:
        if g.actor_role == "user" and category_id is not None:
            category = session.get(Category, category_id)
            if category is not None and category.user_id not in (None, g.actor_id):
                return error_response("category_not_found", "Category not found", 404)
        records = session.scalars(query).all()
        return jsonify([serialize_record(record) for record in records]), 200


@app.post("/rpc")
def rpc_endpoint():
    return dispatch_rpc(
        request.get_data(),
        authenticate_actor,
        create_record_data,
        get_record,
        grpc_error,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
