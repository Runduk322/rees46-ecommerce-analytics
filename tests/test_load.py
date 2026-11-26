from pathlib import Path

import pytest

from src.load import count_csv_rows, load_csv

FIXTURE = Path(__file__).parent / "fixtures" / "events_small.csv"


def test_load_parses_utc(loaded, client):
    t = client.command("SELECT min(event_time) FROM test_raw.events")
    assert str(t).startswith("2019-10-01")  # first fixture row "2019-10-01 00:00:04 UTC"


def test_load_rowcount_matches(loaded, client):
    assert client.command("SELECT count() FROM test_raw.events") == count_csv_rows(FIXTURE)


def test_load_rowcount_mismatch_raises(client, monkeypatch):
    from src.sqlrun import run_sql_file

    sql = Path(__file__).parent.parent / "sql" / "00_raw.sql"
    client.command("DROP DATABASE IF EXISTS test_raw_tmp")
    client.command("CREATE DATABASE test_raw_tmp")
    try:
        run_sql_file(client, sql, raw="test_raw_tmp")
        monkeypatch.setattr("src.load.count_csv_rows", lambda p: 10**9)
        with pytest.raises(ValueError, match="row count mismatch"):
            load_csv(client, FIXTURE, raw="test_raw_tmp")
    finally:
        client.command("DROP DATABASE IF EXISTS test_raw_tmp")
