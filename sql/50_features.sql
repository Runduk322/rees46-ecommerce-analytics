-- Признаки модели на дату среза. Параметры: {cutoff} (YYYY-MM-DD), {horizon_days}, {mart}.
-- Источник: {mart}.events_clean_t (материализованная копия чистого слоя, ORDER BY user_id, event_time).
-- Признаки считаются ТОЛЬКО по событиям event_time < cutoff (00:00:00 UTC даты среза, строго меньше).
-- Таргет: покупка в [cutoff, cutoff + horizon_days). Пользователи: >= 1 события до среза.
-- Окно Nd = [cutoff - N суток, cutoff). Определения - в docs/decisions.md.
-- abandoned_carts_7d: пары (сессия, товар) с корзиной в окне 7 суток без покупки этого товара
-- в той же сессии внутри того же окна.
WITH
    toDateTime('{cutoff}', 'UTC') AS c,
    c + INTERVAL {horizon_days} DAY AS c_end
SELECT
    f.user_id AS user_id,
    toDate('{cutoff}') AS cutoff,
    (toUnixTimestamp(c) - toUnixTimestamp(f.last_event)) / 86400. AS recency_days,
    f.frequency_purchases AS frequency_purchases,
    f.monetary AS monetary,
    f.views_1d AS views_1d, f.views_3d AS views_3d, f.views_7d AS views_7d, f.views_14d AS views_14d,
    f.carts_1d AS carts_1d, f.carts_3d AS carts_3d, f.carts_7d AS carts_7d, f.carts_14d AS carts_14d,
    a.abandoned AS abandoned_carts_7d,
    f.n_categories_14d AS n_categories_14d,
    f.avg_viewed_price_14d AS avg_viewed_price_14d,
    f.sessions_7d AS sessions_7d,
    f.target AS target
FROM
(
    SELECT
        user_id,
        maxIf(event_time, event_time < c) AS last_event,
        countIf(event_type = 'purchase' AND event_time < c) AS frequency_purchases,
        sumIf(toFloat64(price), event_type = 'purchase' AND event_time < c) AS monetary,
        countIf(event_type = 'view' AND event_time >= c - INTERVAL 1 DAY AND event_time < c) AS views_1d,
        countIf(event_type = 'view' AND event_time >= c - INTERVAL 3 DAY AND event_time < c) AS views_3d,
        countIf(event_type = 'view' AND event_time >= c - INTERVAL 7 DAY AND event_time < c) AS views_7d,
        countIf(event_type = 'view' AND event_time >= c - INTERVAL 14 DAY AND event_time < c) AS views_14d,
        countIf(event_type = 'cart' AND event_time >= c - INTERVAL 1 DAY AND event_time < c) AS carts_1d,
        countIf(event_type = 'cart' AND event_time >= c - INTERVAL 3 DAY AND event_time < c) AS carts_3d,
        countIf(event_type = 'cart' AND event_time >= c - INTERVAL 7 DAY AND event_time < c) AS carts_7d,
        countIf(event_type = 'cart' AND event_time >= c - INTERVAL 14 DAY AND event_time < c) AS carts_14d,
        uniqExactIf(category_n, category_n != 'unknown' AND event_time >= c - INTERVAL 14 DAY AND event_time < c) AS n_categories_14d,
        avgIf(toFloat64(price), event_type = 'view' AND event_time >= c - INTERVAL 14 DAY AND event_time < c) AS avg_viewed_price_14d,
        uniqExactIf(user_session, event_time >= c - INTERVAL 7 DAY AND event_time < c) AS sessions_7d,
        toUInt8(countIf(event_type = 'purchase' AND event_time >= c) > 0) AS target
    FROM {mart}.events_clean_t
    WHERE event_time < c_end
    GROUP BY user_id
    HAVING countIf(event_time < c) > 0
) AS f
LEFT JOIN
(
    SELECT user_id, countIf(has_cart AND NOT has_purchase) AS abandoned
    FROM
    (
        SELECT
            user_id, user_session, product_id,
            countIf(event_type = 'cart') > 0 AS has_cart,
            countIf(event_type = 'purchase') > 0 AS has_purchase
        FROM {mart}.events_clean_t
        WHERE event_time >= c - INTERVAL 7 DAY AND event_time < c
        GROUP BY user_id, user_session, product_id
    )
    GROUP BY user_id
) AS a ON f.user_id = a.user_id
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 3000000000,
         max_bytes_before_external_sort = 3000000000, join_use_nulls = 0
