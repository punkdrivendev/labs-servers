import os
from functools import lru_cache

import grpc

from proto import auth_pb2, auth_pb2_grpc


@lru_cache(maxsize=1)
def auth_stub():
    channel = grpc.insecure_channel(
        os.environ.get("USER_GRPC_ADDRESS", "user-service:50051")
    )
    return auth_pb2_grpc.AuthServiceStub(channel)


def validate_token(authorization):
    return auth_stub().ValidateToken(
        auth_pb2.ValidateTokenRequest(),
        metadata=(("authorization", authorization),),
        timeout=3,
    )


def check_user(user_id, authorization):
    return (
        auth_stub()
        .CheckUser(
            auth_pb2.CheckUserRequest(user_id=user_id),
            metadata=(("authorization", authorization),),
            timeout=3,
        )
        .exists
    )
