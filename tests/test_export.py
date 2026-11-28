from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.export import EXPECTED_COLUMNS, capture_curve, elasticity_verdict, export_marts
from src.metrics import capture_at_k


@pytest.fixture
def preds(tmp_path):
    """Synthetic scoring file with the same columns as models/preds_*.parquet."""
    rng = np.random.default_rng(0)
    n = 5000
    p = rng.beta(0.5, 20, n)
    y = (rng.random(n) < p * 3).astype(int)
    path = tmp_path / "preds.parquet"
    pd.DataFrame({"user_id": np.arange(n, dtype="uint64"), "target": y,
                  "p_logreg": np.round(p + rng.normal(0, 0.01, n).clip(0), 3),   # rounded -> ties
                  "p_lgbm": p}).to_parquet(path)
    return path


@pytest.fixture
def exported(loaded, client, tmp_path, preds):
    out = tmp_path / "out"
    paths = export_marts(client, out, mart="test_mart", preds_path=preds)
    return out, paths


def read(out, name):
    return pd.read_parquet(out / f"{name}.parquet")


def test_all_files_written_with_expected_columns(exported):
    out, paths = exported
    assert sorted(p.name for p in paths) == sorted(f"{n}.parquet" for n in EXPECTED_COLUMNS)
    for name, cols in EXPECTED_COLUMNS.items():
        df = read(out, name)
        assert list(df.columns) == cols, name


def test_no_user_level_columns(exported):
    out, paths = exported
    for p in paths:
        cols = set(pd.read_parquet(p).columns)
        assert not cols & {"user_id", "user_session"}, p.name


def test_kpi_daily_session_funnel(exported, client):
    out, _ = exported
    k = read(out, "kpi_daily")
    assert (k["sessions_purchase"] <= k["sessions_cart"]).all()
    assert (k["sessions_cart"] <= k["sessions_view"]).all()
    assert (k["sessions_view"] <= k["sessions"]).all()
    # session-level totals equal the sessions mart (each session counted once, by its start day)
    assert k["sessions"].sum() == client.command("SELECT count() FROM test_mart.sessions")
    assert k["sessions_cart"].sum() == client.command(
        "SELECT countIf(views > 0 AND (carts > 0 OR purchases > 0)) FROM test_mart.sessions")
    total = float(client.command("SELECT sumIf(price, event_type='purchase') FROM test_mart.events_clean_t"))
    assert abs(k["gmv"].sum() - total) < 1e-6
    assert (k["orders"] <= k["purchases"]).all()
    assert k["date"].is_unique


def test_gmv_daily_flags(exported):
    out, _ = exported
    g = read(out, "gmv_daily")
    d = pd.to_datetime(g["date"])
    assert g.loc[d == "2019-11-15", "is_gap"].all() and g["is_gap"].sum() == (d == "2019-11-15").sum()
    assert g.loc[d == "2019-11-29", "is_bf"].all()
    assert not g.loc[d == "2019-11-16", "is_bf"].any()
    assert (g.loc[g["event_label"] != "", ["is_gap", "is_sale", "is_bf"]].any(axis=1)).all()


def test_funnel_by_category_conversions(exported):
    out, _ = exported
    f = read(out, "funnel_by_category")
    assert (f["purchase"] <= f["cart"]).all() and (f["cart"] <= f["view"]).all()


def test_abc_summary_shares(exported):
    out, _ = exported
    a = read(out, "abc_summary")
    assert set(a["abc_class"]) <= {"A", "B", "C"}
    assert abs(a["revenue_share"].sum() - 1) < 1e-9
    assert abs(a["product_share"].sum() - 1) < 1e-9


def test_category_revenue_share(exported):
    out, _ = exported
    c = read(out, "category_revenue")
    assert abs(c["share"].sum() - 1) < 1e-9


def test_cohort_retention_week0_is_one(exported):
    out, _ = exported
    c = read(out, "cohort_retention")
    assert (c.loc[c["week_n"] == 0, "retention"] == 1).all()
    assert c["retention"].dropna().between(0, 1).all()


def test_capture_curve(exported, preds):
    out, _ = exported
    c = read(out, "capture_curve")
    assert len(c) == 101
    assert np.allclose(c["share_contacted"], np.round(np.arange(101) / 100, 2))
    assert np.allclose(c["random"], c["share_contacted"])
    for col in ("capture_lgbm", "capture_logreg"):
        assert c[col].iloc[0] == 0 and abs(c[col].iloc[-1] - 1) < 1e-12
        assert c[col].is_monotonic_increasing
    p = pd.read_parquet(preds)
    row = c[np.isclose(c["share_contacted"], 0.10)].iloc[0]
    assert abs(row["capture_lgbm"] - capture_at_k(p["target"], p["p_lgbm"], 0.10)) < 1e-12


def test_capture_curve_matches_capture_at_k_with_ties():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 997)
    s = rng.integers(0, 20, 997).astype(float)          # heavy ties
    ks = np.arange(1, 101) / 100
    got = capture_curve(y, s, ks)
    want = [capture_at_k(y, s, k) for k in ks]
    assert np.allclose(got, want)


def test_score_hist_counts(exported, preds):
    out, _ = exported
    h = read(out, "score_hist")
    p = pd.read_parquet(preds)
    assert h["n_buyers"].sum() == p["target"].sum()
    assert h["n_non_buyers"].sum() == (p["target"] == 0).sum()
    assert abs(h["share_buyers"].sum() - 1) < 1e-9 and abs(h["share_non_buyers"].sum() - 1) < 1e-9
    assert h["bin_order"].is_monotonic_increasing


def test_elasticity_verdict_rule():
    # promote: both CIs entirely left of -1; don't: both entirely right of -1; else insufficient
    assert elasticity_verdict(-1.71, -1.30, -1.81, -1.37, 2079) == "продвигать"
    assert elasticity_verdict(-0.68, -0.41, -0.89, -0.63, 2328) == "не продвигать"
    assert elasticity_verdict(-1.25, -0.52, -1.18, -0.47, 266) == "данных недостаточно"
    assert elasticity_verdict(-1.71, -1.30, -0.9, -0.5, 500) == "данных недостаточно"
    assert elasticity_verdict(-1.71, -1.30, -1.81, -1.37, 29) == "данных недостаточно"


def test_outputs_are_small(exported):
    out, paths = exported
    assert sum(p.stat().st_size for p in paths) < 20 * 1024 * 1024
