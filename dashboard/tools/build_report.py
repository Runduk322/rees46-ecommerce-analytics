"""Генерирует отчёт PBIR (rees46.Report) — 3 страницы по плану Task 9. Повторный запуск идемпотентен:
definition/ и тема перезаписываются целиком, имена страниц и визуалов детерминированы.

Светлая тема, один цвет на показатель на всех страницах. Деньги — в у.е. (без знака валюты).
Поля ссылаются на таблицы и меры из build_model.py — сначала запускать его.

Power BI Desktop должен быть ЗАКРЫТ.

    python dashboard/tools/build_report.py
"""
import hashlib
import json
import pathlib
import shutil
import uuid

DASH = pathlib.Path(__file__).resolve().parent.parent
REP = DASH / "rees46.Report"
DEF = REP / "definition"
THEME_NAME = "rees46_theme.json"
BASE_THEME = "Fluent2-CY26SU08"
VC_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.7.0/schema.json"
FONT = "'Segoe UI', wf_segoe-ui_normal, helvetica, arial, sans-serif"

BLUE, ORANGE, GREY, RED, GREEN = "#1F5FA8", "#D9822B", "#9AA5B1", "#B23A48", "#2E8B57"
INK, MUTED, LINE, PAGE_BG, CARD_BG = "#1F2933", "#52606D", "#E1E5EA", "#F4F6F8", "#FFFFFF"
W, H, M, GAP = 1280, 720, 16, 12


def uid(*parts) -> str:
    return hashlib.sha1("/".join(parts).encode("utf-8")).hexdigest()[:20]


# ------------------------------------------------------------------ PBIR-литералы
def lit(v):
    if isinstance(v, bool):
        val = "true" if v else "false"
    elif isinstance(v, (int, float)):
        val = f"{v}D"
    else:
        val = f"'{v}'"
    return {"expr": {"Literal": {"Value": val}}}


def color(hex_):
    return {"solid": {"color": lit(hex_)}}


def props(**kw):
    return {k: (color(v) if isinstance(v, str) and v.startswith("#") else lit(v)) for k, v in kw.items()}


def measure(entity, name):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def column(entity, name):
    return {"Column": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": name}}


def proj(field, display=None, active=False):
    kind = "Measure" if "Measure" in field else "Column"
    ent = field[kind]["Expression"]["SourceRef"]["Entity"]
    prop = field[kind]["Property"]
    p = {"field": field, "queryRef": f"{ent}.{prop}", "nativeQueryRef": prop}
    if display:
        p["displayName"] = display
    if active:
        p["active"] = True
    return p


def qref(field):
    kind = "Measure" if "Measure" in field else "Column"
    return f"{field[kind]['Expression']['SourceRef']['Entity']}.{field[kind]['Property']}"


# ------------------------------------------------------------------ визуалы
class Page:
    def __init__(self, key, title, subtitle):
        self.name = uid("page", key)
        self.title = title
        self.visuals = []
        self.textbox("header", M, 8, W - 2 * M, 52, [(title, 18, True, INK), (subtitle, 10, False, MUTED)])

    def add(self, key, x, y, w, h, visual, filters=None):
        z = (len(self.visuals) + 1) * 1000
        v = {"$schema": VC_SCHEMA, "name": uid(self.name, key),
             "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z}, "visual": visual}
        self.visuals.append(v)
        return v

    def textbox(self, key, x, y, w, h, lines):
        paragraphs = [{"textRuns": [{"value": text, "textStyle": {
            "fontWeight": "bold" if bold else "normal", "fontSize": f"{size}pt", "color": col,
            "fontFamily": "Segoe UI Semibold" if bold else "Segoe UI"}}]} for text, size, bold, col in lines]
        vis = {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
               "visualContainerObjects": {"background": [{"properties": props(show=False)}],
                                          "border": [{"properties": props(show=False)}]},
               "drillFilterOtherVisuals": True}
        return self.add(key, x, y, w, h, vis)

    def card(self, key, x, y, w, h, field, label=None, size=22, wrap=False, units=None):
        """units: единицы отображения (1 = без сокращений «млн»; None = авто, как задано в Power BI)."""
        lab = props(fontSize=size, wordWrap=wrap) if wrap else props(fontSize=size)
        if units is not None:
            lab["labelDisplayUnits"] = lit(units)
        objects = {"labels": [{"properties": lab}],
                   "categoryLabels": [{"properties": props(show=label is None, fontSize=10)}]}
        vco = {"title": [{"properties": props(show=label is not None, text=label or "", fontSize=10,
                                              fontColor=MUTED)}]}
        vis = {"visualType": "card", "query": {"queryState": {"Values": {"projections": [proj(field)]}}},
               "objects": objects, "visualContainerObjects": vco, "drillFilterOtherVisuals": True}
        return self.add(key, x, y, w, h, vis)

    def chart(self, key, vtype, x, y, w, h, title, roles, colors=None, sort=None, objects=None, legend=True):
        qs = {role: {"projections": [proj(f, display=d, active=(role == "Category"))
                                     for f, d in fields]} for role, fields in roles.items()}
        query = {"queryState": qs}
        if sort:
            query["sortDefinition"] = {"sort": [{"field": f, "direction": d} for f, d in sort], "isDefaultSort": True}
        obj = {"categoryAxis": [{"properties": props(fontSize=9, showAxisTitle=False)}],
               "valueAxis": [{"properties": props(fontSize=9, showAxisTitle=False)}],
               "legend": [{"properties": props(show=legend, position="Top", fontSize=9)}]}
        if colors:
            obj["dataPoint"] = [{"properties": {"fill": color(c)}, "selector": {"metadata": qref(f)}}
                                for f, c in colors]
        obj.update(objects or {})
        vco = {"title": [{"properties": props(show=True, text=title, fontSize=12)}],
               "subTitle": [{"properties": props(show=False)}]}
        vis = {"visualType": vtype, "query": query, "objects": obj, "visualContainerObjects": vco,
               "drillFilterOtherVisuals": True}
        return self.add(key, x, y, w, h, vis)

    def table(self, key, vtype, x, y, w, h, title, roles, sort=None, objects=None, font=10):
        qs = {role: {"projections": [proj(f, display=d) for f, d in fields]} for role, fields in roles.items()}
        query = {"queryState": qs}
        if sort:
            query["sortDefinition"] = {"sort": [{"field": f, "direction": d} for f, d in sort], "isDefaultSort": True}
        obj = {"values": [{"properties": props(fontSize=font)}],
               "columnHeaders": [{"properties": props(fontSize=font, wordWrap=True)}],
               "total": [{"properties": props(totals=False)}]}
        if vtype == "pivotTable":
            obj["rowHeaders"] = [{"properties": props(fontSize=font)}]
            obj["subTotals"] = [{"properties": props(rowSubtotals=False, columnSubtotals=False)}]
            obj.pop("total")
        for k, v in (objects or {}).items():
            obj.setdefault(k, []).extend(v)
        vco = {"title": [{"properties": props(show=True, text=title, fontSize=12)}],
               "subTitle": [{"properties": props(show=False)}]}
        vis = {"visualType": vtype, "query": query, "objects": obj, "visualContainerObjects": vco,
               "drillFilterOtherVisuals": True}
        return self.add(key, x, y, w, h, vis)


def gradient(field, lo="#FFFFFF", hi="#7FA7D9"):
    """Фон ячеек матрицы по значению меры (FillRule.linearGradient2)."""
    rule = {"FillRule": {"Input": field, "FillRule": {"linearGradient2": {
        "min": {"color": {"Literal": {"Value": f"'{lo}'"}}},
        "max": {"color": {"Literal": {"Value": f"'{hi}'"}}},
        "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'noColor'"}}}}}}}
    return [{"properties": {"backColor": {"solid": {"color": {"expr": rule}}}},
             "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": qref(field)}}]


K, G, FC, CR, ABC, EL = "kpi_daily", "gmv_daily", "funnel_by_category", "category_revenue", "abc_summary", "elasticity_by_category"
CO, CC, SH, D = "cohort_retention", "capture_curve", "score_hist", "dim_date"


def cards_row(page, y, h, fields, units=None):
    n = len(fields)
    w = (W - 2 * M - (n - 1) * GAP) // n
    for i, (key, f) in enumerate(fields):
        page.card(key, M + i * (w + GAP), y, w, h, f, units=units)


def page_funnel():
    p = Page("funnel", "Воронка и продукт",
             "REES46, электроника, 1.10–30.11.2019. Воронка по сессиям: просмотр → корзина (или покупка) → покупка; "
             "деньги в у.е. (валюта датасета).")
    cards_row(p, 68, 92, [("dau", measure(K, "DAU (среднее)")),
                          ("vc", measure(K, "Конверсия просмотр → корзина")),
                          ("cp", measure(K, "Конверсия корзина → покупка")),
                          ("aov", measure(K, "Средний чек (у.е.)")),
                          ("ret1", measure(CO, "Возврат в неделю 1"))])
    half = (W - 2 * M - GAP) // 2
    vc, cp = measure(FC, "Просмотр → корзина в категории"), measure(FC, "Корзина → покупка в категории")
    p.chart("funnel_cat", "clusteredBarChart", M, 172, half, 532,
            "Конверсия по категориям (сессия внутри категории)",
            {"Category": [(column(FC, "category_l1"), "Категория")], "Y": [(vc, "Просмотр → корзина"),
                                                                             (cp, "Корзина → покупка")]},
            colors=[(vc, BLUE), (cp, ORANGE)], sort=[(vc, "Descending")],
            objects={"labels": [{"properties": props(show=True, fontSize=8)}]})
    ret = measure(CO, "Удержание (неделя N ≥ 1)")
    p.table("cohorts", "pivotTable", M + half + GAP, 172, half, 470,
            "Когорты: доля покупателей когорты с покупкой в неделю N",
            {"Rows": [(column(CO, "cohort_week"), "Когорта (неделя 1-й покупки)")],
             "Columns": [(column(CO, "week_n"), "Неделя N")], "Values": [(ret, "Удержание")]},
            objects={"values": gradient(ret)})
    p.textbox("cohort_note", M + half + GAP, 650, half, 54, [
        ("Когорта = неделя первой покупки в окне данных (с понедельника). Неделя 0 (100%) скрыта; "
         "данных два месяца, поэтому кривые обрываются на 5–8 неделях.", 9, False, MUTED)])
    return p


def page_revenue():
    p = Page("revenue", "Выручка и цены",
             "GMV = сумма цен покупок, у.е. Заказ = сессия с покупкой. Полосы на графике — аномалии данных и события.")
    # Карточки без автосокращения «млн»: заказы и покупки — полным числом с разделителем тысяч
    cards_row(p, 68, 92, [("gmv", measure(K, "GMV (млн у.е.)")), ("orders", measure(K, "Заказы")),
                          ("purchases", measure(K, "Покупки")), ("aov", measure(K, "Средний чек (у.е.)"))], units=1)
    # Ряд 2: GMV по дням (широко) + ABC; ряд 3: доли категорий + таблица эластичности (все столбцы без прокрутки)
    y2, h2, w_gmv = 172, 250, 820
    gmv = measure(G, "GMV за день (у.е.)")
    gap, sale, bf = (measure(G, "15.11: нет покупок в данных"), measure(G, "16–17.11: всплеск распродажи"),
                     measure(G, "29.11: Чёрная пятница"))
    p.chart("gmv_daily", "lineStackedColumnComboChart", M, y2, w_gmv, h2,
            "GMV по дням, у.е.: 15.11 — 0 покупок при 6,2 млн событий; 16–17.11 — всплеск; 29.11 — Чёрная пятница",
            {"Category": [(column(D, "date"), "Дата")],
             "ColumnY": [(gap, None), (sale, None), (bf, None)],
             "Y": [(gmv, "GMV за день")],
             "Tooltips": [(measure(G, "Событие дня"), "Событие")]},
            colors=[(gmv, BLUE), (gap, "#C7CED6"), (sale, "#F2C48D"), (bf, "#E7A1AB")],
            sort=[(column(D, "date"), "Ascending")],
            objects={"lineStyles": [{"properties": props(strokeWidth=2, showMarker=True)}],
                     "valueAxis": [{"properties": props(fontSize=9, showAxisTitle=False, secShow=False)}]})
    share_p, share_r = measure(ABC, "Доля товаров"), measure(ABC, "Доля выручки")
    x_abc = M + w_gmv + GAP
    p.chart("abc", "clusteredColumnChart", x_abc, y2, W - M - x_abc, h2, "ABC товаров: доля товаров и доля выручки",
            {"Category": [(column(ABC, "abc_class"), "Класс")], "Y": [(share_p, None), (share_r, None)]},
            colors=[(share_p, GREY), (share_r, BLUE)], sort=[(column(ABC, "abc_class"), "Ascending")],
            objects={"labels": [{"properties": props(show=True, fontSize=8)}]})
    y3, h3, w_cat = 434, 270, 420
    cat_share = measure(CR, "Доля выручки категории")
    p.chart("cat_rev", "clusteredBarChart", M, y3, w_cat, h3, "Доля выручки по категориям",
            {"Category": [(column(CR, "category_l1"), "Категория")], "Y": [(cat_share, None)]},
            colors=[(cat_share, BLUE)], sort=[(cat_share, "Descending")], legend=False,
            objects={"labels": [{"properties": props(show=True, fontSize=8)}],
                     "categoryAxis": [{"properties": props(fontSize=8, showAxisTitle=False)}]})
    x3 = M + w_cat + GAP
    p.table("elasticity", "tableEx", x3, y3, W - M - x3, h3,
            "Ценовая эластичность, топ-10 категорий: оценка [95% ДИ]; продвигать скидками, если весь ДИ левее −1",
            {"Values": [(column(EL, "category_l1"), "Категория"),
                        (measure(EL, "Товаров в оценке"), "Товаров"),
                        (measure(EL, "Оценка и ДИ (как в плане)"), "Как в плане"),
                        (measure(EL, "Оценка и ДИ (без 15–18.11)"), "Без 15–18.11, эффект даты"),
                        (column(EL, "verdict"), "Решение")]},
            sort=[(column(EL, "revenue_rank"), "Ascending")], font=9)
    return p


def page_scoring():
    p = Page("scoring", "Скоринг",
             "Склонность к покупке в следующие 7 дней. Test: срез 22.11.2019, 4,74 млн пользователей, "
             "доля покупателей 1,54%. LightGBM (15 признаков) против логрегрессии на RFM и случайного выбора.")
    half = (W - 2 * M - GAP) // 2
    p.card("summary", M, 68, half, 92, measure(CC, "Итог скоринга"), label="Главное", size=16, wrap=True)
    w = (half - 2 * GAP) // 3
    x0 = M + half + GAP
    for i, (key, name) in enumerate([("lift", "Lift топ-10%"), ("lr10", "Захват топ-10%: логрегрессия"),
                                     ("gb20", "Захват топ-20%: LightGBM")]):
        p.card(key, x0 + i * (w + GAP), 68, w, 92, measure(CC, name))
    lg, lr, rnd = (measure(CC, "Захват: LightGBM"), measure(CC, "Захват: логрегрессия RFM"),
                   measure(CC, "Захват: случайный обзвон"))
    p.chart("capture", "lineChart", M, 172, half, 532,
            "Доля покупателей, пойманных при охвате топ-X% пользователей по скору",
            {"Category": [(column(CC, "share_contacted"), "Охват")],
             "Y": [(lg, "LightGBM"), (lr, "Логрегрессия RFM"), (rnd, "Случайный выбор")]},
            colors=[(lg, BLUE), (lr, ORANGE), (rnd, GREY)], sort=[(column(CC, "share_contacted"), "Ascending")],
            objects={"lineStyles": [{"properties": props(strokeWidth=2)}]})
    sb, snb = measure(SH, "Доля покупателей"), measure(SH, "Доля непокупателей")
    p.chart("score_hist", "clusteredColumnChart", M + half + GAP, 172, half, 470,
            "Распределение скора LightGBM: покупатели и непокупатели (доля каждой группы)",
            {"Category": [(column(SH, "bin_label"), "Скор")], "Y": [(sb, "Покупатели"), (snb, "Непокупатели")]},
            colors=[(sb, BLUE), (snb, GREY)], sort=[(column(SH, "bin_label"), "Ascending")])
    p.textbox("score_note", M + half + GAP, 650, half, 54, [
        ("Склонность — не эффект промо: кого стоит трогать скидкой, покажут только uplift-модель и A/B-тест. "
         "Метрики: models/metrics.json, ноутбук 04_model.", 9, False, MUTED)])
    return p


# ------------------------------------------------------------------ тема и файлы отчёта
THEME = {
    "name": "rees46",
    "dataColors": [BLUE, ORANGE, GREY, RED, GREEN, "#6C4AB6", "#E0B341", "#3C9DD0"],
    "background": CARD_BG, "foreground": INK, "foregroundNeutralSecondary": MUTED,
    "backgroundLight": CARD_BG, "backgroundNeutral": LINE, "tableAccent": BLUE,
    "visualStyles": {
        "*": {"*": {
            "background": [{"show": True, "color": {"solid": {"color": CARD_BG}}, "transparency": 0}],
            "border": [{"show": True, "color": {"solid": {"color": LINE}}, "radius": 6}],
            "title": [{"fontFamily": "Segoe UI Semibold", "fontSize": 12, "fontColor": {"solid": {"color": INK}}}],
            "valueAxis": [{"gridlineColor": {"solid": {"color": LINE}}, "labelColor": {"solid": {"color": MUTED}}}],
            "categoryAxis": [{"labelColor": {"solid": {"color": MUTED}}}],
            "legend": [{"labelColor": {"solid": {"color": MUTED}}}]}},
        "page": {"*": {"background": [{"color": {"solid": {"color": PAGE_BG}}, "transparency": 0}]}},
        "card": {"*": {"labels": [{"fontSize": 22, "color": {"solid": {"color": INK}}}],
                       "categoryLabels": [{"fontSize": 10, "color": {"solid": {"color": MUTED}}}]}},
    },
}


def dump(path: pathlib.Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def check_fields(pages):
    """Каждое поле отчёта должно существовать в TMDL-модели (иначе визуал откроется с ошибкой)."""
    import re
    known = set()
    for f in (DASH / "rees46.SemanticModel" / "definition" / "tables").glob("*.tmdl"):
        t = f.stem
        for m in re.finditer(r"^\t(?:measure '([^']+)'|column (\S+))", f.read_text(encoding="utf-8"), re.M):
            known.add(f"{t}.{m.group(1) or m.group(2)}")
    missing = set()

    def walk(o):
        if isinstance(o, dict):
            for kind in ("Measure", "Column"):
                if kind in o and isinstance(o[kind], dict) and "Property" in o[kind]:
                    ref = qref({kind: o[kind]})
                    if ref not in known:
                        missing.add(ref)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for p in pages:
        walk(p.visuals)
    assert not missing, f"поля отсутствуют в модели: {sorted(missing)}"


def main():
    if DEF.exists():
        shutil.rmtree(DEF)
    import_ver = {"visual": "2.12.0", "report": "3.4.0", "page": "2.3.1"}
    dump(REP / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": "rees46"},
        "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, "rees46/report"))}})
    dump(REP / "definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": "../rees46.SemanticModel"}}})
    dump(REP / "StaticResources" / "RegisteredResources" / THEME_NAME, THEME)
    assert (REP / "StaticResources" / "SharedResources" / "BaseThemes" / f"{BASE_THEME}.json").exists()
    dump(DEF / "version.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"})
    dump(DEF / "report.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json",
        "themeCollection": {
            "baseTheme": {"name": BASE_THEME, "reportVersionAtImport": import_ver, "type": "SharedResources"},
            "customTheme": {"name": THEME_NAME, "reportVersionAtImport": import_ver, "type": "RegisteredResources"}},
        "objects": {"section": [{"properties": {"verticalAlignment": {"expr": {"Literal": {"Value": "'Top'"}}}}}]},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": THEME_NAME, "path": THEME_NAME, "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                     "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                     "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True}})
    pages = [page_funnel(), page_revenue(), page_scoring()]
    check_fields(pages)
    dump(DEF / "pages" / "pages.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
        "pageOrder": [p.name for p in pages], "activePageName": pages[0].name})
    for p in pages:
        dump(DEF / "pages" / p.name / "page.json", {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json",
            "name": p.name, "displayName": p.title, "displayOption": "FitToPage", "height": H, "width": W})
        for v in p.visuals:
            dump(DEF / "pages" / p.name / "visuals" / v["name"] / "visual.json", v)
        print(f"{p.title}: {len(p.visuals)} визуалов")


if __name__ == "__main__":
    main()
