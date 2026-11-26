"""Load raw REES46 event CSV files into ClickHouse."""
import argparse
from pathlib import Path

from clickhouse_connect.driver.tools import insert_file

from src.db import get_client
from src.sqlrun import run_sql_file

SQL_RAW = Path(__file__).resolve().parent.parent / "sql" / "00_raw.sql"
_CHUNK = 1 << 24  # 16 MiB


def count_csv_rows(path: Path) -> int:
    """Count data rows (without header) by streaming the file in binary chunks."""
    newlines = 0
    last = b"\n"
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            newlines += chunk.count(b"\n")
            last = chunk[-1:]
    if last != b"\n":  # last line without trailing newline
        newlines += 1
    return max(newlines - 1, 0)


def load_csv(client, path: Path, raw: str = "raw") -> int:
    """Stream a CSV into `{raw}.events`; return rows added by this file.

    Raises ValueError if the added rows differ from the CSV row count.
    """
    path = Path(path)
    expected = count_csv_rows(path)
    before = client.command(f"SELECT count() FROM {raw}.events")
    insert_file(
        client,
        "events",
        str(path),
        fmt="CSVWithNames",
        database=raw,
        settings={"date_time_input_format": "best_effort"},
    )
    loaded = client.command(f"SELECT count() FROM {raw}.events") - before
    if loaded != expected:
        raise ValueError(f"row count mismatch: csv={expected}, loaded={loaded}")
    return loaded


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a REES46 events CSV into raw.events")
    parser.add_argument("path", type=Path)
    parser.add_argument("--raw", default="raw")
    args = parser.parse_args()
    client = get_client()
    client.command(f"CREATE DATABASE IF NOT EXISTS {args.raw}")
    run_sql_file(client, SQL_RAW, raw=args.raw)
    n = load_csv(client, args.path, raw=args.raw)
    print(f"loaded {n} rows from {args.path}")


if __name__ == "__main__":
    main()
