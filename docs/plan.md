# REES46 E-commerce Analytics: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Публичный репозиторий для портфолио. 110 млн событий REES46 загружены в ClickHouse (Docker). Четыре блока анализа: качество, продукт, коммерция, модель. Есть дашборд Power BI и README с выводами в деньгах.

**Architecture:**
- ClickHouse в Docker хранит сырые события (`raw`) и витрины (`mart`), которые пересоздаются из SQL-файлов.
- Python (`src/`) делает загрузку, запуск SQL, оценку эффектов и модель. Тяжёлая агрегация идёт в ClickHouse, в pandas приходят только агрегаты и признаки.
- Ноутбуки — тонкий слой: они вызывают `src/` и рисуют графики.

**Tech Stack:**
- ClickHouse (Docker Desktop + WSL2);
- Python 3.12: clickhouse-connect, pandas, statsmodels, scikit-learn, lightgbm, shap, plotly, pytest;
- Power BI (ODBC или Parquet).

**Spec:** `D:\Claude Projects\career\portfolio\2026-11-26-rees46-ecommerce-design.md`

**Repo:** `D:\Claude Projects\rees46-ecommerce-analytics` (git, публикуется на github.com/Runduk322).
**Data:** `D:\data\rees46\raw` (вне репозитория).

## Global Constraints

- Все данные и образ Docker хранятся только на D. На C свободно 21 ГБ.
- В git не попадают сырые данные, `.env`, токены Kaggle и `*.parquet`. Это закрывает `.gitignore` с первого коммита.
- Образ `clickhouse/clickhouse-server` с зафиксированной LTS-версией (тег выбирается при установке и вписывается в compose). Лимит памяти контейнера 10 ГБ, 6 CPU (WSL VM: 12 ГБ, 8 CPU).
- Порты 8123 (HTTP) и 9000 (native). Пользователь и пароль берутся из `.env`, в репозитории лежит `.env.example`.
- Все SQL-файлы используют плейсхолдеры `{raw}` и `{mart}` вместо имён баз, чтобы тесты шли в `test_raw` и `test_mart`.
- Время хранится и считается в UTC. Дни — `toDate(event_time)` в UTC.
- Период — только 2019-10-01 … 2019-11-30.
- Квазиэксперименты в README и ноутбуках не называются A/B-тестами. При каждом причинном выводе стоит оговорка.
- Признаки модели считаются только по событиям строго до среза `cutoff`.
- Бюджет 0 ₸, никаких облаков.

## Review Focus

1. **Пустые `brand`/`category_code`.** Такие события не теряются из итогов, а попадают в группу `'unknown'`. Тест: Task 4 `test_funnel_unknown_brand_counted`.
2. **Покупка без просмотра в той же сессии.** Конверсия воронки не превышает 1, потому что шаги считаются по сессиям, достигшим шага. Тест: Task 4 `test_funnel_conversion_le_one`.
3. **Формат `event_time` с суффиксом `" UTC"`.** Загрузка парсит его корректно и падает громко, если число строк в базе не совпало с CSV. Тесты: Task 2 `test_load_parses_utc`, `test_load_rowcount_mismatch_raises`.
4. **Пользователи, впервые появившиеся после среза.** В выборку модели они не входят, их будущие покупки не текут в признаки. Тест: Task 7 `test_no_leakage_after_cutoff`, `test_new_users_after_cutoff_excluded`.
5. **Дни без продаж товара в эластичности.** `log(0)` не ломает оценку: в регрессию идут только дни с qty > 0, и это задокументировано. Тест: Task 6 `test_elasticity_ignores_zero_qty_days`.

---

### Task 0: Установка WSL2 и Docker (делает пользователь)

Нужны права администратора, поэтому это ручные шаги, а не код.

- [ ] **Step 1:** В PowerShell от администратора: `wsl --install`, затем перезагрузка.
- [ ] **Step 2:** Установить Docker Desktop. В Settings → Resources → Advanced → Disk image location указать `D:\docker`. Apply & restart.
- [ ] **Step 3:** Проверка: `docker run --rm hello-world`. Ожидается «Hello from Docker!».
- [ ] **Step 4:** Создать аккаунт Kaggle и API-токен, положить `kaggle.json` в `%USERPROFILE%\.kaggle\`.

### Task 1: Каркас репозитория и ClickHouse в Docker

**Files:**
- Create: `.gitignore`, `.env.example`, `docker-compose.yml`, `requirements.txt`, `src/__init__.py`, `src/db.py`, `src/sqlrun.py`, `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Produces:
  - `src/db.py`: `get_client(database: str = "default") -> clickhouse_connect.driver.Client`. Читает `CH_HOST` (по умолчанию localhost), `CH_PORT=8123`, `CH_USER`, `CH_PASSWORD` из `.env` через python-dotenv.
  - `src/sqlrun.py`: `run_sql_file(client, path: Path, raw: str = "raw", mart: str = "mart", **params) -> None`. Подставляет `{raw}`, `{mart}` и `params` через `str.format`, делит текст на запросы по `;` и выполняет каждый непустой запрос.
  - `tests/conftest.py`:
    - фикстура `client` (сессионная): создаёт базы `test_raw` и `test_mart`, в конце удаляет;
    - фикстура `loaded` (сессионная): загружает `tests/fixtures/events_small.csv` (появится в Task 2) и прогоняет `sql/00_raw.sql`, `sql/10_quality.sql` и `sql/20_marts.sql` с `raw="test_raw"`, `mart="test_mart"`.

- [ ] **Step 1:** `git init`. В `.gitignore`: `.env`, `data/`, `*.csv` (кроме `tests/fixtures/*.csv`), `*.parquet`, `.venv/`, `__pycache__/`, `.ipynb_checkpoints/`.
- [ ] **Step 2:** Описать `docker-compose.yml`:
  - сервис `clickhouse`: зафиксированный LTS-тег, порты `8123:8123` и `9000:9000`;
  - тома `D:/data/rees46/clickhouse:/var/lib/clickhouse` и `D:/data/rees46/raw:/data/raw:ro`;
  - `env_file: .env` (`CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`), `mem_limit: 16g`, `ulimits nofile 262144`.
- [ ] **Step 3:** Создать venv на Python 3.12, установить `requirements.txt` с зафиксированными версиями.
- [ ] **Step 4: Написать падающий тест** `tests/test_db.py`:
  ```python
  def test_clickhouse_alive(client):
      assert client.command("SELECT 1") == 1

  def test_run_sql_file_substitutes_db(client, tmp_path):
      f = tmp_path / "t.sql"
      f.write_text("CREATE TABLE IF NOT EXISTS {mart}.t (x UInt8) ENGINE=Memory; INSERT INTO {mart}.t VALUES (7);")
      run_sql_file(client, f, mart="test_mart")
      assert client.command("SELECT x FROM test_mart.t") == 7
  ```
- [ ] **Step 5:** `pytest tests/test_db.py -v` → FAIL (нет `src.db`).
- [ ] **Step 6:** Реализовать `get_client` и `run_sql_file`, выполнить `docker compose up -d`.
- [ ] **Step 7:** `pytest tests/test_db.py -v` → PASS.
- [ ] **Step 8:** Commit `feat: clickhouse in docker, db helpers`.

### Task 2: Загрузка сырых событий

**Files:**
- Create: `sql/00_raw.sql`, `src/load.py`, `tests/fixtures/events_small.csv`, `tests/test_load.py`

**Interfaces:**
- Consumes: `get_client`, `run_sql_file`.
- Produces:
  - Таблица `{raw}.events`:
    - колонки `event_time DateTime('UTC')`, `event_type LowCardinality(String)`, `product_id UInt64`, `category_id UInt64`, `category_code LowCardinality(String)`, `brand LowCardinality(String)`, `price Float32`, `user_id UInt64`, `user_session String`;
    - `ENGINE=MergeTree PARTITION BY toYYYYMM(event_time) ORDER BY (user_id, event_time)`.
  - `src/load.py`:
    - `count_csv_rows(path: Path) -> int` — без заголовка;
    - `load_csv(client, path: Path, raw: str = "raw") -> int` — вставляет данные через `client.insert_file` (формат `CSVWithNames`, настройка `date_time_input_format='best_effort'`) и возвращает число строк, добавленных этим файлом. Если оно не совпало с `count_csv_rows`, бросает `ValueError("row count mismatch: csv=…, loaded=…")`.
  - CLI: `python -m src.load D:\data\rees46\raw\2019-Oct.csv`.
  - Фикстура `events_small.csv` — около 60 строк, собранных вручную. В ней обязательно есть:
    - пользователь u1: просмотр → корзина → покупка в одной сессии;
    - пользователь u2: покупка без просмотра;
    - пустые brand и category_code;
    - строка с price = 0 и полный дубль строки;
    - бот u9: 1200 просмотров за один день — проще сгенерировать скриптом и сохранить;
    - товар p100 с двумя ценами в разные дни;
    - события до и после `2019-11-22 00:00:00 UTC`;
    - пользователь u7, который впервые появляется 2019-11-25.

- [ ] **Step 1: Падающие тесты** `tests/test_load.py`:
  ```python
  def test_load_parses_utc(loaded, client):
      t = client.command("SELECT min(event_time) FROM test_raw.events")
      assert str(t).startswith("2019-10-01")   # first fixture row "2019-10-01 00:00:04 UTC"

  def test_load_rowcount_matches(loaded, client):
      assert client.command("SELECT count() FROM test_raw.events") == count_csv_rows(FIXTURE)

  def test_load_rowcount_mismatch_raises(client, tmp_path, monkeypatch):
      monkeypatch.setattr("src.load.count_csv_rows", lambda p: 10**9)
      with pytest.raises(ValueError, match="row count mismatch"):
          load_csv(client, FIXTURE, raw="test_raw")
  ```
- [ ] **Step 2:** `pytest tests/test_load.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `sql/00_raw.sql` и `src/load.py`.
- [ ] **Step 4:** `pytest tests/test_load.py -v` → PASS.
- [ ] **Step 5:** Скачать и загрузить настоящие данные:
  - `kaggle datasets download mkechinov/ecommerce-behavior-data-from-multi-category-store -p D:\data\rees46\raw --unzip`;
  - `python -m src.load` для обоих файлов.
  - Ожидается: в логе две строки без ошибок, `SELECT count() FROM raw.events` ≈ 110 млн. Точное число записать в `docs/decisions.md`.
- [ ] **Step 6:** Commit `feat: raw events loader with row-count check`.

### Task 3: Качество данных и чистый слой

**Files:**
- Create: `sql/10_quality.sql`, `src/quality.py`, `tests/test_quality.py`, `notebooks/01_quality.ipynb`, `docs/decisions.md`

**Interfaces:**
- Consumes: `{raw}.events`.
- Produces:
  - Представление `{mart}.events_clean`: те же колонки, что у `{raw}.events`, плюс `brand_n` и `category_n` — пустое значение заменяется на `'unknown'`.
  - Правила очистки:
    - выбросить `price <= 0`;
    - убрать полные дубли (`DISTINCT` по всем колонкам);
    - исключить ботов: `user_id`, у которых в какой-то день больше `{bot_daily_views}` просмотров (по умолчанию 1000).
  - `src/quality.py`: `quality_report(client, raw="raw") -> pandas.DataFrame` с колонками `check, rows, share` для проверок:
    - `empty_brand`, `empty_category`;
    - `zero_price`, `duplicates`;
    - `bot_users`, `bot_events`;
    - `purchase_without_view_session`.

- [ ] **Step 1: Падающие тесты:**
  ```python
  def test_clean_drops_zero_price(loaded, client):
      assert client.command("SELECT countIf(price <= 0) FROM test_mart.events_clean") == 0

  def test_clean_drops_duplicates(loaded, client):
      assert client.command("SELECT count() - uniqExact(tuple(*)) FROM test_mart.events_clean") == 0

  def test_clean_excludes_bot(loaded, client):
      assert client.command("SELECT countIf(user_id = 9) FROM test_mart.events_clean") == 0

  def test_quality_report_checks(loaded, client):
      r = quality_report(client, raw="test_raw").set_index("check")
      assert r.loc["zero_price", "rows"] == 1 and r.loc["bot_users", "rows"] == 1
  ```
- [ ] **Step 2:** `pytest tests/test_quality.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `sql/10_quality.sql` (параметр `bot_daily_views=1000`) и `quality_report`.
- [ ] **Step 4:** `pytest tests/test_quality.py -v` → PASS.
- [ ] **Step 5:** Прогнать на полных данных и заполнить `notebooks/01_quality.ipynb`:
  - таблица `quality_report`;
  - распределение просмотров на пользователя в день (лог-шкала).
  - Если 1000 не подходит, выбрать новый порог по хвосту распределения и обосновать его одной строкой в `docs/decisions.md`.
- [ ] **Step 6:** Commit `feat: data quality checks and clean layer`.

### Task 4: Витрины

**Files:**
- Create: `sql/20_marts.sql`, `tests/test_marts.py`

**Interfaces:**
- Consumes: `{mart}.events_clean`.
- Produces (все таблицы на `MergeTree`, пересоздаются через `DROP` и `CREATE … AS SELECT`):
  - `{mart}.sessions`: `user_session, user_id, start_time, end_time, duration_s, views, carts, purchases, revenue`.
  - `{mart}.funnel_daily`: `date, category_l1, brand_n, sessions_view, sessions_cart, sessions_purchase, revenue`.
    - `category_l1` — часть `category_n` до первой точки.
    - `sessions_cart` — сессии, где была и корзина, и просмотр. `sessions_purchase` — сессии, где была и покупка, и корзина или просмотр. Так конверсия не превышает 1. Покупки без предыдущих шагов учитываются только в `revenue`.
  - `{mart}.product_price_daily`: `date, product_id, category_l1, price, views, carts, purchases`. Цена — медиана цены просмотров товара за день.
  - `{mart}.user_daily`: `date, user_id, views, carts, purchases, revenue`.
  - `{mart}.cohorts`: `user_id, cohort_week, purchase_week, purchases, revenue`. `cohort_week` — неделя первой покупки, начало недели в понедельник.

- [ ] **Step 1: Падающие тесты:**
  ```python
  def test_sessions_u1_full_funnel(loaded, client):
      row = client.query("SELECT views, carts, purchases FROM test_mart.sessions WHERE user_id=1").first_row
      assert row == (1, 1, 1)

  def test_funnel_conversion_le_one(loaded, client):
      assert client.command("SELECT countIf(sessions_purchase > sessions_cart OR sessions_cart > sessions_view) FROM test_mart.funnel_daily") == 0

  def test_funnel_unknown_brand_counted(loaded, client):
      assert client.command("SELECT count() FROM test_mart.funnel_daily WHERE brand_n = 'unknown'") > 0

  def test_revenue_includes_purchase_without_view(loaded, client):
      total = client.command("SELECT sum(price) FROM test_mart.events_clean WHERE event_type='purchase'")
      assert abs(client.command("SELECT sum(revenue) FROM test_mart.funnel_daily") - total) < 0.01

  def test_price_change_detected(loaded, client):
      assert client.command("SELECT uniqExact(price) FROM test_mart.product_price_daily WHERE product_id=100") == 2
  ```
- [ ] **Step 2:** `pytest tests/test_marts.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `sql/20_marts.sql`.
- [ ] **Step 4:** `pytest tests/test_marts.py -v` → PASS.
- [ ] **Step 5:** Прогнать на полных данных. Ожидается: каждая витрина строится меньше чем за 5 минут, время записать в `docs/decisions.md`.
- [ ] **Step 6:** Commit `feat: marts for sessions, funnel, prices, cohorts`.

### Task 5: Блок 1 — продуктовые метрики

**Files:**
- Create: `sql/30_product.sql` (именованные запросы, разделённые комментарием `-- name: <id>`), `src/queries.py`, `tests/test_queries.py`, `notebooks/02_product.ipynb`

**Interfaces:**
- Consumes: витрины Task 4.
- Produces: `src/queries.py`: `named_query(client, path: Path, name: str, raw="raw", mart="mart", **params) -> pandas.DataFrame`. Достаёт из файла запрос `-- name: <name>` и возвращает результат `client.query_df`.
- Запросы в `30_product.sql`:
  - `dau`, `wau_mau`, `session_stats`;
  - `funnel_total`, `funnel_by_category`, `funnel_by_price_band` (квинтили цены внутри категории);
  - `time_to_purchase` (медиана и p90 в минутах);
  - `cohort_retention` (доля когорты с покупкой в неделю N).

- [ ] **Step 1: Падающий тест:**
  ```python
  def test_named_query_funnel_total(loaded, client):
      df = named_query(client, SQL / "30_product.sql", "funnel_total", mart="test_mart")
      assert {"view", "cart", "purchase"} <= set(df.columns) and (df["purchase"] <= df["cart"]).all()
  ```
- [ ] **Step 2:** `pytest tests/test_queries.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `named_query` и все запросы.
- [ ] **Step 4:** `pytest tests/test_queries.py -v` → PASS.
- [ ] **Step 5:** Заполнить `notebooks/02_product.ipynb`: графики по каждому запросу и в конце раздел «3 рекомендации». В каждой рекомендации есть оценка потенциала по формуле «+1 п.п. конверсии шага X × сессии × средний чек = ₸/мес». Ноутбук не больше 25 ячеек.
- [ ] **Step 6:** Commit `feat: product metrics block`.

### Task 6: Блок 2 — коммерческая аналитика

**Files:**
- Create: `sql/40_commercial.sql`, `src/elasticity.py`, `src/effects.py`, `tests/test_elasticity.py`, `tests/test_effects.py`, `notebooks/03_commercial.ipynb`

**Interfaces:**
- Consumes: `named_query`, `{mart}.product_price_daily`, `{mart}.funnel_daily`.
- Produces:
  - `src/elasticity.py`: `estimate_elasticity(df: DataFrame[product_id, date, price, qty]) -> dict(elasticity: float, se: float, n_products: int, n_obs: int)`.
    - OLS `log(qty) ~ log(price) + C(product_id) + C(dow)` (statsmodels), только строки с `qty > 0`;
    - в оценку идут только товары, у которых больше одной цены;
    - ошибки кластеризованы по `product_id`.
  - `src/effects.py`:
    - `counterfactual_uplift(daily: DataFrame[date, y], event_start: str, event_end: str, train_end: str) -> dict(actual, predicted, uplift, uplift_pct)`. На периоде до `train_end` строится OLS `y ~ trend + C(dow)`, затем прогноз на окно события.
    - `did_estimate(df: DataFrame[group, post, treated, y]) -> dict(effect, se)`. OLS `y ~ treated*post`, эффект — коэффициент при взаимодействии.
  - Запросы в `40_commercial.sql`: `gmv_daily`, `aov_daily`, `revenue_by_category`, `abc_products`, `price_panel` (вход для эластичности), `category_daily_revenue` (вход для DiD).
  - Параметры Чёрной пятницы: `event_start="2019-11-29"`, `event_end="2019-11-30"`, `train_end="2019-11-21"`. Неделя до акции (22–28.11) отдельно проверяется на провал — «перенос» покупок.

- [ ] **Step 1: Падающие тесты** (на синтетике с известным ответом):
  ```python
  def test_elasticity_recovers_known_value():
      df = synth_panel(elasticity=-1.5, n_products=50, days=30, seed=0)  # helper in test file
      assert abs(estimate_elasticity(df)["elasticity"] + 1.5) < 0.1

  def test_elasticity_ignores_zero_qty_days():
      df = synth_panel(elasticity=-1.5, n_products=50, days=30, seed=0, zero_share=0.3)
      assert np.isfinite(estimate_elasticity(df)["elasticity"])

  def test_counterfactual_uplift_detects_spike():
      daily = synth_daily(base=100, spike_dates=["2019-11-29"], spike=50)
      r = counterfactual_uplift(daily, "2019-11-29", "2019-11-29", "2019-11-21")
      assert 40 < r["uplift"] < 60

  def test_did_known_effect():
      assert abs(did_estimate(synth_did(effect=5.0, seed=1))["effect"] - 5.0) < 0.5
  ```
- [ ] **Step 2:** `pytest tests/test_elasticity.py tests/test_effects.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `estimate_elasticity`, `counterfactual_uplift`, `did_estimate` и запросы.
- [ ] **Step 4:** Тесты → PASS.
- [ ] **Step 5:** Заполнить `notebooks/03_commercial.ipynb`:
  - GMV, средний чек и ABC-анализ;
  - эластичность по топ-10 категориям: таблица с доверительными интервалами;
  - прирост от Чёрной пятницы и проверка переноса покупок;
  - DiD по категориям с глубокими и мелкими скидками.
    - «Глубина скидки» — изменение медианной цены категории в дни события против 15–21.11.
    - Деление на группы по медиане этой глубины.
  - Каждый причинный вывод заканчивается оговоркой «квазиэксперимент, не A/B».
  - Итог: «продвигать скидками / не продвигать» по категориям.
- [ ] **Step 6:** Commit `feat: commercial block — elasticity, black friday`.

### Task 7: Признаки модели на дату среза

**Files:**
- Create: `sql/50_features.sql`, `src/features.py`, `tests/test_features.py`

**Interfaces:**
- Consumes: `{mart}.events_clean`, `run_sql_file`-style подстановка.
- Produces: `src/features.py`: `build_dataset(client, cutoff: str, horizon_days: int = 7, mart="mart") -> pandas.DataFrame`.
  - Одна строка на `user_id`, у которого есть хотя бы одно событие до `cutoff`.
  - Признаки только по событиям с `event_time < cutoff`:
    - `recency_days`, `frequency_purchases`, `monetary`;
    - `views_1d`, `views_3d`, `views_7d`, `views_14d`;
    - `carts_1d`, `carts_3d`, `carts_7d`, `carts_14d`;
    - `abandoned_carts_7d`, `n_categories_14d`, `avg_viewed_price_14d`, `sessions_7d`.
  - Таргет `target`: 1, если в окне `[cutoff, cutoff + horizon_days)` есть покупка.
  - Колонка `cutoff`.

- [ ] **Step 1: Падающие тесты:**
  ```python
  def test_no_leakage_after_cutoff(loaded, client):
      before = build_dataset(client, "2019-11-22", mart="test_mart").drop(columns="target")
      client.command("INSERT INTO test_raw.events VALUES ('2019-11-23 10:00:00', 'view', 100, 1, '', '', 5.0, 1, 'sX')")
      after = build_dataset(client, "2019-11-22", mart="test_mart").drop(columns="target")
      pd.testing.assert_frame_equal(before.sort_values("user_id").reset_index(drop=True),
                                    after.sort_values("user_id").reset_index(drop=True))

  def test_new_users_after_cutoff_excluded(loaded, client):
      df = build_dataset(client, "2019-11-22", mart="test_mart")
      assert 7 not in set(df["user_id"])

  def test_target_window(loaded, client):
      df = build_dataset(client, "2019-11-22", mart="test_mart").set_index("user_id")
      assert df.loc[1, "target"] == FIXTURE_U1_BUYS_IN_WINDOW   # constant defined next to fixture
  ```
  Вставка в leakage-тесте делается в отдельной копии таблицы (фикстура `fresh_db`), чтобы не ломать другие тесты.
- [ ] **Step 2:** `pytest tests/test_features.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `sql/50_features.sql` (параметры `{cutoff}`, `{horizon_days}`) и `build_dataset`.
- [ ] **Step 4:** Тесты → PASS.
- [ ] **Step 5:** Commit `feat: leak-free feature builder`.

### Task 8: Блок 3 — модель склонности к покупке

**Files:**
- Create: `src/metrics.py`, `src/train.py`, `tests/test_metrics.py`, `notebooks/04_model.ipynb`, `models/` (в `.gitignore`)

**Interfaces:**
- Consumes: `build_dataset`.
- Produces:
  - `src/metrics.py`:
    - `capture_at_k(y_true, scores, k: float) -> float` — доля всех положительных, попавших в топ-k долю по скору;
    - `lift_at_k(y_true, scores, k) -> float` = `capture_at_k / k`.
  - `src/train.py`: `run(train_cutoffs: list[str], valid_cutoff: str, test_cutoff: str) -> dict`. Обучает две модели:
    - `logreg` на `recency_days`, `frequency_purchases`, `monetary` (со StandardScaler);
    - `lgbm` на всех признаках с early stopping по valid.
    Возвращает метрики `pr_auc`, `roc_auc`, `capture_at_10`, `capture_at_20`, `lift_at_10` по test для каждой модели и сохраняет модель и SHAP-значения в `models/`.
  - Срезы: train `["2019-10-15","2019-10-22","2019-10-29","2019-11-05"]`, valid `"2019-11-12"`, test `"2019-11-22"` (окно до 29.11 не включает саму Чёрную пятницу). Дополнительно метрики считаются на срезе `"2019-11-23"` (окно включает Чёрную пятницу) и отражаются в ноутбуке.

- [ ] **Step 1: Падающие тесты:**
  ```python
  def test_capture_perfect_ranking():
      y = np.array([1,1,0,0,0,0,0,0,0,0]); s = np.arange(10)[::-1]
      assert capture_at_k(y, s, 0.2) == 1.0 and lift_at_k(y, s, 0.2) == 5.0

  def test_capture_random_is_k():
      rng = np.random.default_rng(0); y = rng.integers(0, 2, 100_000); s = rng.random(100_000)
      assert abs(capture_at_k(y, s, 0.1) - 0.1) < 0.01
  ```
- [ ] **Step 2:** `pytest tests/test_metrics.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `metrics.py` и `train.py`.
- [ ] **Step 4:** Тесты → PASS. Затем `python -m src.train`. Ожидается: таблица метрик, у `lgbm` PR-AUC выше, чем у `logreg`. Если нет, это записывается в README как честный результат, а не подгоняется.
- [ ] **Step 5:** Заполнить `notebooks/04_model.ipynb`:
  - постановка задачи, схема срезов, таблица метрик;
  - кривая доли покупателей, пойманных моделью, в зависимости от доли охвата;
  - SHAP top-10 человеческим языком;
  - бизнес-перевод: «топ-10% по модели содержат X% покупателей недели против 10% у случайной выборки»;
  - оговорка: модель показывает склонность к покупке, но не говорит, на кого подействует промо (для этого нужен uplift).
- [ ] **Step 6:** Commit `feat: purchase propensity model`.

### Task 9: Дашборд Power BI

**Files:**
- Create: `src/export.py`, `dashboard/rees46.pbix`, `dashboard/*.png`

**Interfaces:**
- Produces: `src/export.py`: `export_marts(client, out_dir: Path) -> list[Path]` выгружает в Parquet `funnel_daily`, `product_price_daily` (агрегат по категориям и дням), `cohorts` (агрегат) и скоринг test-среза. Это запасной путь на случай, если ODBC не заработает.

- [ ] **Step 1:** Попробовать ODBC-драйвер ClickHouse. Если не работает за 1 час, выполнить `python -m src.export D:\data\rees46\export` и подключить Power BI к Parquet.
- [ ] **Step 2:** Сделать 3 страницы:
  - «Воронка и продукт» — карточки DAU, конверсии и среднего чека; воронка по категориям; когорты;
  - «Выручка и цены» — GMV по дням с отметкой Чёрной пятницы, ABC, эластичность по категориям;
  - «Скоринг» — доля покупателей, пойманных моделью, по долям охвата; распределение скоров.
- [ ] **Step 3:** Сохранить `.pbix` и по скриншоту на каждую страницу в `dashboard/`. Проверка: `.pbix` меньше 100 МБ (иначе GitHub не примет) и не содержит сырых событий.
- [ ] **Step 4:** Commit `feat: power bi dashboard`.

### Task 10: README и публикация

**Files:**
- Create: `README.md`, `docs/decisions.md` (дополнить)

- [ ] **Step 1:** Написать README по структуре:
  1. English summary — 4 строки.
  2. Задача и данные: 110 млн событий, период.
  3. Ключевые выводы — 5–7 пунктов с цифрами в деньгах или процентах.
  4. Скриншоты дашборда.
  5. Архитектура — схема `CSV → ClickHouse raw → mart → Python/Power BI`.
  6. Методология и оговорки: квазиэксперименты, ограничение двух месяцев.
  7. Как запустить: Task 0–2 командами.
  8. Структура репозитория.
- [ ] **Step 2:** Проверка с нуля:
  - склонировать репозиторий в новую папку;
  - `docker compose up -d`, загрузка, `run_sql_file` для 00–20, `pytest`.
  - Ожидается: все тесты PASS.
- [ ] **Step 3:** Проверить, что в git нет данных и секретов: `git ls-files | findstr /i "csv parquet .env kaggle"`. Ожидается только `tests/fixtures/events_small.csv` и `.env.example`.
- [ ] **Step 4:** Создать публичный репозиторий `Runduk322/rees46-ecommerce-analytics` и выполнить push. **Только после явного «да» пользователя:** публикация — внешнее действие.
- [ ] **Step 5:** Подготовить для пользователя строку в резюме и пункт «Портфолио» для hh с реальными цифрами X и N из ноутбуков. Вставка на hh — отдельным «да».
