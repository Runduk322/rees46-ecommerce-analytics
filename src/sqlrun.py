"""Run SQL files with {raw}/{mart} database placeholders."""
from pathlib import Path


def _is_blank(stmt: str) -> bool:
    """True if the chunk is empty or contains only `--` comment lines."""
    return all(not line.strip() or line.strip().startswith("--") for line in stmt.splitlines())


def run_sql_file(client, path: Path, raw: str = "raw", mart: str = "mart", **params) -> None:
    """Execute every statement of a SQL file.

    `{raw}`, `{mart}` and extra `params` are substituted with `str.format`, so
    literal `{` / `}` in SQL (e.g. map/tuple literals, format strings) must be
    doubled (`{{`, `}}`) or the file will fail to format. Statements are split
    on `;` (naively: a `;` inside a string literal or comment would split it);
    empty chunks and comment-only chunks are skipped.
    """
    text = Path(path).read_text(encoding="utf-8").format(raw=raw, mart=mart, **params)
    for stmt in text.split(";"):
        if _is_blank(stmt):
            continue
        client.command(stmt.strip())
