import os
from datetime import timedelta
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from flask import g, jsonify
from flask_jwt_extended import JWTManager, create_access_token

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return password_hasher.verify(hashed, password)
    except (InvalidHashError, VerificationError):
        return False


def issue_access_token(user_id: int, role: str) -> str:
    return create_access_token(
        identity=str(user_id), additional_claims={"roles": [role]}
    )


def init_auth(app):
    secret = os.environ.get("JWT_SECRET_KEY", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 bytes")

    app.config.update(
        JWT_SECRET_KEY=secret,
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=1),
        JWT_ALGORITHM="HS256",
        JWT_TOKEN_LOCATION=["headers"],
    )
    jwt = JWTManager(app)

    def unauthorized(message):
        return jsonify({"error": "unauthorized", "message": message}), 401

    @jwt.unauthorized_loader
    def missing_token(reason):
        return unauthorized("Access token required")

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return unauthorized("Invalid access token")

    @jwt.expired_token_loader
    def expired_token(header, payload):
        return unauthorized("Access token expired")

    return jwt


def roles_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if g.actor_role not in roles:
                return jsonify(
                    {
                        "error": "forbidden",
                        "message": "Access denied: insufficient privileges",
                    }
                ), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator
