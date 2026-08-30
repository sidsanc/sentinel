"""Tracing and logging setup.

A "span" is a timed, named box around a piece of work, with labels attached. Spans nest,
so one request produces a tree: the HTTP request contains the database write, which sits
beside the model call. Jaeger draws that tree as a waterfall, which is how you answer
"where did the four seconds go" without adding print statements.

The reason this is wired at M0, before there is anything interesting to trace: once the
system has four agents running in parallel (M5), a trace is the only practical way to see
what happened. Retrofitting tracing after that point is miserable.
"""

import logging
import sys

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from sentinel.config import get_settings

_CONFIGURED = False


def setup_telemetry() -> None:
    """Wire up tracing and structured logging. Safe to call more than once."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    settings = get_settings()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[settings.log_level.upper()]
        ),
        logger_factory=structlog.PrintLoggerFactory(sys.stdout),
        cache_logger_on_first_use=True,
    )

    if settings.traces_enabled:
        provider = TracerProvider(resource=Resource.create({"service.name": settings.service_name}))
        # Batch, not simple: spans are flushed on a background thread so exporting
        # never sits in the request path.
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otlp_endpoint, insecure=True))
        )
        trace.set_tracer_provider(provider)

    _CONFIGURED = True


def get_tracer() -> trace.Tracer:
    return trace.get_tracer("sentinel")


def get_logger() -> structlog.stdlib.BoundLogger:
    return structlog.get_logger()  # type: ignore[no-any-return]
