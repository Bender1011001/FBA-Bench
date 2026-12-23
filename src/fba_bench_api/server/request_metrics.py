"""Per-application request counters and latency histograms."""

from time import perf_counter

from fastapi import FastAPI, Request, Response
from prometheus_client import CollectorRegistry, Counter, Histogram
from starlette.middleware.base import RequestResponseEndpoint


def install_request_metrics(app: FastAPI) -> None:
    """Register one collector set per app. Label by route template to bound cardinality."""
    registry = CollectorRegistry()
    app.state.request_metrics = registry
    duration = Histogram(
        "http_request_duration_seconds",
        "HTTP request duration in seconds",
        ("method", "endpoint"),
        registry=registry,
    )
    count = Counter(
        "http_requests_total",
        "HTTP requests received",
        ("method", "endpoint", "status"),
        registry=registry,
    )

    @app.middleware("http")
    async def measure(request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            duration.labels(request.method, route).observe(perf_counter() - start)
            count.labels(request.method, route, str(status)).inc()
