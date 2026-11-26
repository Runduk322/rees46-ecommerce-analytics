CREATE TABLE IF NOT EXISTS {raw}.events
(
    event_time    DateTime('UTC'),
    event_type    LowCardinality(String),
    product_id    UInt64,
    category_id   UInt64,
    category_code LowCardinality(String),
    brand         LowCardinality(String),
    price         Float32,
    user_id       UInt64,
    user_session  String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(event_time)
ORDER BY (user_id, event_time);
