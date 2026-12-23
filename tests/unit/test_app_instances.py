"""The application factory must work with the real Prometheus client."""

import httpx
import pytest
from prometheus_client import CollectorRegistry


@pytest.mark.asyncio
async def test_instances_record_only_their_own_requests():
    from fba_bench_api.main import app, get_app

    first, second = get_app(), get_app()
    assert first is not app and second is not first
    for instance in (first, second):
        assert isinstance(instance.state.request_metrics, CollectorRegistry)

    @first.get("/probe/{item}")
    async def example(item: str):
        return {"item": item}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=first), base_url="http://testserver"
    ) as client:
        for item in ("one", "two"):
            response = await client.get(f"/probe/{item}")
            assert response.status_code == 200
            assert response.json() == {"item": item}

    labels = {"method": "GET", "endpoint": "/probe/{item}"}
    count_labels = {**labels, "status": "200"}
    metrics = first.state.request_metrics
    assert metrics.get_sample_value("http_requests_total", count_labels) == 2
    assert metrics.get_sample_value("http_request_duration_seconds_count", labels) == 2
    assert (
        second.state.request_metrics.get_sample_value(
            "http_requests_total", count_labels
        )
        is None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/health", "/api/v1/health", "/ready"])
@pytest.mark.parametrize(
    "condition", ["unused", "sqlite", "aiosqlite", "unavailable", "cache_down"]
)
async def test_service_status_locally(path, condition, monkeypatch, tmp_path):
    """Exercise the same dependencies in readiness, health and the versioned alias."""
    from fba_bench_api.core import redis_client
    from fba_bench_api.main import get_app

    app = get_app()
    for key in (
        "REDIS_URL",
        "FBA_BENCH_REDIS_URL",
        "FBA_REDIS_URL",
        "DATABASE_URL",
        "FBA_BENCH_DB_URL",
        "CHECK_EVENT_BUS",
    ):
        monkeypatch.delenv(key, raising=False)
    if condition in ("sqlite", "aiosqlite"):
        scheme = "sqlite+aiosqlite" if condition == "aiosqlite" else "sqlite"
        monkeypatch.setenv("DATABASE_URL", f"{scheme}:///:memory:")
    elif condition == "unavailable":
        monkeypatch.setenv(
            "FBA_BENCH_DB_URL", f"sqlite:///{tmp_path.as_posix()}/absent/test.sqlite"
        )
    elif condition == "cache_down":

        class OfflineCache:
            async def ping(self):
                return False

        async def get_offline_cache():
            return OfflineCache()

        monkeypatch.setenv("FBA_REDIS_URL", "redis://unused.invalid")
        monkeypatch.setattr(redis_client, "get_redis", get_offline_cache)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as client:
        response = await client.get(path)
    if condition in ("unavailable", "cache_down"):
        assert response.status_code == 503
        failed = "db" if condition == "unavailable" else "redis"
        assert response.json()[failed].startswith("down")
        if path == "/ready":
            assert response.json()["failed_checks"] == [failed]
    else:
        assert response.status_code == 200
        assert response.json()["db"] == ("skipped" if condition == "unused" else "ok")
        assert response.json()["redis"] == "skipped"
        if path == "/ready":
            assert response.json()["status"] == "ready"
