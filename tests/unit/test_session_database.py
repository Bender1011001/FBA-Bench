"""Check the database actually used by both API engines in the test process."""

import os
from pathlib import Path

from fba_bench_api.core.database import engine
from fba_bench_api.core.database_async import async_engine


def test_database_is_local_to_this_pytest_process():
    database = Path(engine.url.database)
    assert database.is_absolute()
    assert database.is_file()
    assert database.name == "session.sqlite3"
    assert database.parent.name.startswith("fba-bench-pytest-")
    assert async_engine.url.database == engine.url.database
    assert os.environ["FBA_BENCH_DB_URL"] == os.environ["DATABASE_URL"]
    assert os.environ["DATABASE_URL"] == f"sqlite:///{database.as_posix()}"
