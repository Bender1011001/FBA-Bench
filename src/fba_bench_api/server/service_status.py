"""Dependency checks shared by the health and readiness routes."""

from __future__ import annotations

import asyncio
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def _check_sync_database(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    finally:
        engine.dispose()


async def _database_status() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("FBA_BENCH_DB_URL")
    if not url:
        return "skipped"
    try:
        if make_url(url).get_dialect().is_async:
            engine = create_async_engine(url)
            try:
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
            finally:
                await engine.dispose()
        else:
            await asyncio.to_thread(_check_sync_database, url)
    except Exception as exc:
        return f"down:{type(exc).__name__}"
    return "ok"


async def _redis_status() -> str:
    if not any(
        os.getenv(k) for k in ("REDIS_URL", "FBA_BENCH_REDIS_URL", "FBA_REDIS_URL")
    ):
        return "skipped"
    try:
        from fba_bench_api.core.redis_client import get_redis

        client = await get_redis()
        return "ok" if await client.ping() else "down"
    except Exception as exc:
        return f"down:{type(exc).__name__}"


async def dependency_status() -> dict[str, str]:
    """Skip unconfigured services and distinguish a negative ping from an exception."""
    return {"redis": await _redis_status(), "db": await _database_status()}
