"""Named SQL queries: files with blocks separated by `-- name: <id>`."""
import re
from pathlib import Path

import pandas as pd

_NAME = re.compile(r"^--\s*name:\s*(\S+)\s*$", re.MULTILINE)


def _blocks(path: Path) -> dict[str, str]:
    text = Path(path).read_text(encoding="utf-8")
    marks = list(_NAME.finditer(text))
    out = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(1)] = text[m.end():end].strip().rstrip(";").strip()
    return out


def named_query(client, path: Path, name: str, raw: str = "raw", mart: str = "mart", **params) -> pd.DataFrame:
    """Run the query `-- name: <name>` from `path`; `{raw}`, `{mart}` and `params` are substituted
    with `str.format` (literal braces in SQL must be doubled). Unknown name -> KeyError."""
    blocks = _blocks(path)
    if name not in blocks:
        raise KeyError(f"query {name!r} not found in {Path(path).name}; available: {sorted(blocks)}")
    return client.query_df(blocks[name].format(raw=raw, mart=mart, **params))