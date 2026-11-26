-- Блок 2. Коммерческая аналитика. Запросы отделены строкой `-- name: <id>`; плейсхолдеры {raw}/{mart} подставляет named_query.
-- Деньги в у.е. (валюта датасета). GMV = сумма цен событий purchase. Заказ = (день, user_session) с покупкой:
-- в датасете нет номера заказа, поэтому сессия с покупкой - лучшее доступное приближение (две покупки в одной сессии = один заказ).

-- name: gmv_daily
SELECT
    toDate(event_time) AS date,
    sumIf(price, event_type = 'purchase') AS gmv,
    countIf(event_type = 'purchase') AS purchases,
    uniqExactIf(user_session, event_type = 'purchase') AS orders
FROM {mart}.events_clean_t
GROUP BY date
ORDER BY date

-- name: aov_daily
-- Средний чек = GMV дня / число заказов дня; median_order - медиана суммы заказа (устойчива к редким дорогим заказам).
SELECT
    date,
    sum(order_value) AS gmv,
    count() AS orders,
    gmv / orders AS aov,
    quantileExact(0.5)(order_value) AS median_order
FROM
(
    SELECT toDate(event_time) AS date, user_session, sum(price) AS order_value
    FROM {mart}.events_clean_t
    WHERE event_type = 'purchase'
    GROUP BY date, user_session
)
GROUP BY date
ORDER BY date

-- name: revenue_by_category
SELECT
    splitByChar('.', category_n)[1] AS category_l1,
    sum(price) AS revenue,
    count() AS purchases,
    revenue / sum(revenue) OVER () AS share
FROM {mart}.events_clean_t
WHERE event_type = 'purchase'
GROUP BY category_l1
ORDER BY revenue DESC

-- name: revenue_by_brand
-- brand_n = 'unknown' для пустого бренда (см. слой quality).
SELECT
    brand_n,
    sum(price) AS revenue,
    count() AS purchases,
    revenue / sum(revenue) OVER () AS share
FROM {mart}.events_clean_t
WHERE event_type = 'purchase'
GROUP BY brand_n
ORDER BY revenue DESC

-- name: abc_products
-- ABC по выручке товара (по убыванию): A - товары до 80% накопленной выручки, B - до 95%, C - остальные.
-- Товар попадает в класс по накопленной доле ДО него (cum_share - share < порога), поэтому A непуст при любой концентрации.
SELECT
    product_id,
    revenue,
    share,
    cum_share,
    multiIf(cum_share - share < 0.80, 'A', cum_share - share < 0.95, 'B', 'C') AS abc
FROM
(
    SELECT
        product_id,
        revenue,
        revenue / sum(revenue) OVER () AS share,
        sum(revenue) OVER (ORDER BY revenue DESC, product_id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
            / sum(revenue) OVER () AS cum_share
    FROM
    (
        SELECT product_id, sum(price) AS revenue
        FROM {mart}.events_clean_t
        WHERE event_type = 'purchase'
        GROUP BY product_id
    )
)
ORDER BY revenue DESC, product_id

-- name: price_panel
-- Вход для estimate_elasticity. Параметры: qty - 'purchases' или 'carts' (спрос), min_days - минимум дней со спросом > 0.
-- Только дни со спросом > 0, товары с более чем одной ценой среди этих дней и не менее min_days таких дней.
-- price = медиана цен просмотров товара за день (см. product_price_daily).
SELECT product_id, date, category_l1, price, qty
FROM
(
    SELECT
        product_id, date, category_l1, price, {qty} AS qty,
        uniqExact(price) OVER (PARTITION BY product_id) AS n_prices,
        count() OVER (PARTITION BY product_id) AS n_days
    FROM {mart}.product_price_daily
    WHERE {qty} > 0 AND price > 0
)
WHERE n_prices > 1 AND n_days >= {min_days}
ORDER BY product_id, date

-- name: category_daily_revenue
-- Вход для DiD. Категория 2-го уровня (первые две части category_n; для одноуровневых - сама категория),
-- median_price - медиана цен просмотров категории за день (на уровне событий).
SELECT
    toDate(event_time) AS date,
    splitByChar('.', category_n)[1] AS category_l1,
    arrayStringConcat(arraySlice(splitByChar('.', category_n), 1, 2), '.') AS category_l2,
    sumIf(price, event_type = 'purchase') AS revenue,
    countIf(event_type = 'purchase') AS purchases,
    quantileExactIf(0.5)(price, event_type = 'view') AS median_price
FROM {mart}.events_clean_t
GROUP BY date, category_l1, category_l2
ORDER BY date, category_l2
SETTINGS max_threads = 4, max_bytes_before_external_group_by = 4000000000

-- name: events_daily
-- Контроль целостности дней: события по типам и пользователи в день (чтобы отличать скачок GMV от дыры в данных).
SELECT
    toDate(event_time) AS date,
    count() AS events,
    countIf(event_type = 'view') AS views,
    countIf(event_type = 'cart') AS carts,
    countIf(event_type = 'purchase') AS purchases,
    uniqExact(user_id) AS users
FROM {mart}.events_clean_t
GROUP BY date
ORDER BY date
