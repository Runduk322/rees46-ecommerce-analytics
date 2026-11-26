-- Чистый слой: представление без копирования данных.
-- Правила: price > 0, без полных дублей, без ботов (> {bot_daily_views} просмотров за день).
CREATE DATABASE IF NOT EXISTS {mart};

CREATE OR REPLACE VIEW {mart}.events_clean AS
SELECT DISTINCT
    event_time, event_type, product_id, category_id, category_code, brand, price, user_id, user_session,
    if(brand = '', 'unknown', brand) AS brand_n,
    if(category_code = '', 'unknown', category_code) AS category_n
FROM {raw}.events
WHERE price > 0
  AND user_id NOT IN
  (
      SELECT user_id
      FROM {raw}.events
      WHERE event_type = 'view'
      GROUP BY user_id, toDate(event_time)
      HAVING count() > {bot_daily_views}
  );
