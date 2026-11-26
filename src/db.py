"""ClickHouse connection helper."""
import os
from pathlib import Path

import clickhouse_connect
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def get_client(database: str = "default", send_receive_timeout: int | None = None) -> clickhouse_connect.driver.Client:
    """Return a ClickHouse HTTP client configured from CH_* environment variables.

    `send_receive_timeout` (seconds) overrides the clickhouse_connect default of 300 s;
    full-data queries on the 110M-row tables need a larger value.
    """
    extra = {} if send_receive_timeout is None else {"send_receive_timeout": send_receive_timeout}
    return clickhouse_connect.get_client(
        host=os.getenv("CH_HOST", "localhost"),
        port=int(os.getenv("CH_PORT", "8123")),
        username=os.getenv("CH_USER", "default"),
        password=os.getenv("CH_PASSWORD", ""),
        database=database,
        **extra,
    )
