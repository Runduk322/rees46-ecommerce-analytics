import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db import get_client  # noqa: E402


@pytest.fixture(scope="session")
def client():
    c = get_client()
    for db in ("test_raw", "test_mart"):
        c.command(f"DROP DATABASE IF EXISTS {db}")
        c.command(f"CREATE DATABASE {db}")
    yield c
    for db in ("test_raw", "test_mart"):
        c.command(f"DROP DATABASE IF EXISTS {db}")
    c.close()


@pytest.fixture(scope="session")
def loaded(client):
    from src.load import load_csv
    from src.sqlrun import run_sql_file

    root = Path(__file__).resolve().parent.parent
    run_sql_file(client, root / "sql" / "00_raw.sql", raw="test_raw")
    load_csv(client, root / "tests" / "fixtures" / "events_small.csv", raw="test_raw")
    run_sql_file(client, root / "sql" / "10_quality.sql", raw="test_raw", mart="test_mart", bot_daily_views=1000)
    run_sql_file(client, root / "sql" / "20_marts.sql", raw="test_raw", mart="test_mart")
    yield client
    client.command("DROP VIEW IF EXISTS test_mart.events_clean")
    client.command("DROP TABLE IF EXISTS test_raw.events")


@pytest.fixture
def fresh_db(client):
    """Isolated copy of the fixture pipeline (test_raw2/test_mart2), rebuilt for every test."""
    from src.load import load_csv
    from src.sqlrun import run_sql_file

    root = Path(__file__).resolve().parent.parent
    for db in ("test_raw2", "test_mart2"):
        client.command(f"DROP DATABASE IF EXISTS {db}")
        client.command(f"CREATE DATABASE {db}")
    run_sql_file(client, root / "sql" / "00_raw.sql", raw="test_raw2")
    load_csv(client, root / "tests" / "fixtures" / "events_small.csv", raw="test_raw2")
    run_sql_file(client, root / "sql" / "10_quality.sql", raw="test_raw2", mart="test_mart2", bot_daily_views=1000)
    run_sql_file(client, root / "sql" / "20_marts.sql", raw="test_raw2", mart="test_mart2")
    yield client
    for db in ("test_raw2", "test_mart2"):
        client.command(f"DROP DATABASE IF EXISTS {db}")
