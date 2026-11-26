from src.quality import quality_report


def test_clean_drops_zero_price(loaded, client):
    assert client.command("SELECT countIf(price <= 0) FROM test_mart.events_clean") == 0


def test_clean_drops_duplicates(loaded, client):
    n = client.command("SELECT count() FROM test_mart.events_clean")
    d = client.command("SELECT count() FROM (SELECT DISTINCT * FROM test_mart.events_clean)")
    assert n - d == 0


def test_clean_excludes_bot(loaded, client):
    assert client.command("SELECT countIf(user_id = 9) FROM test_mart.events_clean") == 0


def test_clean_unknown_labels(loaded, client):
    assert client.command("SELECT countIf(brand_n = '' OR category_n = '') FROM test_mart.events_clean") == 0
    assert client.command("SELECT countIf(brand_n = 'unknown') FROM test_mart.events_clean") > 0


def test_clean_is_view(loaded, client):
    assert client.command("SELECT engine FROM system.tables WHERE database='test_mart' AND name='events_clean'") == "View"


def test_quality_report_checks(loaded, client):
    r = quality_report(client, raw="test_raw").set_index("check")
    assert r.loc["zero_price", "rows"] == 2 and r.loc["bot_users", "rows"] == 1
    assert r.loc["duplicates", "rows"] == 1
    assert r.loc["bot_events", "rows"] >= 1200
    assert r.loc["empty_brand", "rows"] >= 1
    assert r.loc["purchase_without_view_session", "rows"] >= 1
    assert (r["share"] >= 0).all() and (r["share"] <= 1).all()
