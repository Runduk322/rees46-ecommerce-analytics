"""Генерирует семантическую модель PBIP (TMDL) из описания ниже. Повторный запуск идемпотентен:
файлы definition/ перезаписываются целиком, lineageTag детерминированы (uuid5 от имени объекта).

Источник — Parquet из dashboard/data (python -m src.export). Папка задаётся параметром Power Query
DataFolder; по умолчанию — абсолютный путь к dashboard/data этого клона (после клонирования в другое
место: перезапустить скрипт или сменить параметр в Power BI: «Преобразование данных → Изменить параметры»).

Power BI Desktop должен быть ЗАКРЫТ.

    python dashboard/tools/build_model.py
"""
import json
import pathlib
import uuid

DASH = pathlib.Path(__file__).resolve().parent.parent
SM = DASH / "rees46.SemanticModel"
DATA = DASH / "data"
NS = uuid.UUID("6f1d8a52-7c1e-4a8e-9b0a-3b3f0b9e4600")


def tag(*parts: str) -> str:
    return str(uuid.uuid5(NS, "/".join(parts)))


# ------------------------------------------------------------------ таблицы: столбец -> (тип, формат)
# типы TMDL: int64, double, string, dateTime, boolean; M-тип выводится из него
M_TYPE = {"int64": "Int64.Type", "double": "type number", "string": "type text", "dateTime": "type date",
          "boolean": "type logical"}
PCT, INT, MONEY, DATE = "0.0%", "#,0", "#,0", "dd.mm.yyyy"

TABLES = {
    "kpi_daily": {
        "date": ("dateTime", DATE), "dau": ("int64", INT), "sessions": ("int64", INT),
        "sessions_view": ("int64", INT), "sessions_cart": ("int64", INT), "sessions_purchase": ("int64", INT),
        "purchases": ("int64", INT), "gmv": ("double", MONEY), "orders": ("int64", INT),
    },
    "gmv_daily": {
        "date": ("dateTime", DATE), "gmv": ("double", MONEY), "purchases": ("int64", INT),
        "orders": ("int64", INT), "is_gap": ("boolean", None), "is_sale": ("boolean", None),
        "is_bf": ("boolean", None), "event_label": ("string", None), "gmv_event": ("double", MONEY),
    },
    "funnel_by_category": {
        "category_l1": ("string", None), "view": ("int64", INT), "cart": ("int64", INT),
        "purchase": ("int64", INT), "conv_view_cart": ("double", PCT), "conv_cart_purchase": ("double", PCT),
        "conv_view_purchase": ("double", PCT), "revenue": ("double", MONEY),
    },
    "category_revenue": {
        "category_l1": ("string", None), "revenue": ("double", MONEY), "purchases": ("int64", INT),
        "share": ("double", PCT),
    },
    "abc_summary": {
        "abc_class": ("string", None), "n_products": ("int64", INT), "revenue": ("double", MONEY),
        "revenue_share": ("double", PCT), "product_share": ("double", PCT),
    },
    "elasticity_by_category": {
        "category_l1": ("string", None), "revenue_rank": ("int64", "0"), "n_products": ("int64", INT),
        "n_obs": ("int64", INT), "estimate": ("double", "0.00"), "ci_low": ("double", "0.00"),
        "ci_high": ("double", "0.00"), "estimate_robust": ("double", "0.00"),
        "ci_low_robust": ("double", "0.00"), "ci_high_robust": ("double", "0.00"), "verdict": ("string", None),
    },
    "cohort_retention": {
        "cohort_week": ("dateTime", "dd.mm"), "week_n": ("int64", "0"), "cohort_size": ("int64", INT),
        "buyers": ("int64", INT), "retention": ("double", PCT),
    },
    "capture_curve": {
        "share_contacted": ("double", "0%"), "capture_lgbm": ("double", PCT), "capture_logreg": ("double", PCT),
        "random": ("double", PCT),
    },
    "score_hist": {
        "bin_order": ("int64", "0"), "bin_label": ("string", None), "bin_low": ("double", "0.0%"),
        "bin_high": ("double", "0.0%"), "n_buyers": ("int64", INT), "n_non_buyers": ("int64", INT),
        "n_users": ("int64", INT), "buyer_rate": ("double", PCT), "share_buyers": ("double", PCT),
        "share_non_buyers": ("double", PCT),
    },
}
SORT_BY = {("score_hist", "bin_label"): "bin_order", ("elasticity_by_category", "category_l1"): "revenue_rank"}
# числовые столбцы, которые нельзя суммировать по умолчанию (оси, ключи)
NO_SUM = {"date", "cohort_week", "week_n", "share_contacted", "bin_order", "bin_low", "bin_high", "revenue_rank"}

DIM_DATE = {"date": ("dateTime", DATE), "day": ("int64", "0"), "month": ("string", None),
            "week_start": ("dateTime", DATE), "weekday": ("string", None), "weekday_n": ("int64", "0")}
DIM_DATE_M = """let
    Даты = List.Dates(#date(2019, 10, 1), 61, #duration(1, 0, 0, 0)),
    Таблица = Table.FromList(Даты, Splitter.SplitByNothing(), {"date"}),
    Тип = Table.TransformColumnTypes(Таблица, {{"date", type date}}),
    День = Table.AddColumn(Тип, "day", each Date.Day([date]), Int64.Type),
    Месяц = Table.AddColumn(День, "month", each if Date.Month([date]) = 10 then "Октябрь 2019" else "Ноябрь 2019", type text),
    Неделя = Table.AddColumn(Месяц, "week_start", each Date.StartOfWeek([date], Day.Monday), type date),
    НомерДня = Table.AddColumn(Неделя, "weekday_n", each Date.DayOfWeek([date], Day.Monday) + 1, Int64.Type),
    ДеньНедели = Table.AddColumn(НомерДня, "weekday", each {"пн", "вт", "ср", "чт", "пт", "сб", "вс"}{[weekday_n] - 1}, type text)
in
    ДеньНедели"""

# ------------------------------------------------------------------ меры: (имя, папка, формат, DAX)
F_FUNNEL, F_MONEY, F_COH = "Воронка и продукт", "Выручка", "Когорты"
F_PRICE, F_SCORE = "Цены и ассортимент", "Скоринг"
BAND = ("VAR _peak = MAXX ( ALL ( gmv_daily ), gmv_daily[gmv] ) "
        "RETURN IF ( CALCULATE ( COUNTROWS ( gmv_daily ), gmv_daily[{flag}] = TRUE () ) > 0, _peak )")
AT = "CALCULATE ( SUM ( capture_curve[{col}] ), FILTER ( ALL ( capture_curve ), ABS ( capture_curve[share_contacted] - {k} ) < 0.000001 ) )"

MEASURES = {
    "kpi_daily": [
        ("DAU (среднее)", F_FUNNEL, INT, "AVERAGE ( kpi_daily[dau] )"),
        ("Сессии", F_FUNNEL, INT, "SUM ( kpi_daily[sessions] )"),
        ("Сессии с просмотром", F_FUNNEL, INT, "SUM ( kpi_daily[sessions_view] )"),
        ("Сессии с корзиной", F_FUNNEL, INT, "SUM ( kpi_daily[sessions_cart] )"),
        ("Сессии с покупкой", F_FUNNEL, INT, "SUM ( kpi_daily[sessions_purchase] )"),
        ("Конверсия просмотр → корзина", F_FUNNEL, PCT, "DIVIDE ( [Сессии с корзиной], [Сессии с просмотром] )"),
        ("Конверсия корзина → покупка", F_FUNNEL, PCT, "DIVIDE ( [Сессии с покупкой], [Сессии с корзиной] )"),
        ("Конверсия просмотр → покупка", F_FUNNEL, PCT, "DIVIDE ( [Сессии с покупкой], [Сессии с просмотром] )"),
        ("GMV (у.е.)", F_MONEY, MONEY, "SUM ( kpi_daily[gmv] )"),
        ("GMV (млн у.е.)", F_MONEY, "#,0.0", "DIVIDE ( SUM ( kpi_daily[gmv] ), 1000000 )"),
        ("Заказы", F_MONEY, INT, "SUM ( kpi_daily[orders] )"),
        ("Покупки", F_MONEY, INT, "SUM ( kpi_daily[purchases] )"),
        ("Средний чек (у.е.)", F_MONEY, MONEY, "DIVIDE ( [GMV (у.е.)], [Заказы] )"),
    ],
    "gmv_daily": [
        ("GMV за день (у.е.)", F_MONEY, MONEY, "SUM ( gmv_daily[gmv] )"),
        ("15.11: нет покупок в данных", F_MONEY, MONEY, BAND.format(flag="is_gap")),
        ("16–17.11: всплеск распродажи", F_MONEY, MONEY, BAND.format(flag="is_sale")),
        ("29.11: Чёрная пятница", F_MONEY, MONEY, BAND.format(flag="is_bf")),
        ("Событие дня", F_MONEY, None,
         'CONCATENATEX ( FILTER ( VALUES ( gmv_daily[event_label] ), gmv_daily[event_label] <> "" ), gmv_daily[event_label], ", " )'),
    ],
    "funnel_by_category": [
        ("Сессии с просмотром в категории", F_FUNNEL, INT, "SUM ( funnel_by_category[view] )"),
        ("Сессии с корзиной в категории", F_FUNNEL, INT, "SUM ( funnel_by_category[cart] )"),
        ("Сессии с покупкой в категории", F_FUNNEL, INT, "SUM ( funnel_by_category[purchase] )"),
        ("Просмотр → корзина в категории", F_FUNNEL, PCT,
         "DIVIDE ( [Сессии с корзиной в категории], [Сессии с просмотром в категории] )"),
        ("Корзина → покупка в категории", F_FUNNEL, PCT,
         "DIVIDE ( [Сессии с покупкой в категории], [Сессии с корзиной в категории] )"),
        ("Просмотр → покупка в категории", F_FUNNEL, PCT,
         "DIVIDE ( [Сессии с покупкой в категории], [Сессии с просмотром в категории] )"),
    ],
    "category_revenue": [
        ("Выручка категории (млн у.е.)", F_PRICE, "#,0.0", "DIVIDE ( SUM ( category_revenue[revenue] ), 1000000 )"),
        ("Доля выручки категории", F_PRICE, PCT, "SUM ( category_revenue[share] )"),
    ],
    "abc_summary": [
        ("Товаров в классе", F_PRICE, INT, "SUM ( abc_summary[n_products] )"),
        ("Доля товаров", F_PRICE, PCT, "SUM ( abc_summary[product_share] )"),
        ("Доля выручки", F_PRICE, PCT, "SUM ( abc_summary[revenue_share] )"),
    ],
    "elasticity_by_category": [
        ("Эластичность (как в плане)", F_PRICE, "0.00", "AVERAGE ( elasticity_by_category[estimate] )"),
        ("Эластичность (без 15–18.11, эффект даты)", F_PRICE, "0.00",
         "AVERAGE ( elasticity_by_category[estimate_robust] )"),
        ("95% ДИ (как в плане)", F_PRICE, None,
         'FORMAT ( MIN ( elasticity_by_category[ci_low] ), "0.00" ) & " … " & FORMAT ( MAX ( elasticity_by_category[ci_high] ), "0.00" )'),
        ("95% ДИ (без 15–18.11)", F_PRICE, None,
         'FORMAT ( MIN ( elasticity_by_category[ci_low_robust] ), "0.00" ) & " … " & FORMAT ( MAX ( elasticity_by_category[ci_high_robust] ), "0.00" )'),
        # компактная форма «оценка [95% ДИ]» для таблицы на странице «Выручка и цены»
        ("Оценка и ДИ (как в плане)", F_PRICE, None,
         'FORMAT ( AVERAGE ( elasticity_by_category[estimate] ), "0.00" ) & "  [" & FORMAT ( MIN ( elasticity_by_category[ci_low] ), "0.00" ) '
         '& "; " & FORMAT ( MAX ( elasticity_by_category[ci_high] ), "0.00" ) & "]"'),
        ("Оценка и ДИ (без 15–18.11)", F_PRICE, None,
         'FORMAT ( AVERAGE ( elasticity_by_category[estimate_robust] ), "0.00" ) & "  [" & FORMAT ( MIN ( elasticity_by_category[ci_low_robust] ), "0.00" ) '
         '& "; " & FORMAT ( MAX ( elasticity_by_category[ci_high_robust] ), "0.00" ) & "]"'),
        ("Товаров в оценке", F_PRICE, INT, "SUM ( elasticity_by_category[n_products] )"),
        ("Решение по промо", F_PRICE, None,
         'CONCATENATEX ( VALUES ( elasticity_by_category[verdict] ), elasticity_by_category[verdict], ", " )'),
    ],
    "cohort_retention": [
        ("Удержание (неделя N ≥ 1)", F_COH, PCT,
         "IF ( SELECTEDVALUE ( cohort_retention[week_n] ) = 0, BLANK (), "
         "DIVIDE ( SUM ( cohort_retention[buyers] ), SUM ( cohort_retention[cohort_size] ) ) )"),
        ("Возврат в неделю 1", F_COH, PCT,
         "CALCULATE ( DIVIDE ( SUM ( cohort_retention[buyers] ), SUM ( cohort_retention[cohort_size] ) ), "
         "cohort_retention[week_n] = 1 )"),
    ],
    "capture_curve": [
        ("Захват: LightGBM", F_SCORE, PCT, "SUM ( capture_curve[capture_lgbm] )"),
        ("Захват: логрегрессия RFM", F_SCORE, PCT, "SUM ( capture_curve[capture_logreg] )"),
        ("Захват: случайный обзвон", F_SCORE, PCT, "SUM ( capture_curve[random] )"),
        ("Захват топ-10%: LightGBM", F_SCORE, PCT, AT.format(col="capture_lgbm", k="0.1")),
        ("Захват топ-10%: логрегрессия", F_SCORE, PCT, AT.format(col="capture_logreg", k="0.1")),
        ("Захват топ-20%: LightGBM", F_SCORE, PCT, AT.format(col="capture_lgbm", k="0.2")),
        ("Lift топ-10%", F_SCORE, '0.0"×"', "DIVIDE ( [Захват топ-10%: LightGBM], 0.1 )"),
        ("Итог скоринга", F_SCORE, None,
         '"Топ-10% по скору = " & FORMAT ( [Захват топ-10%: LightGBM], "0.0%" ) & " покупателей, lift " '
         '& FORMAT ( [Lift топ-10%], "0.0" ) & "×"'),
    ],
    "score_hist": [
        ("Доля покупателей", F_SCORE, PCT, "SUM ( score_hist[share_buyers] )"),
        ("Доля непокупателей", F_SCORE, PCT, "SUM ( score_hist[share_non_buyers] )"),
        ("Покупателей в корзине скора", F_SCORE, PCT,
         "DIVIDE ( SUM ( score_hist[n_buyers] ), SUM ( score_hist[n_users] ) )"),
    ],
}
RELATIONSHIPS = [("kpi_daily", "date", "dim_date", "date"), ("gmv_daily", "date", "dim_date", "date")]


# ------------------------------------------------------------------ генерация
def column_block(table, name, dtype, fmt, key=False):
    lines = [f"\tcolumn {name}", f"\t\tdataType: {dtype}"]
    if key:
        lines.append("\t\tisKey")
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    lines.append(f"\t\tlineageTag: {tag(table, 'column', name)}")
    numeric = dtype in ("int64", "double")
    lines.append(f"\t\tsummarizeBy: {'sum' if numeric and name not in NO_SUM else 'none'}")
    lines.append(f"\t\tsourceColumn: {name}")
    if (table, name) in SORT_BY:
        lines.append(f"\t\tsortByColumn: {SORT_BY[(table, name)]}")
    lines += ["", "\t\tannotation SummarizationSetBy = Automatic"]
    if dtype == "dateTime":
        lines += ["", "\t\tannotation UnderlyingDateTimeDataType = Date"]
    return "\n".join(lines) + "\n\n"


def measure_block(table, name, folder, fmt, dax):
    assert "'" not in name, name
    lines = [f"\tmeasure '{name}' = {dax}"]
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    lines += [f"\t\tdisplayFolder: {folder}", f"\t\tlineageTag: {tag(table, 'measure', name)}"]
    return "\n".join(lines) + "\n\n"


def partition_block(table, m_code):
    body = "\n".join("\t\t\t\t" + ln for ln in m_code.split("\n"))
    return f"\tpartition {table} = m\n\t\tmode: import\n\t\tsource =\n{body}\n\n\tannotation PBI_ResultType = Table\n"


def parquet_m(table, cols):
    types = ", ".join(f'{{"{c}", {M_TYPE[t]}}}' for c, (t, _) in cols.items())
    return (f'let\n    Источник = Parquet.Document(File.Contents(DataFolder & "\\{table}.parquet")),\n'
            f"    Типы = Table.TransformColumnTypes(Источник, {{{types}}})\nin\n    Типы")


def table_file(table, cols, m_code, measures=(), date_table=False):
    out = [f"table {table}", f"\tlineageTag: {tag(table)}"]
    if date_table:
        out.append("\tdataCategory: Time")
    text = "\n".join(out) + "\n\n"
    text += "".join(measure_block(table, *m) for m in measures)
    text += "".join(column_block(table, c, t, f, key=date_table and c == "date") for c, (t, f) in cols.items())
    return text + partition_block(table, m_code)


def write(path: pathlib.Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main():
    d = SM / "definition"
    for old in (d / "tables").glob("*.tmdl"):
        old.unlink()
    names = ["dim_date", *TABLES]
    write(SM / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": "rees46"},
        "config": {"version": "2.0", "logicalId": tag("semantic-model")}}, indent=2) + "\n")
    write(SM / "definition.pbism", json.dumps({"version": "4.2", "settings": {}}, indent=2) + "\n")
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1606\n\n")
    write(d / "model.tmdl", "\n".join([
        "model Model", "\tculture: ru-RU", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: ru-RU", "\tdataAccessOptions", "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull",
        "", "annotation __PBI_TimeIntelligenceEnabled = 0", "",
        f"annotation PBI_QueryOrder = {json.dumps(['DataFolder', *names], ensure_ascii=False)}", "",
        *[f"ref table {n}" for n in names], ""]) + "\n")
    folder = str(DATA).replace('"', '""')
    write(d / "expressions.tmdl",
          f'expression DataFolder = "{folder}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
          f"\tlineageTag: {tag('expression', 'DataFolder')}\n\n\tannotation PBI_ResultType = Text\n")
    write(d / "relationships.tmdl", "".join(
        f"relationship {tag('rel', ft, fc, tt, tc)}\n\tfromColumn: {ft}.{fc}\n\ttoColumn: {tt}.{tc}\n\n"
        for ft, fc, tt, tc in RELATIONSHIPS))
    write(d / "tables" / "dim_date.tmdl", table_file("dim_date", DIM_DATE, DIM_DATE_M, date_table=True))
    n_measures = 0
    for t, cols in TABLES.items():
        ms = MEASURES.get(t, [])
        n_measures += len(ms)
        write(d / "tables" / f"{t}.tmdl", table_file(t, cols, parquet_m(t, cols), ms))
    print(f"{SM.name}: {len(names)} таблиц, {n_measures} мер, DataFolder = {DATA}")


if __name__ == "__main__":
    main()
