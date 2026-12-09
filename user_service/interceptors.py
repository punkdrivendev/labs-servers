from contextvars import ContextVar
from dataclasses import dataclass

import grpc
from flask_jwt_extended import decode_token
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import InvalidTokenError
from sqlalchemy.exc import SQLAlchemyError

from .database import SessionLocal
from .models import User


@dataclass(frozen=True)
class Actor:
    user_id: int
    role: str


current_actor: ContextVar[Actor] = ContextVar("grpc_actor")


class RBACServerInterceptor(grpc.ServerInterceptor):
    def __init__(self, app, method_roles_map):
        self.app = app
        self.method_roles_map = method_roles_map

    def intercept_service(self, continuation, handler_call_details):
        handler = continuation(handler_call_details)
        if handler is None:
            return None
        if handler.unary_unary is None:
            return handler
        required_roles = self.method_roles_map.get(handler_call_details.method, ())

        def authorize(request, context):
            headers = [
                value
                for key, value in context.invocation_metadata()
                if key == "authorization"
            ]
            if len(headers) != 1:
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "Bearer token required")
            parts = headers[0].split()
            if len(parts) != 2 or parts[0].lower() != "bearer":
                context.abort(
                    grpc.StatusCode.UNAUTHENTICATED, "Invalid authorization metadata"
                )
            token = parts[1]
            # Metadata is mandatory; the legacy token field is optional.
            if getattr(request, "token", "") not in ("", token):
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "Token mismatch")
            with self.app.app_context():
                try:
                    claims = decode_token(token)
                    user_id = int(claims["sub"])
                    if claims.get("type") != "access" or not 0 < user_id <= 2147483647:
                        raise ValueError("Invalid claims")
                except (
                    InvalidTokenError,
                    JWTExtendedException,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    context.abort(
                        grpc.StatusCode.UNAUTHENTICATED, "Invalid access token"
                    )
                try:
                    with SessionLocal() as session:
                        user = session.get(User, user_id)
                        if (
                            user is None
                            or not user.password_hash
                            or user.role not in {"user", "auditor", "admin"}
                            or claims.get("roles") != [user.role]
                        ):
                            context.abort(
                                grpc.StatusCode.UNAUTHENTICATED, "Token no longer valid"
                            )
                        actor = Actor(user.id, user.role)
                except SQLAlchemyError:
                    context.abort(
                        grpc.StatusCode.UNAVAILABLE, "User database unavailable"
                    )
                if actor.role not in required_roles:
                    context.abort(
                        grpc.StatusCode.PERMISSION_DENIED, "Insufficient privileges"
                    )
                marker = current_actor.set(actor)
                try:
                    return handler.unary_unary(request, context)
                finally:
                    current_actor.reset(marker)

        return grpc.unary_unary_rpc_method_handler(
            authorize,
            request_deserializer=handler.request_deserializer,
            response_serializer=handler.response_serializer,
        )
