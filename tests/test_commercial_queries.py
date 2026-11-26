from pathlib import Path

from src.queries import named_query

F = Path(__file__).resolve().parent.parent / "sql" / "40_commercial.sql"


def q(client, name, **p):
    return named_query(client, F, name, mart="test_mart", **p)


def test_gmv_daily_matches_marts(loaded, client):
    df = q(client, "gmv_daily")
    assert {"date", "gmv", "purchases", "orders"} <= set(df.columns)
    total = float(client.command("SELECT sumIf(price, event_type='purchase') FROM test_mart.events_clean_t"))
    assert abs(df["gmv"].sum() - total) < 1e-6
    assert (df["orders"] <= df["purchases"]).all()


def test_aov_daily(loaded, client):
    df = q(client, "aov_daily")
    assert {"date", "gmv", "orders", "aov", "median_order"} <= set(df.columns)
    assert ((df["aov"] - df["gmv"] / df["orders"]).abs() < 1e-6).all()


def test_revenue_by_category(loaded, client):
    df = q(client, "revenue_by_category")
    assert {"category_l1", "revenue", "purchases", "share"} <= set(df.columns)
    assert abs(df["share"].sum() - 1) < 1e-9
    assert df["revenue"].is_monotonic_decreasing


def test_revenue_by_brand(loaded, client):
    df = q(client, "revenue_by_brand")
    assert {"brand_n", "revenue", "share"} <= set(df.columns)


def test_abc_products(loaded, client):
    df = q(client, "abc_products")
    assert {"product_id", "revenue", "share", "cum_share", "abc"} <= set(df.columns)
    assert set(df["abc"]) <= {"A", "B", "C"} and df["cum_share"].iloc[-1] > 0.999
    assert df["product_id"].is_unique
    if (df["abc"] == "A").any() and (df["abc"] == "C").any():
        assert df[df["abc"] == "A"]["revenue"].min() >= df[df["abc"] == "C"]["revenue"].max()


def test_price_panel(loaded, client):
    df = q(client, "price_panel", qty="purchases", min_days=1)
    assert list(df.columns) == ["product_id", "date", "category_l1", "price", "qty"]
    assert (df["qty"] > 0).all()
    df2 = q(client, "price_panel", qty="carts", min_days=1)
    assert (df2["qty"] > 0).all()


def test_category_daily_revenue(loaded, client):
    df = q(client, "category_daily_revenue")
    assert {"date", "category_l1", "category_l2", "revenue", "purchases", "median_price"} <= set(df.columns)
    total = float(client.command("SELECT sumIf(price, event_type='purchase') FROM test_mart.events_clean_t"))
    assert abs(df["revenue"].sum() - total) < 1e-6


def test_events_daily(loaded, client):
    df = q(client, "events_daily")
    assert {"date", "events", "views", "carts", "purchases", "users"} <= set(df.columns)
    assert (df["events"] == df["views"] + df["carts"] + df["purchases"]).all()
    assert df["events"].sum() == client.command("SELECT count() FROM test_mart.events_clean_t")
