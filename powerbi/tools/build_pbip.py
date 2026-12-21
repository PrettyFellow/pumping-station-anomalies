"""Generate the Power BI project (PBIP: TMDL semantic model + PBIR report) from a spec.

    python powerbi/tools/build_pbip.py [--data-folder C:\\path\\to\\powerbi\\data]

The semantic model's columns are read from the Parquet files in powerbi/data (written by
`pumpwatch export-bi`), so the model always matches the export. Measures, relationships and
report pages are declared below. The output is plain text (TMDL and JSON), opened by
Power BI Desktop through powerbi/PumpWatch.pbip and reviewable in git.

This script bootstraps the project. Once you edit the report in Power BI Desktop, save it
there and stop regenerating, or your manual changes will be overwritten.
"""
from __future__ import annotations

import argparse
import json
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]          # powerbi/
NAME = "PumpWatch"
NS = uuid.UUID("6f1c3c3e-6a52-4f39-9d1e-4b1f0e9d2a77")
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"


def tag(*parts: str) -> str:
    """Stable lineage tags, so regenerating does not churn the files."""
    return str(uuid.uuid5(NS, "/".join(parts)))


def q(name: str) -> str:
    """Quote a TMDL / DAX object name when needed."""
    return name if name.isidentifier() else "'" + name.replace("'", "''") + "'"


# ----------------------------------------------------------------------------- model spec
@dataclass
class Table:
    name: str
    file: str
    is_fact: bool
    description: str
    sort_by: dict[str, str] = field(default_factory=dict)
    is_date: bool = False


TABLES = [
    Table("Calendar", "dim_date", False, "Calendar 2025 with Portuguese holidays.",
          {"Month": "Month number", "Weekday": "Weekday number"}, is_date=True),
    Table("Time of day", "dim_time_of_day", False, "The 96 quarter hours of a day."),
    Table("Tariff period", "dim_tariff_period", False,
          "ERSE weekly-cycle periods: Ponta, Cheias, Vazio normal, Super vazio.",
          {"Tariff period": "Price rank", "Tariff period (EN)": "Price rank"}),
    Table("Station", "dim_station", False, "The six pumping stations (fictional utility)."),
    Table("Pump", "dim_pump", False, "Pumps with their rated duty point."),
    Table("Contract", "dim_contract", False, "Supply contracts, SCD type 2 versions."),
    Table("Supplier", "dim_supplier", False, "Electricity suppliers (fictional)."),
    Table("Anomaly type", "dim_anomaly_type", False, "Catalogue of billing and operational anomalies."),
    Table("Station 15min", "fct_station_15min", True,
          "Grain: station x quarter hour. Utility meter, datalogger and OMIE price."),
    Table("Station daily", "fct_station_daily", True, "Grain: station x day. Daily indicators."),
    Table("Pump daily", "fct_pump_daily", True, "Grain: pump x day. Running hours and efficiency."),
    Table("Invoice", "fct_invoice", True, "Grain: invoice. Header totals."),
    Table("Invoice line", "fct_invoice_line", True, "Grain: invoice line."),
    Table("Invoice reconciliation", "fct_invoice_reconciliation", True,
          "Grain: invoice x tariff period. Invoiced vs metered energy and price."),
    Table("Billing finding", "fct_billing_finding", True, "Grain: billing error found by the SQL audit."),
    Table("Anomaly event", "fct_anomaly_event", True, "Grain: detected event (billing or operational)."),
    Table("Daily anomaly score", "fct_daily_anomaly_score", True,
          "Grain: station x day. Robust z-scores and the Isolation Forest score."),
    Table("Detection scorecard", "fct_detection_scorecard", True,
          "Grain: anomaly type. Injected vs found, for evaluation."),
]

EUR0, EUR2, EUR4 = "\\€ #,0", "\\€ #,0.00", "\\€ #,0.0000"
INT, DEC1, DEC3, PCT1, PCT0 = "#,0", "#,0.0", "0.000", "0.0%", "0%"

# (table, measure, DAX, format, display folder)
MEASURES = [
    ("Station 15min", "Grid kWh", "SUM('Station 15min'[grid_kwh])", INT, "Energy"),
    ("Station 15min", "Grid MWh", "DIVIDE([Grid kWh], 1000)", DEC1, "Energy"),
    ("Station 15min", "Datalogger kWh", "SUM('Station 15min'[logger_kwh])", INT, "Energy"),
    ("Station 15min", "Datalogger vs meter", "DIVIDE([Datalogger kWh], [Grid kWh])", PCT1, "Energy"),
    ("Station 15min", "Average load kW", "AVERAGE('Station 15min'[grid_kwh]) * 4", DEC1, "Energy"),
    ("Station 15min", "Reactive kvarh", "SUM('Station 15min'[grid_kvarh])", INT, "Energy"),
    ("Station 15min", "tan phi", "DIVIDE([Reactive kvarh], [Grid kWh])", "0.00", "Energy"),
    ("Station 15min", "Volume pumped m3", "SUM('Station 15min'[volume_pumped_m3])", INT, "Water"),
    ("Station 15min", "Specific energy kWh/m3", "DIVIDE([Grid kWh], [Volume pumped m3])", DEC3, "Water"),
    ("Station 15min", "Energy cost EUR", "SUM('Station 15min'[energy_cost_eur])", EUR0, "Cost"),
    ("Station 15min", "Energy cost EUR/m3", "DIVIDE([Energy cost EUR], [Volume pumped m3])", EUR4, "Cost"),
    ("Station 15min", "Energy price EUR/MWh", "DIVIDE([Energy cost EUR], [Grid kWh]) * 1000", EUR2, "Cost"),
    ("Station 15min", "OMIE price EUR/MWh", "AVERAGE('Station 15min'[omie_price_eur_mwh])", EUR2, "Cost"),
    ("Station 15min", "Ponta kWh",
     "CALCULATE([Grid kWh], 'Tariff period'[TariffPeriodKey] = \"P\")", INT, "Tariff"),
    ("Station 15min", "Ponta share", "DIVIDE([Ponta kWh], [Grid kWh])", PCT1, "Tariff"),
    ("Station 15min", "Vazio share",
     "DIVIDE(CALCULATE([Grid kWh], 'Tariff period'[TariffPeriodKey] IN {\"VN\", \"SV\"}), [Grid kWh])",
     PCT1, "Tariff"),
    ("Station daily", "Avoidable ponta share", "AVERAGE('Station daily'[avoidable_ponta_share])", PCT1, ""),
    ("Station daily", "Avg temperature C", "AVERAGE('Station daily'[avg_temperature_c])", DEC1, ""),
    ("Pump daily", "Pump run hours", "SUM('Pump daily'[run_hours])", INT, ""),
    ("Pump daily", "Pump starts", "SUM('Pump daily'[starts])", INT, ""),
    ("Pump daily", "Pump specific energy kWh/m3",
     "DIVIDE(SUM('Pump daily'[alone_kwh]), SUM('Pump daily'[alone_volume_m3]))", DEC3, ""),
    ("Pump daily", "Pump pressure bar", "AVERAGE('Pump daily'[alone_avg_pressure_bar])", "0.00", ""),
    ("Invoice", "Invoices", "DISTINCTCOUNT('Invoice'[Invoice])", INT, ""),
    ("Invoice", "Invoiced EUR", "SUM('Invoice'[total_amount])", EUR0, ""),
    ("Invoice", "Invoiced net EUR", "SUM('Invoice'[net_amount])", EUR0, ""),
    ("Invoice line", "Invoice line EUR", "SUM('Invoice line'[amount])", EUR2, ""),
    ("Invoice reconciliation", "Invoiced kWh", "SUM('Invoice reconciliation'[invoiced_kwh])", INT, ""),
    ("Invoice reconciliation", "Metered kWh", "SUM('Invoice reconciliation'[metered_kwh])", INT, ""),
    ("Invoice reconciliation", "kWh difference", "[Invoiced kWh] - [Metered kWh]", INT, ""),
    ("Invoice reconciliation", "kWh difference %", "DIVIDE([kWh difference], [Metered kWh])", PCT1, ""),
    ("Invoice reconciliation", "Invoiced energy EUR",
     "SUM('Invoice reconciliation'[invoiced_energy_eur])", EUR0, ""),
    ("Invoice reconciliation", "Expected energy EUR",
     "SUM('Invoice reconciliation'[expected_energy_eur])", EUR0, ""),
    ("Billing finding", "Billing findings", "COUNTROWS('Billing finding')", INT, ""),
    ("Billing finding", "EUR at stake", "SUM('Billing finding'[amount_at_stake_eur])", EUR0, ""),
    ("Billing finding", "EUR at stake % of invoiced", "DIVIDE([EUR at stake], [Invoiced EUR])", PCT1, ""),
    ("Anomaly event", "Events", "COUNTROWS('Anomaly event')", INT, ""),
    ("Anomaly event", "Operational events",
     "CALCULATE([Events], 'Anomaly event'[Detection source] = \"Operational rules (Python)\")", INT, ""),
    ("Anomaly event", "True events", "SUM('Anomaly event'[is_true_positive])", INT, ""),
    ("Anomaly event", "Event precision", "DIVIDE([True events], [Events])", PCT0, ""),
    ("Anomaly event", "Detection delay days", "AVERAGE('Anomaly event'[detection_delay_days])", DEC1, ""),
    ("Daily anomaly score", "IForest flagged days", "SUM('Daily anomaly score'[iforest_flag])", INT, ""),
    ("Detection scorecard", "Incidents injected", "SUM('Detection scorecard'[injected])", INT, ""),
    ("Detection scorecard", "Incidents found", "SUM('Detection scorecard'[found])", INT, ""),
    ("Detection scorecard", "Operational incidents injected",
     "CALCULATE([Incidents injected], 'Detection scorecard'[Scorecard domain] = \"operational\")", INT, ""),
    ("Detection scorecard", "Operational incidents found",
     "CALCULATE([Incidents found], 'Detection scorecard'[Scorecard domain] = \"operational\")", INT, ""),
    ("Detection scorecard", "Recall", "DIVIDE([Incidents found], [Incidents injected])", PCT0, ""),
    ("Detection scorecard", "Found by IForest", "SUM('Detection scorecard'[iforest_found])", INT, ""),
    ("Detection scorecard", "Avg delay days", "AVERAGE('Detection scorecard'[avg_delay_days])", DEC1, ""),
]

DIM_KEYS = {
    "station_key": ("Station", "StationKey"), "date_key": ("Calendar", "DateKey"),
    "time_key": ("Time of day", "TimeKey"), "tariff_period_key": ("Tariff period", "TariffPeriodKey"),
    "contract_key": ("Contract", "ContractKey"), "supplier_key": ("Supplier", "SupplierKey"),
    "pump_key": ("Pump", "PumpKey"), "anomaly_type_key": ("Anomaly type", "AnomalyTypeKey"),
}

TYPES = {"BIGINT": "int64", "INTEGER": "int64", "DOUBLE": "double", "VARCHAR": "string",
         "DATE": "dateTime", "TIMESTAMP": "dateTime", "BOOLEAN": "boolean", "SMALLINT": "int64"}


def schema_of(data_dir: Path, file: str) -> list[tuple[str, str]]:
    con = duckdb.connect()
    rows = con.execute(f"describe select * from read_parquet('{(data_dir / file).as_posix()}.parquet')").fetchall()
    return [(r[0], r[1]) for r in rows]


# ----------------------------------------------------------------------------- TMDL writer
def write_model(out: Path, data_dir: Path, data_folder: str) -> list[tuple[str, str, str, str]]:
    d = out / "definition"
    (d / "tables").mkdir(parents=True)
    (out / "definition.pbism").write_text(json.dumps({
        "$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.2", "settings": {}}, indent=2), encoding="utf-8")
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1600\n\n", encoding="utf-8")

    rels: list[tuple[str, str, str, str]] = []
    for t in TABLES:
        cols = schema_of(data_dir, t.file)
        lines = [f"/// {t.description}", f"table {q(t.name)}", f"\tlineageTag: {tag(t.name)}"]
        if t.is_date:
            lines.append("\tdataCategory: Time")
        lines.append("")
        for m_table, m_name, dax, fmt, folder in MEASURES:
            if m_table != t.name:
                continue
            lines += [f"\tmeasure {q(m_name)} = {dax}", f"\t\tformatString: {fmt}"]
            if folder:
                lines.append(f"\t\tdisplayFolder: {folder}")
            lines += [f"\t\tlineageTag: {tag(t.name, 'm', m_name)}", ""]
        for col, dtype in cols:
            ttype = TYPES[dtype.split("(")[0]]
            hidden = col in DIM_KEYS or col.endswith("Key") or (t.is_fact and col.islower())
            lines.append(f"\tcolumn {q(col)}")
            lines.append(f"\t\tdataType: {ttype}")
            if hidden:
                lines.append("\t\tisHidden")
            if t.is_date and col == "Date":
                lines.append("\t\tisKey")
            if dtype == "DATE":
                lines.append("\t\tformatString: yyyy-mm-dd")
            elif dtype == "TIMESTAMP":
                lines.append("\t\tformatString: yyyy-mm-dd hh:nn")
            elif ttype == "int64":
                lines.append("\t\tformatString: 0")
            lines.append(f"\t\tlineageTag: {tag(t.name, 'c', col)}")
            lines.append("\t\tsummarizeBy: none")
            lines.append(f"\t\tsourceColumn: {col}")
            if col in t.sort_by:
                lines.append(f"\t\tsortByColumn: {q(t.sort_by[col])}")
            if dtype == "DATE":
                lines += ["", "\t\tannotation UnderlyingDateTimeDataType = Date"]
            lines.append("")
            if t.is_fact and col in DIM_KEYS:
                rels.append((t.name, col, *DIM_KEYS[col]))
        lines += [
            f"\tpartition {q(t.name)} = m",
            "\t\tmode: import",
            "\t\tsource =",
            "\t\t\t\tlet",
            f'\t\t\t\t    Source = Parquet.Document(File.Contents(DataFolder & "\\{t.file}.parquet"))',
            "\t\t\t\tin",
            "\t\t\t\t    Source",
            "",
        ]
        (d / "tables" / f"{t.name}.tmdl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    rel_lines = []
    for f_table, f_col, t_table, t_col in rels:
        rel_lines += [f"relationship {tag('rel', f_table, f_col)}",
                      f"\tfromColumn: {q(f_table)}.{q(f_col)}",
                      f"\ttoColumn: {q(t_table)}.{q(t_col)}", ""]
    (d / "relationships.tmdl").write_text("\n".join(rel_lines), encoding="utf-8")

    (d / "expressions.tmdl").write_text(
        f'/// Folder with the Parquet files written by `pumpwatch export-bi`.\n'
        f'expression DataFolder = "{data_folder}" meta [IsParameterQuery=true, Type="Text", '
        f'IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {tag('DataFolder')}\n\n"
        f"\tannotation PBI_ResultType = Text\n\n", encoding="utf-8")

    order = json.dumps(["DataFolder"] + [t.name for t in TABLES])
    model = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
             "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects",
             "\t\treturnErrorValuesAsNull", "", f"annotation PBI_QueryOrder = {order}", "",
             "annotation __PBI_TimeIntelligenceEnabled = 0", ""]
    model += [f"ref table {q(t.name)}" for t in TABLES]
    (d / "model.tmdl").write_text("\n".join(model) + "\n", encoding="utf-8")
    return rels


# ----------------------------------------------------------------------------- report spec
def col(table: str, column: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}}


def meas(table: str, measure: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": measure}}


MEASURE_TABLE = {m[1]: m[0] for m in MEASURES}


def f(ref: str) -> dict:
    """'Table[Column]' -> column field, 'Measure name' -> measure field."""
    if "[" in ref:
        table, column = ref[:-1].split("[", 1)
        return col(table, column)
    return meas(MEASURE_TABLE[ref], ref)


def qref(field_: dict) -> str:
    kind = "Column" if "Column" in field_ else "Measure"
    return f"{field_[kind]['Expression']['SourceRef']['Entity']}.{field_[kind]['Property']}"


def lit(value) -> dict:
    if isinstance(value, bool):
        v = "true" if value else "false"
    elif isinstance(value, (int, float)):
        v = f"{value}D"
    else:
        v = "'" + str(value).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": v}}}


@dataclass
class V:
    kind: str
    x: int
    y: int
    w: int
    h: int
    roles: dict[str, list[str]] = field(default_factory=dict)
    title: str = ""
    sort: tuple[str, str] | None = None     # (field ref, Ascending|Descending)
    text: str = ""                          # textbox
    subtitle: str = ""


M = 16  # page margin


def header(title: str, sub: str) -> V:
    return V("textbox", M, 4, 840, 68, text=title, subtitle=sub)


def slicer(ref: str, x: int, title: str) -> V:
    return V("slicer", x, 8, 196, 60, {"Values": [ref]})


def cards(measures: list[str], y: int = 78, h: int = 100) -> list[V]:
    n, gap = len(measures), 12
    w = (1280 - 2 * M - gap * (n - 1)) // n
    return [V("card", M + i * (w + gap), y, w, h, {"Values": [m]}) for i, m in enumerate(measures)]


PAGES: list[tuple[str, str, list[V]]] = [
    ("overview", "Overview", [
        header("Energy overview", "Six pumping stations, 2025. Utility meter, datalogger and OMIE prices."),
        slicer("Station[Station]", 872, "Station"),
        slicer("Calendar[Year-month]", 1068, "Month"),
        *cards(["Energy cost EUR", "Grid MWh", "Volume pumped m3", "Specific energy kWh/m3",
                "Energy cost EUR/m3"]),
        V("lineChart", M, 184, 760, 260, {"Category": ["Calendar[Year-month]"], "Y": ["Energy cost EUR"],
                                         "Series": ["Station[Station]"]}, "Monthly energy cost by station"),
        V("clusteredBarChart", 788, 184, 476, 260, {"Category": ["Station[Station]"],
                                                    "Y": ["Energy cost EUR"]},
          "Energy cost by station", sort=("Energy cost EUR", "Descending")),
        V("columnChart", M, 456, 760, 248, {"Category": ["Calendar[Year-month]"], "Y": ["Grid kWh"],
                                            "Series": ["Tariff period[Tariff period]"]},
          "Energy by tariff period (kWh)"),
        V("tableEx", 788, 456, 476, 248, {"Values": [
            "Station[Station]", "Grid MWh", "Specific energy kWh/m3",
            "Energy cost EUR/m3", "Ponta share"]}, "Station efficiency"),
    ]),
    ("billing", "Billing audit", [
        header("Billing audit", "Every invoice re-priced from the meter, the contract in force and OMIE."),
        slicer("Station[Station]", 872, "Station"),
        slicer("Supplier[Supplier]", 1068, "Supplier"),
        *cards(["Invoiced EUR", "Invoices", "Billing findings", "EUR at stake",
                "EUR at stake % of invoiced"]),
        V("clusteredBarChart", M, 190, 620, 254, {"Category": ["Anomaly type[Anomaly type]"],
                                                  "Y": ["EUR at stake"]},
          "Money at stake by error type", sort=("EUR at stake", "Descending")),
        V("clusteredColumnChart", 648, 190, 616, 254, {"Category": ["Calendar[Year-month]"],
                                                       "Y": ["Invoiced kWh", "Metered kWh"]},
          "Invoiced vs metered energy (kWh)"),
        V("tableEx", M, 456, 1248, 248, {"Values": [
            "Billing finding[Invoice]", "Station[Station]", "Anomaly type[Anomaly type]",
            "Billing finding[Period start]", "Billing finding[Detail]", "EUR at stake",
            "Anomaly type[Recommended action]"]}, "Billing findings",
          sort=("EUR at stake", "Descending")),
    ]),
    ("operations", "Operations", [
        header("Operational anomalies",
               "Physics rules on datalogger and meter data, checked against injected incidents."),
        slicer("Station[Station]", 872, "Station"),
        slicer("Anomaly type[Domain]", 1068, "Domain"),
        *cards(["Operational events", "Event precision", "Operational incidents injected",
                "Operational incidents found", "IForest flagged days"]),
        V("lineChart", M, 184, 760, 260, {"Category": ["Calendar[Date]"],
                                         "Y": ["Pump specific energy kWh/m3"],
                                         "Series": ["Pump[Pump]"]},
          "Pump specific energy when running alone (kWh/m3)"),
        V("tableEx", 788, 184, 476, 260, {"Values": [
            "Anomaly type[Anomaly type]", "Incidents injected", "Incidents found", "Recall",
            "Avg delay days", "Found by IForest"]}, "Detection scorecard"),
        V("tableEx", M, 456, 1248, 248, {"Values": [
            "Station[Station]", "Pump[Pump code]", "Anomaly type[Anomaly type]",
            "Anomaly event[Detection source]", "Anomaly event[Start date]",
            "Anomaly event[End date]", "Anomaly event[Evidence]", "Detection delay days"]},
          "Detected events", sort=("Anomaly event[Start date]", "Ascending")),
    ]),
    ("tariffs", "Tariffs and prices", [
        header("Tariffs and market prices", "When the energy is used, and what it costs. OMIE prices are real data."),
        slicer("Station[Station]", 872, "Station"),
        slicer("Calendar[Day type]", 1068, "Day type"),
        V("columnChart", M, 76, 760, 300, {"Category": ["Time of day[Hour]"], "Y": ["Average load kW"],
                                           "Series": ["Tariff period[Tariff period]"]},
          "Average load by hour of day (kW)"),
        V("lineChart", 788, 76, 476, 300, {"Category": ["Calendar[Date]"], "Y": ["OMIE price EUR/MWh"]},
          "OMIE day-ahead price, Portugal (EUR/MWh)"),
        V("donutChart", M, 388, 380, 316, {"Category": ["Tariff period[Tariff period]"],
                                           "Y": ["Grid kWh"]}, "Energy by tariff period"),
        V("tableEx", 408, 388, 856, 316, {"Values": [
            "Station[Station]", "Grid MWh", "Ponta share", "Vazio share", "Energy price EUR/MWh",
            "Avoidable ponta share", "tan phi"]}, "Tariff exposure by station",
          sort=("Ponta share", "Descending")),
    ]),
]


def visual_json(page: str, i: int, v: V) -> dict:
    name = f"{page}_{i:02d}_{v.kind}"
    out: dict = {
        "$schema": f"{SCHEMA}/item/report/definition/visualContainer/2.4.0/schema.json",
        "name": name,
        "position": {"x": v.x, "y": v.y, "z": i * 1000, "height": v.h, "width": v.w, "tabOrder": i * 1000},
    }
    if v.kind == "textbox":
        out["visual"] = {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": [
                {"textRuns": [{"value": v.text, "textStyle": {"fontWeight": "bold", "fontSize": "18pt"}}]},
                {"textRuns": [{"value": v.subtitle, "textStyle": {"fontSize": "10pt", "color": "#605E5C"}}]},
            ]}}]},
            "drillFilterOtherVisuals": True,
        }
        return out
    state = {}
    for role, refs in v.roles.items():
        projs = []
        for r in refs:
            fld = f(r)
            p = {"field": fld, "queryRef": qref(fld), "nativeQueryRef": qref(fld).split(".", 1)[1]}
            if role in ("Category", "Rows") and v.kind != "tableEx":
                p["active"] = True
            projs.append(p)
        state[role] = {"projections": projs}
    visual: dict = {"visualType": v.kind, "query": {"queryState": state}, "drillFilterOtherVisuals": True}
    if v.sort:
        visual["query"]["sortDefinition"] = {
            "sort": [{"field": f(v.sort[0]), "direction": v.sort[1]}], "isDefaultSort": False}
    objects: dict = {}
    if v.kind == "slicer":
        objects["data"] = [{"properties": {"mode": lit("Dropdown")}}]
    if v.kind in ("lineChart", "columnChart", "clusteredColumnChart", "clusteredBarChart"):
        objects["legend"] = [{"properties": {"show": lit(True), "position": lit("Top")}}]
    if v.kind == "clusteredBarChart":
        objects["labels"] = [{"properties": {"show": lit(True)}}]
    if objects:
        visual["objects"] = objects
    vco: dict = {}
    if v.title:
        vco["title"] = [{"properties": {"show": lit(True), "text": lit(v.title)}}]
    if v.kind == "card":
        vco["title"] = [{"properties": {"show": lit(False)}}]
    if vco:
        visual["visualContainerObjects"] = vco
    out["visual"] = visual
    return out


ACTIVE_PAGE = PAGES[0][0]


def write_report(out: Path) -> None:
    d = out / "definition"
    d.mkdir(parents=True)
    (out / "definition.pbir").write_text(json.dumps({
        "$schema": f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0",
        "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2), encoding="utf-8")
    (d / "version.json").write_text(json.dumps({
        "$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"}, indent=2), encoding="utf-8")
    (d / "report.json").write_text(json.dumps({
        "$schema": f"{SCHEMA}/item/report/definition/report/3.0.0/schema.json",
        "themeCollection": {"baseTheme": {"name": "CY24SU06", "reportVersionAtImport": {
            "visual": "1.8.50", "report": "2.0.50", "page": "1.3.50"}, "type": "SharedResources"}},
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "allowChangeFilterTypes": True, "useEnhancedTooltips": True},
    }, indent=2), encoding="utf-8")
    pages_dir = d / "pages"
    pages_dir.mkdir()
    (pages_dir / "pages.json").write_text(json.dumps({
        "$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": [p[0] for p in PAGES], "activePageName": ACTIVE_PAGE}, indent=2), encoding="utf-8")
    for page_name, display, visuals in PAGES:
        pd = pages_dir / page_name
        (pd / "visuals").mkdir(parents=True)
        (pd / "page.json").write_text(json.dumps({
            "$schema": f"{SCHEMA}/item/report/definition/page/2.0.0/schema.json",
            "name": page_name, "displayName": display, "displayOption": "FitToPage",
            "height": 720, "width": 1280}, indent=2), encoding="utf-8")
        for i, v in enumerate(visuals):
            vj = visual_json(page_name, i, v)
            vd = pd / "visuals" / vj["name"]
            vd.mkdir()
            (vd / "visual.json").write_text(json.dumps(vj, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-folder", default=str((ROOT / "data").resolve()),
                    help="absolute path Power BI reads the Parquet files from")
    ap.add_argument("--active-page", default=PAGES[0][0], help="page the report opens on")
    args = ap.parse_args()
    global ACTIVE_PAGE
    ACTIVE_PAGE = args.active_page
    data_dir = ROOT / "data"
    for p in (ROOT / f"{NAME}.SemanticModel", ROOT / f"{NAME}.Report"):
        shutil.rmtree(p, ignore_errors=True)
    rels = write_model(ROOT / f"{NAME}.SemanticModel", data_dir, args.data_folder)
    write_report(ROOT / f"{NAME}.Report")
    (ROOT / f"{NAME}.pbip").write_text(json.dumps({
        "$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}}, indent=2), encoding="utf-8")
    print(f"{len(TABLES)} tables, {len(MEASURES)} measures, {len(rels)} relationships, "
          f"{len(PAGES)} pages -> {ROOT}")


if __name__ == "__main__":
    main()
