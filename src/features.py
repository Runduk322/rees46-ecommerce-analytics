"""Leak-free feature builder: features at a cutoff date, target in the following horizon."""
import re
from datetime import date
from pathlib import Path

import pandas as pd

_SQL = Path(__file__).resolve().parent.parent / "sql" / "50_features.sql"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def build_dataset(client, cutoff: str, horizon_days: int = 7, mart: str = "mart") -> pd.DataFrame:
    """One row per user with >= 1 event before `cutoff` (00:00:00 UTC of that date).

    Features use only events with event_time < cutoff; `target` = 1 if the user has a purchase in
    [cutoff, cutoff + horizon_days). Reads `{mart}.events_clean_t`. Inputs are validated because they
    are substituted into SQL text.
    """
    if not isinstance(cutoff, str) or not _DATE.match(cutoff):
        raise ValueError(f"cutoff must be 'YYYY-MM-DD', got {cutoff!r}")
    date.fromisoformat(cutoff)  # rejects 2019-13-45
    if isinstance(horizon_days, bool) or not isinstance(horizon_days, int) or not 1 <= horizon_days <= 365:
        raise ValueError(f"horizon_days must be an int in 1..365, got {horizon_days!r}")
    if not _IDENT.match(mart):
        raise ValueError(f"invalid mart name {mart!r}")
    sql = _SQL.read_text(encoding="utf-8").format(cutoff=cutoff, horizon_days=horizon_days, mart=mart)
    return client.query_df(sql)
