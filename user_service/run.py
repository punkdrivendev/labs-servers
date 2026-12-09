from .app import app
from .grpc_server import start_grpc_server

if __name__ == "__main__":
    server = start_grpc_server(app)
    print("gRPC server listening on port 50051", flush=True)
    try:
        app.run(host="0.0.0.0", port=8080, use_reloader=False)
    finally:
        server.stop(grace=2).wait()
