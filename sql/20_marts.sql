-- Витрины. Чистый слой материализуется один раз (events_clean — дорогое DISTINCT-представление),
-- все витрины строятся из таблицы {mart}.events_clean_t. Представление events_clean не меняется.
-- Настройки: внешняя агрегация/сортировка на диск и 4 потока, чтобы уложиться в лимит контейнера 10 ГБ.

DROP TABLE IF EXISTS {mart}.events_clean_t;

CREATE TABLE {mart}.events_clean_t
ENGINE = MergeTree
PARTITION BY toYYYYMM(event_time)
ORDER BY (user_id, event_time)
AS SELECT * FROM {mart}.events_clean
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;

DROP TABLE IF EXISTS {mart}.sessions;

CREATE TABLE {mart}.sessions
ENGINE = MergeTree
ORDER BY (user_id, start_time)
AS SELECT
    user_session,
    user_id,
    min(event_time) AS start_time,
    max(event_time) AS end_time,
    toUInt32(dateDiff('second', min(event_time), max(event_time))) AS duration_s,
    countIf(event_type = 'view') AS views,
    countIf(event_type = 'cart') AS carts,
    countIf(event_type = 'purchase') AS purchases,
    sumIf(price, event_type = 'purchase') AS revenue
FROM {mart}.events_clean_t
GROUP BY user_session, user_id
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;

-- Воронка по сессиям внутри (date, category_l1, brand_n). Ступени накопительные, чтобы purchase <= cart <= view:
--   sessions_view     - был просмотр,
--   sessions_cart     - был просмотр и (корзина или покупка),
--   sessions_purchase - был просмотр и покупка.
-- Покупки без просмотра учитываются только в revenue (revenue = вся выручка).
DROP TABLE IF EXISTS {mart}.funnel_daily;

CREATE TABLE {mart}.funnel_daily
ENGINE = MergeTree
ORDER BY (date, category_l1, brand_n)
AS SELECT
    date,
    category_l1,
    brand_n,
    countIf(has_view) AS sessions_view,
    countIf(has_view AND (has_cart OR has_purchase)) AS sessions_cart,
    countIf(has_view AND has_purchase) AS sessions_purchase,
    sum(revenue) AS revenue
FROM
(
    SELECT
        toDate(event_time) AS date,
        splitByChar('.', category_n)[1] AS category_l1,
        brand_n,
        user_session,
        user_id,
        countIf(event_type = 'view') > 0 AS has_view,
        countIf(event_type = 'cart') > 0 AS has_cart,
        countIf(event_type = 'purchase') > 0 AS has_purchase,
        sumIf(price, event_type = 'purchase') AS revenue
    FROM {mart}.events_clean_t
    GROUP BY date, category_l1, brand_n, user_session, user_id
)
GROUP BY date, category_l1, brand_n
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;

-- Цена - медиана (quantileExact(0.5)) цен просмотров товара за день,
-- если в этот день просмотров нет - медиана цен всех событий товара за день.
DROP TABLE IF EXISTS {mart}.product_price_daily;

CREATE TABLE {mart}.product_price_daily
ENGINE = MergeTree
ORDER BY (product_id, date)
AS SELECT
    toDate(event_time) AS date,
    product_id,
    anyHeavy(splitByChar('.', category_n)[1]) AS category_l1,
    if(countIf(event_type = 'view') > 0,
       quantileExactIf(0.5)(price, event_type = 'view'),
       quantileExact(0.5)(price)) AS price,
    countIf(event_type = 'view') AS views,
    countIf(event_type = 'cart') AS carts,
    countIf(event_type = 'purchase') AS purchases
FROM {mart}.events_clean_t
GROUP BY date, product_id
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;

DROP TABLE IF EXISTS {mart}.user_daily;

CREATE TABLE {mart}.user_daily
ENGINE = MergeTree
ORDER BY (user_id, date)
AS SELECT
    toDate(event_time) AS date,
    user_id,
    countIf(event_type = 'view') AS views,
    countIf(event_type = 'cart') AS carts,
    countIf(event_type = 'purchase') AS purchases,
    sumIf(price, event_type = 'purchase') AS revenue
FROM {mart}.events_clean_t
GROUP BY date, user_id
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;

-- cohort_week - понедельник недели первой покупки пользователя.
DROP TABLE IF EXISTS {mart}.cohorts;

CREATE TABLE {mart}.cohorts
ENGINE = MergeTree
ORDER BY (cohort_week, user_id, purchase_week)
AS SELECT
    user_id,
    min(purchase_week) OVER (PARTITION BY user_id) AS cohort_week,
    purchase_week,
    purchases,
    revenue
FROM
(
    SELECT
        user_id,
        toMonday(toDate(event_time)) AS purchase_week,
        count() AS purchases,
        sum(price) AS revenue
    FROM {mart}.events_clean_t
    WHERE event_type = 'purchase'
    GROUP BY user_id, purchase_week
)
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000;
