-- Блок 1. Продуктовые метрики. Запросы отделены строкой `-- name: <id>`; плейсхолдеры {raw}/{mart} подставляет named_query.
-- Ступени воронки накопительные (как в funnel_daily): view - был просмотр; cart - просмотр и (корзина или покупка);
-- purchase - просмотр и покупка. Сессия = user_session. Активный пользователь = любое событие за период.

-- name: dau
SELECT date, uniqExact(user_id) AS dau
FROM {mart}.user_daily
GROUP BY date
ORDER BY date

-- name: wau_mau
-- Неделя = toMonday, месяц = toStartOfMonth; days = число дней с данными в периоде (первая/последняя неделя неполные).
SELECT 'week' AS grain, toMonday(date) AS period, uniqExact(date) AS days, uniqExact(user_id) AS users
FROM {mart}.user_daily
GROUP BY period
UNION ALL
SELECT 'month' AS grain, toStartOfMonth(date) AS period, uniqExact(date) AS days, uniqExact(user_id) AS users
FROM {mart}.user_daily
GROUP BY period
ORDER BY grain, period

-- name: session_stats
-- По дню начала сессии. Длительность 0 с у сессий из одного события (или всех в одну секунду).
SELECT
    toDate(start_time) AS date,
    count() AS sessions,
    uniqExact(user_id) AS users,
    sessions / users AS sessions_per_user,
    quantileExact(0.5)(duration_s) AS median_duration_s,
    quantileExact(0.9)(duration_s) AS p90_duration_s,
    avg(duration_s = 0) AS share_zero_duration
FROM {mart}.sessions
GROUP BY date
ORDER BY date

-- name: funnel_total
-- По таблице сессий (а не по funnel_daily: там сессия учитывается в каждой ячейке категория x бренд).
-- avg_check = выручка сессий с покупкой / число таких сессий (чек сессии).
SELECT
    countIf(views > 0) AS view,
    countIf(views > 0 AND (carts > 0 OR purchases > 0)) AS cart,
    countIf(views > 0 AND purchases > 0) AS purchase,
    cart / view AS conv_view_cart,
    purchase / cart AS conv_cart_purchase,
    purchase / view AS conv_view_purchase,
    sumIf(revenue, views > 0 AND purchases > 0) AS funnel_revenue,
    sumIf(revenue, purchases > 0) / countIf(purchases > 0) AS avg_check
FROM {mart}.sessions

-- name: funnel_by_category
-- Воронка по сессиям внутри category_l1 (первая часть category_code, 'unknown' для пустых).
-- Считаем по events_clean_t, а не по funnel_daily: в витрине сессия повторяется по брендам, это занижает конверсию.
SELECT
    category_l1,
    countIf(has_view) AS view,
    countIf(has_view AND (has_cart OR has_purchase)) AS cart,
    countIf(has_view AND has_purchase) AS purchase,
    cart / view AS conv_view_cart,
    purchase / cart AS conv_cart_purchase,
    purchase / view AS conv_view_purchase,
    sum(revenue) AS revenue
FROM
(
    SELECT
        user_session, user_id,
        splitByChar('.', category_n)[1] AS category_l1,
        countIf(event_type = 'view') > 0 AS has_view,
        countIf(event_type = 'cart') > 0 AS has_cart,
        countIf(event_type = 'purchase') > 0 AS has_purchase,
        sumIf(price, event_type = 'purchase') AS revenue
    FROM {mart}.events_clean_t
    GROUP BY user_session, user_id, category_l1
)
GROUP BY category_l1
ORDER BY view DESC
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000

-- name: funnel_by_price_band
-- Цена товара = медиана его дневных цен за период; ценовая группа 1..5 = квинтиль цены товара внутри category_l1
-- (границы по 0.2/0.4/0.6/0.8 квантилям цен товаров категории; 1 - самые дешёвые). Воронка по сессиям внутри (категория, группа).
WITH
    prod AS
    (
        SELECT product_id, anyHeavy(category_l1) AS category_l1, quantileExact(0.5)(price) AS p
        FROM {mart}.product_price_daily
        GROUP BY product_id
    ),
    bounds AS
    (
        SELECT category_l1, quantilesExact(0.2, 0.4, 0.6, 0.8)(p) AS q
        FROM prod
        GROUP BY category_l1
    ),
    banded AS
    (
        SELECT
            prod.product_id AS product_id,
            prod.category_l1 AS category_l1,
            toUInt8(1 + (p > q[1]) + (p > q[2]) + (p > q[3]) + (p > q[4])) AS price_band
        FROM prod
        INNER JOIN bounds ON prod.category_l1 = bounds.category_l1
    )
SELECT
    category_l1,
    price_band,
    countIf(has_view) AS view,
    countIf(has_view AND (has_cart OR has_purchase)) AS cart,
    countIf(has_view AND has_purchase) AS purchase,
    cart / view AS conv_view_cart,
    purchase / cart AS conv_cart_purchase,
    purchase / view AS conv_view_purchase,
    sum(revenue) AS revenue
FROM
(
    SELECT
        e.user_session AS user_session, e.user_id AS user_id,
        b.category_l1 AS category_l1, b.price_band AS price_band,
        countIf(e.event_type = 'view') > 0 AS has_view,
        countIf(e.event_type = 'cart') > 0 AS has_cart,
        countIf(e.event_type = 'purchase') > 0 AS has_purchase,
        sumIf(e.price, e.event_type = 'purchase') AS revenue
    FROM {mart}.events_clean_t AS e
    INNER JOIN banded AS b ON e.product_id = b.product_id
    GROUP BY user_session, user_id, category_l1, price_band
)
GROUP BY category_l1, price_band
ORDER BY category_l1, price_band
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000

-- name: time_to_purchase
-- Для пары (пользователь, товар): от первого просмотра до первой покупки, минуты. Пары, где первое событие-просмотр
-- позже первой покупки или просмотров нет, исключены. category_l1 = 'ALL' - все категории.
WITH t AS
(
    SELECT
        anyHeavy(splitByChar('.', category_n)[1]) AS category_l1,
        dateDiff('second', minIf(event_time, event_type = 'view'), minIf(event_time, event_type = 'purchase')) / 60 AS minutes,
        minIf(event_time, event_type = 'view') <= minIf(event_time, event_type = 'purchase') AS ok
    FROM {mart}.events_clean_t
    GROUP BY user_id, product_id
    HAVING countIf(event_type = 'view') > 0 AND countIf(event_type = 'purchase') > 0
)
SELECT category_l1, n, median_min, p90_min FROM
(
    SELECT 'ALL' AS category_l1, count() AS n, quantileExact(0.5)(minutes) AS median_min, quantileExact(0.9)(minutes) AS p90_min
    FROM t WHERE ok
    UNION ALL
    SELECT category_l1, count() AS n, quantileExact(0.5)(minutes) AS median_min, quantileExact(0.9)(minutes) AS p90_min
    FROM t WHERE ok GROUP BY category_l1
)
ORDER BY n DESC
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000

-- name: time_to_purchase_hist
-- Распределение времени от первого просмотра товара до покупки по корзинам времени (те же пары, что в time_to_purchase).
SELECT
    multiIf(minutes < 5, 1, minutes < 30, 2, minutes < 60, 3, minutes < 360, 4, minutes < 1440, 5, minutes < 10080, 6, 7) AS bucket_order,
    multiIf(bucket_order = 1, '< 5 мин', bucket_order = 2, '5-30 мин', bucket_order = 3, '30-60 мин', bucket_order = 4, '1-6 ч',
            bucket_order = 5, '6-24 ч', bucket_order = 6, '1-7 дн', '> 7 дн') AS bucket,
    count() AS n
FROM
(
    SELECT
        dateDiff('second', minIf(event_time, event_type = 'view'), minIf(event_time, event_type = 'purchase')) / 60 AS minutes,
        minIf(event_time, event_type = 'view') <= minIf(event_time, event_type = 'purchase') AS ok
    FROM {mart}.events_clean_t
    GROUP BY user_id, product_id
    HAVING countIf(event_type = 'view') > 0 AND countIf(event_type = 'purchase') > 0
)
WHERE ok
GROUP BY bucket_order, bucket
ORDER BY bucket_order
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000, max_bytes_before_external_sort = 4000000000

-- name: cohort_retention
-- Когорта = неделя первой покупки в данных (toMonday); week_n = недель с момента когорты; buyers = пользователи с покупкой
-- в неделю week_n (в неделю 0 - вся когорта); retention = buyers / cohort_size. Недели после последней недели данных не выводятся.
WITH
    (SELECT max(purchase_week) FROM {mart}.cohorts) AS last_week,
    c AS
    (
        SELECT cohort_week, uniqExact(user_id) AS cohort_size
        FROM {mart}.cohorts
        GROUP BY cohort_week
    ),
    b AS
    (
        SELECT cohort_week, toUInt32(dateDiff('week', cohort_week, purchase_week)) AS week_n,
               uniqExact(user_id) AS buyers, sum(purchases) AS purchases, sum(revenue) AS revenue
        FROM {mart}.cohorts
        GROUP BY cohort_week, week_n
    )
SELECT
    g.cohort_week AS cohort_week,
    g.week_n AS week_n,
    g.cohort_size AS cohort_size,
    b.buyers AS buyers,
    b.buyers / g.cohort_size AS retention,
    b.purchases AS purchases,
    b.revenue AS revenue
FROM
(
    SELECT cohort_week, cohort_size,
           arrayJoin(range(toUInt32(dateDiff('week', cohort_week, last_week)) + 1)) AS week_n
    FROM c
) AS g
LEFT JOIN b ON g.cohort_week = b.cohort_week AND toUInt32(g.week_n) = b.week_n
ORDER BY cohort_week, week_n