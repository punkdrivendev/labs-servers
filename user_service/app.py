from datetime import UTC, datetime

import click
import grpc
from flask import Flask, g, jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request
from opentelemetry import metrics
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.routing import IntegerConverter

from .auth import (
    hash_password,
    init_auth,
    issue_access_token,
    roles_required,
    verify_password,
)
from .database import SessionLocal, engine
from .expense_client import cleanup_user
from .models import User
from .schemas import AuthUserDTO, LoginCreate, RegisterCreate, RoleUpdate, UserDTO


class PositiveIdConverter(IntegerConverter):
    def __init__(self, url_map):
        super().__init__(url_map, min=1, max=2147483647)


app = Flask(__name__, static_folder=None)
users_registered = metrics.get_meter("user_service").create_counter(
    "app.users.registered", description="Successfully registered users"
)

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
        users_registered.add(1)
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
        user = session.get(User, user_id, with_for_update=True)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        try:
            cleaned = cleanup_user(user_id, request.headers.get("Authorization", ""))
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.UNAUTHENTICATED:
                return error_response("unauthorized", "Invalid access token", 401)
            if exc.code() == grpc.StatusCode.PERMISSION_DENIED:
                return error_response("forbidden", "Insufficient privileges", 403)
            return error_response(
                "expense_service_unavailable", "Expense Service unavailable", 503
            )
        if not cleaned:
            return error_response(
                "expense_cleanup_failed", "Expense cleanup failed", 503
            )
        session.delete(user)
        session.commit()
        return "", 204


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
