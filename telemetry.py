import json
import logging
import os
from datetime import UTC, datetime
from time import perf_counter

from flask import g, request
from opentelemetry import metrics, propagate, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.grpc import (
    GrpcInstrumentorClient,
    GrpcInstrumentorServer,
)
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator


class TraceContextFilter(logging.Filter):
    def filter(self, record):
        context = trace.get_current_span().get_span_context()
        record.trace_id = f"{context.trace_id:032x}" if context.is_valid else "0"
        record.span_id = f"{context.span_id:016x}" if context.is_valid else "0"
        return True


class JsonFormatter(logging.Formatter):
    def __init__(self, service_name):
        super().__init__()
        self.service_name = service_name

    def format(self, record):
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": record.trace_id,
            "span_id": record.span_id,
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(service_name):
    handler = logging.StreamHandler()
    handler.addFilter(TraceContextFilter())
    handler.setFormatter(JsonFormatter(service_name))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def instrument_http_metrics(app, meter_provider):
    meter = meter_provider.get_meter("app.http")
    requests = meter.create_counter(
        "app.http.requests", description="Completed HTTP requests"
    )
    duration = meter.create_histogram(
        "app.http.request.duration", unit="ms", description="HTTP request duration"
    )

    def start_request_timer():
        g.otel_request_started = perf_counter()

    # The OpenTelemetry span is already active; measure authentication too.
    app.before_request_funcs[None].insert(1, start_request_timer)

    @app.after_request
    def record_request_metrics(response):
        started = g.get("otel_request_started")
        if started is not None:
            attributes = {
                "http.request.method": request.method,
                "http.route": request.url_rule.rule if request.url_rule else "unmatched",
                "http.response.status_code": response.status_code,
            }
            requests.add(1, attributes)
            duration.record((perf_counter() - started) * 1000, attributes)
            app.logger.info(
                "HTTP %s %s -> %s",
                attributes["http.request.method"],
                attributes["http.route"],
                response.status_code,
            )
        return response


def init_telemetry(service_name, app, engine):
    configure_logging(service_name)
    app.logger.handlers.clear()
    app.logger.propagate = True
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
    resource = Resource.create({"service.name": service_name})
    propagate.set_global_textmap(TraceContextTextMapPropagator())

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True))
    )
    trace.set_tracer_provider(tracer_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint, insecure=True),
        export_interval_millis=5000,
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    FlaskInstrumentor().instrument_app(app, tracer_provider=tracer_provider)
    # Initialize the HTTP span before authentication hooks.
    hooks = app.before_request_funcs[None]
    hooks.insert(0, hooks.pop())
    instrument_http_metrics(app, meter_provider)
    GrpcInstrumentorClient().instrument(tracer_provider=tracer_provider)
    GrpcInstrumentorServer().instrument(tracer_provider=tracer_provider)
    SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=tracer_provider)

    return tracer_provider, meter_provider
