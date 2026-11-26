def test_sessions_u1_full_funnel(loaded, client):
    row = client.query("SELECT views, carts, purchases FROM test_mart.sessions WHERE user_id=1 AND user_session='s1a'").first_row
    assert row == (1, 1, 1)


def test_funnel_conversion_le_one(loaded, client):
    assert client.command("SELECT countIf(sessions_purchase > sessions_cart OR sessions_cart > sessions_view) FROM test_mart.funnel_daily") == 0


def test_funnel_unknown_brand_counted(loaded, client):
    assert client.command("SELECT count() FROM test_mart.funnel_daily WHERE brand_n = 'unknown'") > 0


def test_revenue_includes_purchase_without_view(loaded, client):
    total = client.command("SELECT sum(price) FROM test_mart.events_clean WHERE event_type='purchase'")
    assert abs(float(client.command("SELECT sum(revenue) FROM test_mart.funnel_daily")) - float(total)) < 0.01


def test_price_change_detected(loaded, client):
    # fixture has three distinct prices for product 100: 500.5, 520.0, 480.0 (plan said 2)
    assert client.command("SELECT uniqExact(price) FROM test_mart.product_price_daily WHERE product_id=100") == 3


def test_sessions_totals_match_clean(loaded, client):
    n = client.command("SELECT count() FROM test_mart.events_clean")
    assert client.command("SELECT sum(views + carts + purchases) FROM test_mart.sessions") == n


def test_user_daily_revenue_matches(loaded, client):
    total = client.command("SELECT sum(price) FROM test_mart.events_clean WHERE event_type='purchase'")
    assert abs(float(client.command("SELECT sum(revenue) FROM test_mart.user_daily")) - float(total)) < 0.01


def test_cohorts_u7_first_purchase_week(loaded, client):
    # u7 first purchase 2019-11-25 (Monday) -> cohort_week 2019-11-25
    assert str(client.command("SELECT min(cohort_week) FROM test_mart.cohorts WHERE user_id=7")) == "2019-11-25"
    assert client.command("SELECT countIf(purchase_week < cohort_week) FROM test_mart.cohorts") == 0


def test_cohorts_only_buyers(loaded, client):
    assert client.command("SELECT uniqExact(user_id) FROM test_mart.cohorts") == \
        client.command("SELECT uniqExact(user_id) FROM test_mart.events_clean WHERE event_type='purchase'")


def test_marts_are_mergetree(loaded, client):
    engines = client.query(
        "SELECT engine FROM system.tables WHERE database='test_mart' AND name IN "
        "('sessions','funnel_daily','product_price_daily','user_daily','cohorts')"
    ).result_rows
    assert len(engines) == 5 and all(e[0] == "MergeTree" for e in engines)
