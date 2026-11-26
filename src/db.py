"""ClickHouse connection helper."""
import os
from pathlib import Path

import clickhouse_connect
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def get_client(database: str = "default") -> clickhouse_connect.driver.Client:
    """Return a ClickHouse HTTP client configured from CH_* environment variables."""
    return clickhouse_connect.get_client(
        host=os.getenv("CH_HOST", "localhost"),
        port=int(os.getenv("CH_PORT", "8123")),
        username=os.getenv("CH_USER", "default"),
        password=os.getenv("CH_PASSWORD", ""),
        database=database,
    )
