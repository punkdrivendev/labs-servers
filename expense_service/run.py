import logging

from telemetry import init_telemetry

from .app import app
from .database import engine
from .grpc_server import start_grpc_server

if __name__ == "__main__":
    tracer_provider, meter_provider = init_telemetry("expense-service", app, engine)
    server = start_grpc_server()
    logging.getLogger(__name__).info("Expense gRPC server listening on port 50052")
    try:
        app.run(host="0.0.0.0", port=8080, use_reloader=False)
    finally:
        server.stop(grace=2).wait()
        meter_provider.shutdown()
        tracer_provider.shutdown()
