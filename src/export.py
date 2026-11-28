"""Export small aggregated tables for the Power BI dashboard (Parquet, committed to dashboard/data).

No raw events and no user-level rows leave ClickHouse: every table is an aggregate by day, category,
cohort week, ABC class, score bin or share of contacted users. Money is in the dataset currency ("у.е.").

    python -m src.export [out_dir]        # default: dashboard/data
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.elasticity import estimate_elasticity
from src.queries import named_query

ROOT = Path(__file__).resolve().parent.parent
SQL_PRODUCT = ROOT / "sql" / "30_product.sql"
SQL_COMMERCIAL = ROOT / "sql" / "40_commercial.sql"
DEFAULT_OUT = ROOT / "dashboard" / "data"
DEFAULT_PREDS = ROOT / "models" / "preds_2019-11-22.parquet"

# Data anomalies found in Task 6 (docs/decisions.md): no purchases on 15.11, sale spike 16-17.11, Black Friday 29.11.
GAP_DAYS = ["2019-11-15"]
SALE_DAYS = ["2019-11-16", "2019-11-17"]
BF_DAYS = ["2019-11-29"]
SALE_WINDOW = ("2019-11-15", "2019-11-18")      # excluded in the robust elasticity variant
SCORE_EDGES = [0, 0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
HEAVY = "SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000"

EXPECTED_COLUMNS = {
    "kpi_daily": ["date", "dau", "sessions", "sessions_view", "sessions_cart", "sessions_purchase",
                  "purchases", "gmv", "orders"],
    "gmv_daily": ["date", "gmv", "purchases", "orders", "is_gap", "is_sale", "is_bf", "event_label", "gmv_event"],
    "funnel_by_category": ["category_l1", "view", "cart", "purchase", "conv_view_cart", "conv_cart_purchase",
                           "conv_view_purchase", "revenue"],
    "category_revenue": ["category_l1", "revenue", "purchases", "share"],
    "abc_summary": ["abc_class", "n_products", "revenue", "revenue_share", "product_share"],
    "elasticity_by_category": ["category_l1", "revenue_rank", "n_products", "n_obs", "estimate", "ci_low", "ci_high",
                               "estimate_robust", "ci_low_robust", "ci_high_robust", "verdict"],
    "cohort_retention": ["cohort_week", "week_n", "cohort_size", "buyers", "retention"],
    "capture_curve": ["share_contacted", "capture_lgbm", "capture_logreg", "random"],
    "score_hist": ["bin_order", "bin_label", "bin_low", "bin_high", "n_buyers", "n_non_buyers", "n_users",
                   "buyer_rate", "share_buyers", "share_non_buyers"],
}

KPI_DAILY_SQL = """
WITH
    u AS (SELECT date, uniqExact(user_id) AS dau FROM {mart}.user_daily GROUP BY date),
    s AS
    (
        SELECT toDate(start_time) AS date,
               count() AS sessions,
               countIf(views > 0) AS sessions_view,
               countIf(views > 0 AND (carts > 0 OR purchases > 0)) AS sessions_cart,
               countIf(views > 0 AND purchases > 0) AS sessions_purchase
        FROM {mart}.sessions
        GROUP BY date
    ),
    g AS
    (
        SELECT toDate(event_time) AS date,
               countIf(event_type = 'purchase') AS purchases,
               sumIf(price, event_type = 'purchase') AS gmv,
               uniqExactIf(user_session, event_type = 'purchase') AS orders
        FROM {mart}.events_clean_t
        GROUP BY date
    )
SELECT u.date AS date, u.dau AS dau, s.sessions AS sessions, s.sessions_view AS sessions_view,
       s.sessions_cart AS sessions_cart, s.sessions_purchase AS sessions_purchase,
       g.purchases AS purchases, g.gmv AS gmv, g.orders AS orders
FROM u
LEFT JOIN s ON u.date = s.date
LEFT JOIN g ON u.date = g.date
ORDER BY date
"""


def _tidy(df: pd.DataFrame, cols: list[str], dates: tuple[str, ...] = ()) -> pd.DataFrame:
    """Keep `cols` in order, dates as calendar dates, integers as int64 (Power Query has no unsigned types)."""
    df = df[cols].copy()
    for c in dates:
        df[c] = pd.to_datetime(df[c]).dt.date
    for c in df.columns:
        if pd.api.types.is_integer_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c]):
            df[c] = df[c].astype("int64")
        elif pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].astype("float64")
    return df.reset_index(drop=True)


def capture_curve(y_true, scores, ks) -> np.ndarray:
    """capture_at_k for many k in one sort; same rounding and fractional tie rule as src.metrics.capture_at_k.
    k = 0 gives 0."""
    y = np.asarray(y_true, dtype=float); s = np.asarray(scores, dtype=float)
    ks = np.asarray(ks, dtype=float)
    n = len(y); total = y.sum()
    order = np.argsort(-s, kind="stable")
    ys, neg = y[order], -s[order]
    cum = np.concatenate([[0.0], np.cumsum(ys)])
    out = np.zeros(len(ks))
    for i, k in enumerate(ks):
        if k <= 0:
            continue
        n_top = min(max(int(round(k * n)), 1), n)
        t = neg[n_top - 1]
        n_gt = int(np.searchsorted(neg, t, side="left"))
        n_ge = int(np.searchsorted(neg, t, side="right"))
        frac = (n_top - n_gt) / (n_ge - n_gt)
        out[i] = (cum[n_gt] + (cum[n_ge] - cum[n_gt]) * frac) / total
    return out


def elasticity_verdict(ci_low: float, ci_high: float, ci_low_robust: float, ci_high_robust: float,
                       n_products: int, min_products: int = 30) -> str:
    """Task 6 rule: promote when both 95% CIs lie left of -1, don't when both lie right of -1, else insufficient."""
    if n_products < min_products:
        return "данных недостаточно"
    if ci_high < -1 and ci_high_robust < -1:
        return "продвигать"
    if ci_low > -1 and ci_low_robust > -1:
        return "не продвигать"
    return "данных недостаточно"


def _kpi_daily(client, mart):
    df = client.query_df(KPI_DAILY_SQL.format(mart=mart) + HEAVY)
    return _tidy(df, EXPECTED_COLUMNS["kpi_daily"], dates=("date",))


def _gmv_daily(client, mart):
    df = named_query(client, SQL_COMMERCIAL, "gmv_daily", mart=mart)
    d = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["is_gap"] = d.isin(GAP_DAYS)
    df["is_sale"] = d.isin(SALE_DAYS)
    df["is_bf"] = d.isin(BF_DAYS)
    df["event_label"] = np.select([df["is_gap"], df["is_sale"], df["is_bf"]],
                                  ["Нет покупок в данных", "Всплеск распродажи", "Чёрная пятница"], "")
    df["gmv_event"] = df["gmv"].where(df["event_label"] != "").astype("float64")
    return _tidy(df, EXPECTED_COLUMNS["gmv_daily"], dates=("date",))


def _funnel_by_category(client, mart):
    df = named_query(client, SQL_PRODUCT, "funnel_by_category", mart=mart)
    return _tidy(df, EXPECTED_COLUMNS["funnel_by_category"])


def _category_revenue(client, mart):
    df = named_query(client, SQL_COMMERCIAL, "revenue_by_category", mart=mart)
    return _tidy(df, EXPECTED_COLUMNS["category_revenue"])


def _abc_summary(client, mart):
    p = named_query(client, SQL_COMMERCIAL, "abc_products", mart=mart)
    df = (p.groupby("abc", as_index=False).agg(n_products=("product_id", "size"), revenue=("revenue", "sum"))
          .rename(columns={"abc": "abc_class"}).sort_values("abc_class"))
    df["revenue_share"] = df["revenue"] / df["revenue"].sum()
    df["product_share"] = df["n_products"] / df["n_products"].sum()
    return _tidy(df, EXPECTED_COLUMNS["abc_summary"])


def _elasticity_by_category(client, mart, categories: list[str]):
    """As notebook 03: top-10 categories by revenue without 'unknown'; plan variant (day-of-week effects) and
    robust variant (without 15-18.11, date effects); categories where the estimate cannot be computed are skipped."""
    panel = named_query(client, SQL_COMMERCIAL, "price_panel", mart=mart, qty="purchases", min_days=5)
    rows = []
    if panel.empty:                  # an empty result comes back without columns
        categories = []
    else:
        panel["date"] = pd.to_datetime(panel["date"])
    for rank, cat in enumerate(categories, start=1):
        sub = panel[panel["category_l1"] == cat]
        subr = sub[~sub["date"].between(*SALE_WINDOW)]
        try:
            a = estimate_elasticity(sub, min_days=5)
            b = estimate_elasticity(subr, time_effects="date", min_days=5)
        except ValueError:
            continue
        rows.append({"category_l1": cat, "revenue_rank": rank, "n_products": a["n_products"], "n_obs": a["n_obs"],
                     "estimate": a["elasticity"], "ci_low": a["ci_low"], "ci_high": a["ci_high"],
                     "estimate_robust": b["elasticity"], "ci_low_robust": b["ci_low"],
                     "ci_high_robust": b["ci_high"],
                     "verdict": elasticity_verdict(a["ci_low"], a["ci_high"], b["ci_low"], b["ci_high"],
                                                   a["n_products"])})
    df = pd.DataFrame(rows, columns=EXPECTED_COLUMNS["elasticity_by_category"])
    if df.empty:
        df = df.astype({"category_l1": "object", "revenue_rank": "int64", "n_products": "int64", "n_obs": "int64",
                        "verdict": "object"} | {c: "float64" for c in df.columns[4:10]})
    return _tidy(df, EXPECTED_COLUMNS["elasticity_by_category"])


def _cohort_retention(client, mart):
    df = named_query(client, SQL_PRODUCT, "cohort_retention", mart=mart)
    return _tidy(df, EXPECTED_COLUMNS["cohort_retention"], dates=("cohort_week",))


def _capture_curve(preds: pd.DataFrame):
    ks = np.round(np.arange(101) / 100, 2)
    df = pd.DataFrame({"share_contacted": ks,
                       "capture_lgbm": capture_curve(preds["target"], preds["p_lgbm"], ks),
                       "capture_logreg": capture_curve(preds["target"], preds["p_logreg"], ks),
                       "random": ks})
    return _tidy(df, EXPECTED_COLUMNS["capture_curve"])


def _pct(x: float) -> str:
    return f"{x * 100:g}".replace(".", ",")


def _score_hist(preds: pd.DataFrame):
    edges = np.array(SCORE_EDGES, dtype=float)
    idx = np.clip(np.searchsorted(edges, preds["p_lgbm"].to_numpy(), side="right") - 1, 0, len(edges) - 2)
    y = preds["target"].to_numpy()
    nb = len(edges) - 1
    buyers = np.bincount(idx, weights=(y == 1), minlength=nb).astype("int64")
    non = np.bincount(idx, weights=(y == 0), minlength=nb).astype("int64")
    df = pd.DataFrame({"bin_order": np.arange(1, nb + 1), "bin_low": edges[:-1], "bin_high": edges[1:],
                       "n_buyers": buyers, "n_non_buyers": non})
    df["bin_label"] = [f"{_pct(lo)}–{_pct(hi)}%" for lo, hi in zip(edges[:-1], edges[1:])]
    df["n_users"] = df["n_buyers"] + df["n_non_buyers"]
    df["buyer_rate"] = (df["n_buyers"] / df["n_users"].where(df["n_users"] > 0)).astype("float64")
    df["share_buyers"] = df["n_buyers"] / max(int(buyers.sum()), 1)
    df["share_non_buyers"] = df["n_non_buyers"] / max(int(non.sum()), 1)
    return _tidy(df, EXPECTED_COLUMNS["score_hist"])


def export_marts(client, out_dir: Path, mart: str = "mart", preds_path: Path = DEFAULT_PREDS) -> list[Path]:
    """Write the dashboard tables (see EXPECTED_COLUMNS) as `<name>.parquet` into `out_dir`; returns the paths.
    `preds_path`: test-cutoff scores (user_id, target, p_logreg, p_lgbm) - only aggregated curves are written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    preds = pd.read_parquet(preds_path, columns=["target", "p_logreg", "p_lgbm"])
    cat_rev = _category_revenue(client, mart)
    top = [c for c in cat_rev["category_l1"] if c != "unknown"][:10]
    tables = {
        "kpi_daily": _kpi_daily(client, mart),
        "gmv_daily": _gmv_daily(client, mart),
        "funnel_by_category": _funnel_by_category(client, mart),
        "category_revenue": cat_rev,
        "abc_summary": _abc_summary(client, mart),
        "elasticity_by_category": _elasticity_by_category(client, mart, top),
        "cohort_retention": _cohort_retention(client, mart),
        "capture_curve": _capture_curve(preds),
        "score_hist": _score_hist(preds),
    }
    paths = []
    for name, df in tables.items():
        path = out_dir / f"{name}.parquet"
        df.to_parquet(path, index=False)
        paths.append(path)
    return paths


def main(argv: list[str]) -> None:
    from src.db import get_client

    out = Path(argv[0]) if argv else DEFAULT_OUT
    client = get_client(send_receive_timeout=1800)
    for p in export_marts(client, out):
        print(f"{p.name:28s} {len(pd.read_parquet(p)):>6d} rows {p.stat().st_size / 1024:8.1f} KB")


if __name__ == "__main__":
    main(sys.argv[1:])
