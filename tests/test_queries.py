from pathlib import Path

import pytest

from src.queries import named_query

SQL = Path(__file__).resolve().parent.parent / "sql"
F = SQL / "30_product.sql"


def q(client, name):
    return named_query(client, F, name, raw="test_raw", mart="test_mart")


def test_named_query_funnel_total(loaded, client):
    df = named_query(client, SQL / "30_product.sql", "funnel_total", mart="test_mart")
    assert {"view", "cart", "purchase"} <= set(df.columns) and (df["purchase"] <= df["cart"]).all()


def test_named_query_unknown_name(loaded, client):
    with pytest.raises(KeyError, match="no_such_query"):
        named_query(client, F, "no_such_query", mart="test_mart")


def test_named_query_params(client, tmp_path):
    f = tmp_path / "x.sql"
    f.write_text("-- header\n-- name: a\nSELECT {n} AS v;\n-- name: b\nSELECT 2 AS v\n")
    assert named_query(client, f, "a", n=5)["v"].iloc[0] == 5
    assert named_query(client, f, "b")["v"].iloc[0] == 2


def test_funnel_total_values(loaded, client):
    r = q(client, "funnel_total").iloc[0]
    assert r["view"] >= r["cart"] >= r["purchase"] > 0
    for c in ("conv_view_cart", "conv_cart_purchase", "conv_view_purchase"):
        assert 0 <= r[c] <= 1
    assert r["avg_check"] > 0


def test_dau(loaded, client):
    df = q(client, "dau")
    assert list(df.columns) == ["date", "dau"]
    assert (df["dau"] > 0).all() and df["date"].is_monotonic_increasing
    assert df.loc[df["date"].astype(str) == "2019-10-01", "dau"].iloc[0] == 1  # only u1


def test_wau_mau(loaded, client):
    df = q(client, "wau_mau")
    assert {"grain", "period", "days", "users"} <= set(df.columns)
    assert set(df["grain"]) == {"week", "month"}
    total = client.command("SELECT uniqExact(user_id) FROM test_mart.user_daily")
    month = df[df["grain"] == "month"]
    assert (month["users"] <= total).all() and (df["users"] > 0).all()


def test_session_stats(loaded, client):
    df = q(client, "session_stats")
    assert {"date", "sessions", "users", "sessions_per_user", "median_duration_s", "p90_duration_s"} <= set(df.columns)
    assert df["sessions"].sum() == client.command("SELECT count() FROM test_mart.sessions")
    assert (df["sessions_per_user"] >= 1).all() and (df["p90_duration_s"] >= df["median_duration_s"]).all()


def test_funnel_by_category(loaded, client):
    df = q(client, "funnel_by_category")
    assert {"category_l1", "view", "cart", "purchase", "revenue"} <= set(df.columns)
    assert ((df["purchase"] <= df["cart"]) & (df["cart"] <= df["view"])).all()
    assert df["conv_view_purchase"].between(0, 1).all()
    assert "electronics" in set(df["category_l1"])


def test_funnel_by_price_band(loaded, client):
    df = q(client, "funnel_by_price_band")
    assert {"category_l1", "price_band", "view", "cart", "purchase"} <= set(df.columns)
    assert df["price_band"].between(1, 5).all()
    assert ((df["purchase"] <= df["cart"]) & (df["cart"] <= df["view"])).all()
    # electronics fixture products span several prices -> more than one band
    assert df[df["category_l1"] == "electronics"]["price_band"].nunique() > 1


def test_time_to_purchase(loaded, client):
    df = q(client, "time_to_purchase")
    assert {"category_l1", "n", "median_min", "p90_min"} <= set(df.columns)
    allrow = df[df["category_l1"] == "ALL"].iloc[0]
    assert allrow["n"] >= 1 and 0 <= allrow["median_min"] <= allrow["p90_min"]
    # u1: view 00:00:04 -> purchase 00:05:30 of product 100 = 5.43 min; u5 never bought
    assert allrow["median_min"] < 10


def test_time_to_purchase_hist(loaded, client):
    df = q(client, "time_to_purchase_hist")
    assert {"bucket_order", "bucket", "n"} <= set(df.columns)
    allrow = q(client, "time_to_purchase")
    assert df["n"].sum() == allrow[allrow["category_l1"] == "ALL"].iloc[0]["n"]


def test_cohort_retention(loaded, client):
    df = q(client, "cohort_retention")
    assert {"cohort_week", "week_n", "cohort_size", "buyers", "retention"} <= set(df.columns)
    assert df["retention"].between(0, 1).all()
    w0 = df[df["week_n"] == 0]
    assert (w0["retention"] == 1).all()
    assert w0["cohort_size"].sum() == client.command("SELECT uniqExact(user_id) FROM test_mart.cohorts")