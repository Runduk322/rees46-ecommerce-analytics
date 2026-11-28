# Аналитика онлайн-магазина на 110 млн событий (REES46, ClickHouse)

> **English summary.** End-to-end analysis of 110M e-commerce events (REES46, Oct–Nov 2019) in ClickHouse running in Docker.
> Funnel, cohorts, price elasticity and a quasi-experimental Black Friday estimate, each turned into a business recommendation.
> A LightGBM purchase-propensity model with a time-based split puts 56.8% of next-week buyers into the top 10% of users (lift 5.7x).
> Power BI dashboard (PBIP) on aggregated Parquet exports; everything is reproducible from `docker compose up` and a few Python commands.

## Задача и данные

Открытый датасет Kaggle [eCommerce behavior data from multi category store](https://www.kaggle.com/datasets/mkechinov/ecommerce-behavior-data-from-multi-category-store)
(REES46): поведение пользователей крупного онлайн-магазина электроники и бытовой техники.

- **109 950 743 события** (`view` / `cart` / `purchase`) за **1 октября — 30 ноября 2019** (UTC): октябрь 42,4 млн, ноябрь 67,5 млн строк, число строк сверено с CSV.
- Колонки: время, тип события, товар, категория, бренд, цена, пользователь, сессия. Номера заказа, маржи и данных об акциях нет.
- **Деньги** — в у.е. (валюта датасета, предположительно USD), в тенге не пересчитываются.

Вопросы: где магазин теряет покупателей и сколько это в деньгах; окупаются ли скидки и что дала Чёрная пятница;
можно ли заранее найти тех, кто купит на следующей неделе.

## Ключевые выводы

1. **Главная потеря — шаг «просмотр → корзина».** Из 22,9 млн сессий с просмотром до корзины доходит 12,1%, из корзины до покупки — 50,5% (6,1% от просмотров). Средний чек сессии с покупкой — 360 у.е.
2. **Потенциал трёх рекомендаций** (сценарий «+1 п.п. конверсии шага», не прогноз эффекта): завершение корзины ≈ 5,0 млн у.е./мес; конверсия «просмотр → корзина» в товарах без категории (`unknown`: 8,8% против 14,5% в electronics) ≈ 3,0 млн у.е./мес; возврат покупателей в первую неделю после покупки (сейчас 12,8%) ≈ 2,4 млн у.е./мес. Каждую гипотезу нужно проверять A/B-тестом.
3. **Ценовая эластичность спроса −0,70** (95% ДИ −0,76…−0,64; 12 454 товара, панель с эффектами товара). По категориям скидки поднимают выручку только в `electronics` (e ≈ −1,50, ДИ −1,71…−1,30, левее −1); в `appliances`, `computers`, `apparel`, `kids`, `accessories`, `furniture` спрос неэластичен, и скидка отдаёт выручку. Это ассоциация с контролями: цена не рандомизирована, маржи в данных нет.
4. **Находка о данных: 15.11 нет ни одной покупки** при 6,2 млн событий, а 16–17.11 — всплеск покупок (17.11 = 8,3 медианы дня 1–14.11). Главный ноябрьский скачок — 16–17.11, а не Чёрная пятница. Наивный прогноз, обученный на этих днях, даёт для Чёрной пятницы −23%, поэтому аномалия исключена из обучения.
5. **Чёрная пятница 29–30.11: GMV +25,6% (+3,6 млн у.е., SE 1,5 млн) против контрфактического прогноза**, покупки +22%. Значимого провала («переноса» покупок) в неделю до акции нет: −2,5%, интервал не исключает снижения до ~15%. Квазиэксперимент, не A/B: отклонение от экстраполяции тренда может включать и другие причины.
6. **Модель склонности к покупке:** топ-10% пользователей по скору LightGBM содержат **56,8% покупателей следующей недели** (lift 5,7× против случайной выборки), топ-20% — 72,3%. PR-AUC 0,179 против 0,157 у логистической регрессии на RFM и 0,015 у случайной модели. Тест — срез 22.11, позже всех обучающих и валидационного.
7. **Что это значит для рассылки:** отправлять пуш или промокод топ-10% по модели вместо случайных 10% — в 5,7 раза больше будущих покупателей в охвате. Но модель находит склонных купить, а не тех, на кого подействует промо (это задача uplift и A/B-теста).

## Дашборд (Power BI)

Три страницы: воронка и продукт, выручка и цены, скоринг. Файл `dashboard/rees46.pbip` (формат PBIP: модель TMDL + отчёт PBIR, читается в `git diff`).

![Воронка и продукт](dashboard/01_funnel.png)

![Выручка и цены](dashboard/02_revenue.png)

![Скоринг](dashboard/03_scoring.png)

## Архитектура

```mermaid
flowchart LR
    CSV["Kaggle CSV<br/>2019-Oct, 2019-Nov<br/>14,7 ГБ"] -->|"python -m src.load<br/>сверка числа строк"| RAW["ClickHouse (Docker)<br/>raw.events<br/>MergeTree, 2,2 ГиБ"]
    RAW -->|"sql/10_quality.sql<br/>цена > 0, без дублей и ботов"| VIEW["mart.events_clean<br/>VIEW"]
    VIEW -->|"sql/20_marts.sql<br/>материализация"| CLEAN["mart.events_clean_t"]
    CLEAN --> MARTS["витрины mart.*<br/>sessions, funnel_daily,<br/>product_price_daily,<br/>user_daily, cohorts"]
    MARTS --> NB["Python: ноутбуки 01–04<br/>sql/30, 40, 50"]
    CLEAN --> MODEL["src/features.py → src/train.py<br/>logreg + LightGBM"]
    MARTS -->|"python -m src.export"| PQ["dashboard/data/*.parquet<br/>только агрегаты, 72 КБ"]
    MODEL --> PQ
    PQ --> PBI["Power BI<br/>dashboard/rees46.pbip"]
```

- `raw.events` — `MergeTree`, `PARTITION BY toYYYYMM(event_time)`, `ORDER BY (user_id, event_time)`; данные в именованном томе Docker.
- Чистый слой `mart.events_clean` — представление; витрины строятся из его материализованной копии `events_clean_t` (DISTINCT по 110 млн строк считается около 3 минут, поэтому один раз). Каждая витрина собирается быстрее 5 минут при лимите контейнера 10 ГБ.
- Power BI подключается не к ClickHouse, а к Parquet-выгрузке: в репозитории только агрегаты по дню, категории, когорте и корзине скора, без `user_id` и `user_session`.

## Методология и оговорки

- **Качество данных** (ноутбук 01): пустой бренд у 13,9% событий, пустая категория у 32,2% (заменяются на `unknown`); 0,23% событий с ценой ≤ 0 и 0,12% полных дублей исключены; боты — более 1000 просмотров в день (15 пользователей, 0,07% событий; порог выбран по распределению, явного разрыва нет).
- **Квазиэксперименты, не A/B.** Рандомизации в данных нет. Эффект Чёрной пятницы — отклонение от линейного тренда с днём недели, SE оптимистичны (остатки считаются независимыми). DiD «глубокие против мелких скидок» эффекта не нашёл (+0,02…+0,10 log-пункта, SE ≈ 0,10), предсобытийные тренды групп расходятся, поэтому DiD слабо идентифицирован и вывода из него не делается.
- **Цена не рандомизирована.** Эластичность — ассоциация с эффектами товара и дня недели; без дней 15–18.11 или с эффектом каждой даты оценка −0,80…−0,84. Срез по дням с продажами и шум цены тянут оценку к нулю, эндогенность цены — в обратную сторону.
- **Окно два месяца.** «Первая покупка» в когортах — первая в окне наблюдения, кривые удержания обрываются на 5–8 неделях; о долгосрочном удержании и сезонности выводов нет.
- **Валидация модели по времени.** Признаки считаются строго по событиям до даты среза, таргет — покупка в следующие 7 суток. Обучение на срезах 15.10, 22.10, 29.10, валидация (early stopping по PR-AUC) — 05.11, тест — 22.11; окно 12–22.11 с аномалией в обучение не попадает. Дополнительно срез 23.11 (окно включает Чёрную пятницу): lift@10 5,65, выводы не меняются.
- **Проверки на утечку.** Тест вставляет события после среза и проверяет, что признаки не изменились, а таргет изменился (и наоборот для событий до среза). Бот-фильтр чистого слоя использует поведение за весь период — это 15 пользователей, влияние на отбор пренебрежимо.
- **Перемешанные метки.** Модель, обученная на перемешанном таргете, на реальном тесте даёт lift@10 ≈ 2,5, а не 1, но ROC-AUC 0,41–0,45 (не выше случайного), и lift нижних 10% тоже около 3,3. Шумовая модель сильнее разбрасывает скоры у активных пользователей, поэтому оба конца рейтинга заполнены активными, а они покупают чаще. Направленного сигнала нет, утечка не обнаружена; на синтетических данных без такой структуры lift перемешанной модели около 1.
- **Выигрыш LightGBM над RFM умеренный:** PR-AUC в 1,14 раза выше, capture@10 56,8% против 54,6%. Основную силу дают число покупок, давность и просмотры за 14 дней (SHAP).
- **Склонность ≠ эффект промо.** Скидка тому, кто купил бы и так, — потерянная маржа. Чтобы выбрать, кому давать промо, нужен A/B-тест и uplift-модель.

Подробности, определения и все промежуточные числа — в [docs/decisions.md](docs/decisions.md).

## Как запустить

**Что нужно:** Windows 10/11 с WSL2 и Docker Desktop (или Linux с Docker), Python 3.12, на диске около 15 ГБ под CSV и несколько ГБ под ClickHouse.
Аккаунт Kaggle и API-токен (`kaggle.json` в `%USERPROFILE%\.kaggle\`) создаёт сам пользователь.

```powershell
# 1. Окружение
git clone https://github.com/Runduk322/rees46-ecommerce-analytics.git
cd rees46-ecommerce-analytics
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # задать пользователя и пароль ClickHouse (CLICKHOUSE_* и CH_* одинаковые)

# 2. ClickHouse 26.3 в Docker (порты 8123/9000, лимит 10 ГБ ОЗУ)
#    docker-compose.yml монтирует D:/data/rees46/raw; при другой папке поправьте путь
docker compose up -d

# 3. Данные (~15 ГБ CSV, вне репозитория)
pip install kaggle
kaggle datasets download mkechinov/ecommerce-behavior-data-from-multi-category-store -p D:\data\rees46\raw --unzip

# 4. Загрузка в raw.events (создаёт базу и таблицу, сверяет число строк)
python -m src.load D:\data\rees46\raw\2019-Oct.csv
python -m src.load D:\data\rees46\raw\2019-Nov.csv
```

**Чистый слой и витрины** (отдельной CLI нет, `sql/10_quality.sql` и `sql/20_marts.sql` выполняются через `run_sql_file`; на полных данных около 5 минут):

```powershell
python -c "from pathlib import Path; from src.db import get_client; from src.sqlrun import run_sql_file; c = get_client(send_receive_timeout=1800); run_sql_file(c, Path('sql/10_quality.sql'), bot_daily_views=1000); run_sql_file(c, Path('sql/20_marts.sql'))"
```

**Тесты, анализ, модель, дашборд:**

```powershell
pytest                          # тесты на маленькой фикстуре в отдельных базах test_*
jupyter lab notebooks/          # 01_quality → 02_product → 03_commercial → 04_model
python -m src.train             # модели, прогнозы и metrics.json в models/ (нужны для 04 и экспорта)
python -m src.export            # агрегаты в dashboard/data/*.parquet
```

Ноутбук `04_model` читает результаты `src.train`, поэтому обучение запускается до него.
Дашборд: открыть `dashboard/rees46.pbip` в Power BI Desktop → «Преобразовать данные» → «Изменить параметры» → параметр `DataFolder` = абсолютный путь к папке `dashboard\data` вашего клона → «Обновить».

## Структура репозитория

```
rees46-ecommerce-analytics/
  README.md
  docker-compose.yml           # ClickHouse 26.3, именованный том, лимит 10 ГБ
  .env.example                 # шаблон учётных данных (.env не коммитится)
  requirements.txt
  sql/
    00_raw.sql                 # raw.events
    10_quality.sql             # чистый слой mart.events_clean (VIEW)
    20_marts.sql               # events_clean_t и витрины mart.*
    30_product.sql             # запросы блока 1 (продукт)
    40_commercial.sql          # запросы блока 2 (коммерция)
    50_features.sql            # признаки модели на дату среза
  src/
    db.py                      # клиент ClickHouse из .env
    load.py                    # CSV → raw.events со сверкой строк
    sqlrun.py                  # выполнение SQL-файлов с подстановкой баз
    quality.py, queries.py     # отчёт качества, именованные запросы
    elasticity.py, effects.py  # эластичность, контрфакт, DiD
    features.py, train.py, metrics.py  # модель склонности к покупке
    export.py                  # агрегаты в Parquet для Power BI
  notebooks/
    01_quality.ipynb  02_product.ipynb  03_commercial.ipynb  04_model.ipynb
  tests/                       # pytest, фикстура tests/fixtures/events_small.csv
  dashboard/
    rees46.pbip                # проект Power BI
    rees46.SemanticModel/      # модель (TMDL)
    rees46.Report/             # отчёт (PBIR)
    data/*.parquet             # агрегаты для дашборда
    tools/                     # build_model.py, build_report.py: генерация модели и отчёта
    01_funnel.png  02_revenue.png  03_scoring.png
  docs/
    design.md                  # дизайн проекта
    plan.md                    # план работ
    decisions.md               # решения, определения, все числа
```
