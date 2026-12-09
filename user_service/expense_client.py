import os
from functools import lru_cache

import grpc

from proto import expense_pb2, expense_pb2_grpc


@lru_cache(maxsize=1)
def expense_stub():
    channel = grpc.insecure_channel(
        os.environ.get("EXPENSE_GRPC_ADDRESS", "expense-service:50052")
    )
    return expense_pb2_grpc.ExpenseMaintenanceStub(channel)


def cleanup_user(user_id, authorization):
    return (
        expense_stub()
        .CleanupUser(
            expense_pb2.CleanupUserRequest(user_id=user_id),
            metadata=(("authorization", authorization),),
            timeout=8,
        )
        .success
    )
