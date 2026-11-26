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
