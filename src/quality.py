"""Data quality report over the raw events table."""
import pandas as pd

# Spill big aggregations to disk so the full 110M-row table fits a 10 GB container.
_SETTINGS = {
    "max_bytes_before_external_group_by": 4_000_000_000,
    "max_bytes_before_external_sort": 4_000_000_000,
    "max_threads": 4,
}


def _one(client, sql: str):
    return client.query(sql, settings=_SETTINGS).result_rows[0]


def quality_report(client, raw: str = "raw", bot_daily_views: int = 1000) -> pd.DataFrame:
    """Return DataFrame[check, rows, share] with data-quality counters.

    share = rows / relevant denominator:
    - empty_brand, empty_category, zero_price, duplicates, bot_events: all events;
    - bot_users: all distinct users;
    - purchase_without_view_session: all purchase events.
    Definitions:
    - zero_price: price <= 0;
    - duplicates: extra copies of fully identical rows (count() - count of distinct rows);
    - bot_users: users with more than `bot_daily_views` views in any one UTC day;
    - purchase_without_view_session: purchases whose user_session has no view
      of the same product_id (a session with views of other products only still counts).
    """
    total, empty_brand, empty_cat, zero_price, purchases = _one(
        client,
        f"""SELECT count(), countIf(brand = ''), countIf(category_code = ''),
                   countIf(price <= 0), countIf(event_type = 'purchase')
            FROM {raw}.events""",
    )
    (distinct_rows,) = _one(client, f"SELECT count() FROM (SELECT DISTINCT * FROM {raw}.events)")
    (users,) = _one(client, f"SELECT uniqExact(user_id) FROM {raw}.events")
    bot_users, bot_events = _one(
        client,
        f"""SELECT count(), ifNull(sum(n), 0) FROM
            (SELECT user_id, count() AS n FROM {raw}.events
             WHERE user_id IN (SELECT user_id FROM {raw}.events WHERE event_type = 'view'
                               GROUP BY user_id, toDate(event_time)
                               HAVING count() > {int(bot_daily_views)})
             GROUP BY user_id)""",
    )
    (pwv,) = _one(
        client,
        f"""WITH pk AS (SELECT user_session, product_id FROM {raw}.events WHERE event_type = 'purchase')
            SELECT count() FROM {raw}.events
            WHERE event_type = 'purchase'
              AND (user_session, product_id) NOT IN
                  (SELECT user_session, product_id FROM {raw}.events
                   WHERE event_type = 'view' AND (user_session, product_id) IN pk)""",
    )

    def share(n, d):
        return n / d if d else 0.0

    rows = [
        ("empty_brand", empty_brand, share(empty_brand, total)),
        ("empty_category", empty_cat, share(empty_cat, total)),
        ("zero_price", zero_price, share(zero_price, total)),
        ("duplicates", total - distinct_rows, share(total - distinct_rows, total)),
        ("bot_users", bot_users, share(bot_users, users)),
        ("bot_events", bot_events, share(bot_events, total)),
        ("purchase_without_view_session", pwv, share(pwv, purchases)),
    ]
    return pd.DataFrame(rows, columns=["check", "rows", "share"])
