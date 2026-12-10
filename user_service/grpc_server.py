import logging
from concurrent.futures import ThreadPoolExecutor

import grpc
from sqlalchemy.exc import SQLAlchemyError

from proto import auth_pb2, auth_pb2_grpc

from .database import SessionLocal
from .interceptors import RBACServerInterceptor, current_actor
from .models import User


class AuthService(auth_pb2_grpc.AuthServiceServicer):
    def ValidateToken(self, request, context):
        actor = current_actor.get()
        logging.getLogger(__name__).info("gRPC ValidateToken authorized")
        return auth_pb2.ValidateTokenResponse(
            is_valid=True, user_id=str(actor.user_id), roles=[actor.role]
        )

    def CheckUser(self, request, context):
        logging.getLogger(__name__).info("gRPC CheckUser")
        actor = current_actor.get()
        if request.user_id <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid user ID")
        if actor.role == "user" and request.user_id != actor.user_id:
            context.abort(
                grpc.StatusCode.PERMISSION_DENIED, "Foreign user access denied"
            )
        try:
            with SessionLocal() as session:
                user = session.get(User, request.user_id)
                return auth_pb2.CheckUserResponse(
                    exists=user is not None, role=user.role if user else ""
                )
        except SQLAlchemyError:
            context.abort(grpc.StatusCode.UNAVAILABLE, "User database unavailable")


def start_grpc_server(app, address="[::]:50051"):
    roles = {
        "/auth.AuthService/ValidateToken": ("user", "auditor", "admin"),
        "/auth.AuthService/CheckUser": ("user", "auditor", "admin"),
    }
    server = grpc.server(
        ThreadPoolExecutor(max_workers=10),
        interceptors=(RBACServerInterceptor(app, roles),),
    )
    auth_pb2_grpc.add_AuthServiceServicer_to_server(AuthService(), server)
    if server.add_insecure_port(address) == 0:
        raise RuntimeError(f"Cannot bind gRPC server: {address}")
    server.start()
    return server
