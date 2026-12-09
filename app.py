from datetime import UTC, datetime

import click
from flask import Flask, g, jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request
from pydantic import ValidationError
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.routing import IntegerConverter

from auth import (
    hash_password,
    init_auth,
    issue_access_token,
    roles_required,
    verify_password,
)
from database import SessionLocal, engine
from models import Category, Record, User
from schemas import (
    AuthUserDTO,
    CategoryCreate,
    CategoryDTO,
    LoginCreate,
    RecordCreate,
    RecordDTO,
    RecordFilter,
    RegisterCreate,
    RoleUpdate,
    UserCreate,
    UserDTO,
    UserFilter,
)


class PositiveIdConverter(IntegerConverter):
    def __init__(self, url_map):
        super().__init__(url_map, min=1, max=2147483647)


app = Flask(__name__, static_folder=None)
app.url_map.converters["id"] = PositiveIdConverter
jwt = init_auth(app)


PUBLIC_ENDPOINTS = {"liveness_check", "readiness_check", "register", "login"}


@app.before_request
def authenticate_request():
    if request.endpoint is None or request.endpoint in PUBLIC_ENDPOINTS:
        return None
    verify_jwt_in_request()
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return error_response("unauthorized", "Invalid access token", 401)
    if not 0 < user_id <= 2147483647:
        return error_response("unauthorized", "Invalid access token", 401)
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if (
            user is None
            or not user.password_hash
            or user.role not in {"user", "auditor", "admin"}
            or get_jwt().get("roles") != [user.role]
        ):
            return error_response("unauthorized", "Access token no longer valid", 401)
        g.actor_id = user.id
        g.actor_role = user.role
    return None


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--name", prompt=True)
@click.password_option()
def create_admin(username, name, password):
    """Create an administrator from the trusted server console."""
    try:
        data = RegisterCreate.model_validate(
            {"username": username, "name": name, "password": password}
        )
    except ValidationError as exc:
        raise click.ClickException("Invalid username, name or password") from exc
    with SessionLocal() as session:
        admin = User(
            username=data.username,
            name=data.name,
            password_hash=hash_password(data.password),
            role="admin",
        )
        session.add(admin)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise click.ClickException(
                "Could not create admin; username may already exist"
            ) from exc
        click.echo(f"Administrator created: {admin.username} (id={admin.id})")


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


def serialize_user(user):
    return UserDTO.model_validate(user).model_dump(mode="json")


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


@app.post("/register")
def register():
    return register_user()


def register_user():
    try:
        data = RegisterCreate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)

    with SessionLocal() as session:
        user = User(
            name=data.name,
            username=data.username,
            password_hash=hash_password(data.password),
            role="user",
        )
        session.add(user)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            if (
                getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                == "uq_users_username"
            ):
                return error_response("username_taken", "Username already exists", 409)
            raise
        return jsonify(AuthUserDTO.model_validate(user).model_dump(mode="json")), 201


@app.post("/login")
def login():
    try:
        data = LoginCreate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)

    with SessionLocal() as session:
        user = session.scalar(select(User).where(User.username == data.username))
        if user is None or not verify_password(data.password, user.password_hash):
            return error_response("unauthorized", "Invalid username or password", 401)
        if user.role not in {"user", "auditor", "admin"}:
            return error_response("unauthorized", "Invalid username or password", 401)
        token = issue_access_token(user.id, user.role)
        return jsonify({"access_token": token}), 200


@app.get("/users")
@roles_required("auditor", "admin")
def list_users():
    with SessionLocal() as session:
        users = session.scalars(select(User).order_by(User.id)).all()
        return jsonify([serialize_user(user) for user in users]), 200


@app.get("/user/<id:user_id>")
def get_user(user_id):
    if g.actor_role == "user" and user_id != g.actor_id:
        return error_response("user_not_found", "User not found", 404)
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        return jsonify(serialize_user(user)), 200


@app.post("/user")
@roles_required("admin")
def create_user():
    return register_user()


@app.patch("/user/<id:user_id>/role")
@roles_required("admin")
def change_role(user_id):
    try:
        data = RoleUpdate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        user.role = data.role
        session.commit()
        return jsonify(serialize_user(user)), 200


@app.delete("/user/<id:user_id>")
@roles_required("admin")
def delete_user(user_id):
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        session.delete(user)
        session.commit()
        return "", 204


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
            if session.get(User, user_id) is None:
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
        if session.get(User, owner_id) is None:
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
@roles_required("user", "admin")
def create_record():
    try:
        data = RecordCreate.model_validate(request.get_json(silent=True))
    except ValidationError as exc:
        return validation_error(exc)

    if g.actor_role == "user" and data.user_id != g.actor_id:
        return error_response("user_not_found", "User not found", 404)
    with SessionLocal() as session:
        if session.get(User, data.user_id) is None:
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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
