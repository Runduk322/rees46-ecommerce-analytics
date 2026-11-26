from pathlib import Path

import pandas as pd
import pytest

from src.features import build_dataset
from src.sqlrun import run_sql_file

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_U1_BUYS_IN_WINDOW = 1  # user 1 buys product 100 on 2019-11-23, inside [2019-11-22, 2019-11-29)
FEATURE_COLS = [
    "recency_days", "frequency_purchases", "monetary", "views_1d", "views_3d", "views_7d", "views_14d",
    "carts_1d", "carts_3d", "carts_7d", "carts_14d", "abandoned_carts_7d", "n_categories_14d",
    "avg_viewed_price_14d", "sessions_7d",
]


def _rebuild_source(c):
    """Re-materialize events_clean_t in test_mart2 so rows inserted into test_raw2 are visible."""
    run_sql_file(c, ROOT / "sql" / "20_marts.sql", raw="test_raw2", mart="test_mart2")


def _features(c, cutoff="2019-11-22"):
    df = build_dataset(c, cutoff, mart="test_mart2")
    return df.drop(columns="target").sort_values("user_id").reset_index(drop=True)


def _insert(c, ts, etype, user, product=100):
    c.command(
        f"INSERT INTO test_raw2.events VALUES ('{ts}', '{etype}', {product}, 1, '', '', 5.0, {user}, 'sX')"
    )


def _src_rows(c):
    return c.query("SELECT count() FROM test_mart2.events_clean_t").result_rows[0][0]


def test_columns_and_one_row_per_user(loaded):
    df = build_dataset(loaded, "2019-11-22", mart="test_mart")
    assert list(df.columns) == ["user_id", "cutoff", *FEATURE_COLS, "target"]
    assert df["user_id"].is_unique
    assert set(df["cutoff"].astype(str)) == {"2019-11-22"}


def test_new_users_after_cutoff_excluded(loaded):
    df = build_dataset(loaded, "2019-11-22", mart="test_mart")
    assert 7 not in set(df["user_id"])
    assert {1, 2, 3, 4, 5, 6} <= set(df["user_id"])


def test_target_window(loaded):
    df = build_dataset(loaded, "2019-11-22", mart="test_mart").set_index("user_id")
    assert df.loc[1, "target"] == FIXTURE_U1_BUYS_IN_WINDOW
    assert df.loc[2, "target"] == 0  # only a view/cart at 11-22 inside the window
    # horizon is respected: the 11-23 purchase is outside [11-22, 11-23)
    short = build_dataset(loaded, "2019-11-22", horizon_days=1, mart="test_mart").set_index("user_id")
    assert short.loc[1, "target"] == 0


def test_feature_values(loaded):
    df = build_dataset(loaded, "2019-11-22", mart="test_mart").set_index("user_id")
    u1 = df.loc[1]
    assert u1["frequency_purchases"] == 2
    assert u1["monetary"] == pytest.approx(500.5 + 650.0)
    assert u1["views_14d"] == 1 and u1["views_7d"] == 0 and u1["carts_14d"] == 1 and u1["carts_7d"] == 0
    assert u1["recency_days"] == pytest.approx(9 + 14 / 24 + 40 / 1440, abs=1e-3)  # last event 11-12 09:20
    # an event exactly at the cutoff is NOT a feature
    assert df.loc[2, "carts_1d"] == 0 and df.loc[2, "views_1d"] == 0


def test_abandoned_carts(loaded):
    a = build_dataset(loaded, "2019-11-06", mart="test_mart").set_index("user_id")
    assert a.loc[6, "abandoned_carts_7d"] == 1  # carted 11-05, never bought
    assert a.loc[6, "recency_days"] == pytest.approx(10 / 24 + 58 / 1440, abs=1e-3)
    b = build_dataset(loaded, "2019-11-13", mart="test_mart").set_index("user_id")
    assert b.loc[1, "abandoned_carts_7d"] == 0  # carted and bought 114 in the same session


def test_cutoff_validation(loaded):
    for bad in ("2019-11-22'; DROP TABLE x --", "2019-13-45", "22.11.2019", "", None):
        with pytest.raises(ValueError):
            build_dataset(loaded, bad, mart="test_mart")
    with pytest.raises(ValueError):
        build_dataset(loaded, "2019-11-22", horizon_days="7; DROP", mart="test_mart")
    with pytest.raises(ValueError):
        build_dataset(loaded, "2019-11-22", horizon_days=0, mart="test_mart")
    with pytest.raises(ValueError):
        build_dataset(loaded, "2019-11-22", mart="test_mart; DROP")


def test_no_leakage_after_cutoff(fresh_db):
    c = fresh_db
    before_full = build_dataset(c, "2019-11-22", mart="test_mart2")
    before = _features(c)
    n0 = _src_rows(c)
    _insert(c, "2019-11-23 10:00:00", "view", 1)  # post-cutoff view
    _insert(c, "2019-11-24 10:00:00", "cart", 3)  # post-cutoff cart
    _insert(c, "2019-11-25 10:00:00", "purchase", 3)  # post-cutoff purchase: target 0 -> 1
    _rebuild_source(c)
    assert _src_rows(c) == n0 + 3  # non-vacuous: the inserted rows ARE in the source table
    after_full = build_dataset(c, "2019-11-22", mart="test_mart2")
    pd.testing.assert_frame_equal(before, _features(c))
    assert before_full.set_index("user_id").loc[3, "target"] == 0
    assert after_full.set_index("user_id").loc[3, "target"] == 1  # target CAN change


def test_pre_cutoff_insert_changes_features(fresh_db):
    c = fresh_db
    before = _features(c)
    n0 = _src_rows(c)
    _insert(c, "2019-11-21 10:00:00", "view", 3)
    _rebuild_source(c)
    assert _src_rows(c) == n0 + 1
    after = _features(c)
    assert not before.equals(after)
    assert after.set_index("user_id").loc[3, "views_1d"] == before.set_index("user_id").loc[3, "views_1d"] + 1
