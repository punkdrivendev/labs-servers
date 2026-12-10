import logging
from concurrent.futures import ThreadPoolExecutor

import grpc
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError

from proto import expense_pb2, expense_pb2_grpc

from .database import SessionLocal
from .grpc_client import validate_token
from .models import Category, Record


class ExpenseMaintenance(expense_pb2_grpc.ExpenseMaintenanceServicer):
    def CleanupUser(self, request, context):
        headers = [
            value
            for key, value in context.invocation_metadata()
            if key == "authorization"
        ]
        if len(headers) != 1:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Bearer token required")
        try:
            actor = validate_token(headers[0])
        except grpc.RpcError as exc:
            if exc.code() in (
                grpc.StatusCode.UNAUTHENTICATED,
                grpc.StatusCode.PERMISSION_DENIED,
            ):
                context.abort(exc.code(), "Authorization rejected")
            context.abort(grpc.StatusCode.UNAVAILABLE, "User Service unavailable")
        if not actor.is_valid:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Invalid access token")
        if list(actor.roles) != ["admin"]:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Admin required")
        if request.user_id <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid user ID")
        try:
            with SessionLocal.begin() as session:
                session.execute(delete(Record).where(Record.user_id == request.user_id))
                session.execute(
                    delete(Category).where(Category.user_id == request.user_id)
                )
        except SQLAlchemyError:
            context.abort(grpc.StatusCode.UNAVAILABLE, "Expense database unavailable")
        logging.getLogger(__name__).info("gRPC CleanupUser completed")
        return expense_pb2.CleanupUserResponse(success=True)


def start_grpc_server(address="[::]:50052"):
    server = grpc.server(ThreadPoolExecutor(max_workers=10))
    expense_pb2_grpc.add_ExpenseMaintenanceServicer_to_server(
        ExpenseMaintenance(), server
    )
    if server.add_insecure_port(address) == 0:
        raise RuntimeError(f"Cannot bind gRPC server: {address}")
    server.start()
    return server
