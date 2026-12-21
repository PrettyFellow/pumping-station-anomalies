"""Silver: conformed, validated, deduplicated tables in UTC and SI-ish units.

Each function returns (valid, quarantined). Quarantined rows keep a reject reason.
"""
from __future__ import annotations

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from pumpwatch.transforms.common import local_day_start_utc, pt_decimal, split_valid

TZ = "Europe/Lisbon"
GOOD_OPC = 192
PERIOD_CODES = {"PONTA": "P", "CHEIAS": "C", "VAZIO_NORMAL": "VN", "SUPER_VAZIO": "SV"}
LINE_TYPES = {"ENERGIA_ATIVA": "active_energy", "REGULARIZACAO": "adjustment",
              "POTENCIA_CONTRATADA": "contracted_power", "POTENCIA_HORAS_PONTA": "peak_hour_power",
              "ENERGIA_REATIVA": "reactive_energy", "IEC": "excise_tax"}


def _map_expr(mapping: dict[str, str], col: str):
    return F.create_map(*[F.lit(x) for kv in mapping.items() for x in kv])[F.col(col)]


# ---------------------------------------------------------------- datalogger ------------
def telemetry_rules() -> dict:
    return {
        "missing_timestamp": F.col("ts_utc").isNull(),
        "negative_flow": F.col("flow_m3h") < 0,
        "flow_out_of_range": F.col("flow_m3h") > 2000,
        "pressure_out_of_range": (F.col("pressure_bar") < 0) | (F.col("pressure_bar") > 25),
        "level_out_of_range": (F.col("level_m") < 0) | (F.col("level_m") > 8),
        "power_out_of_range": (F.col("power_kw") < 0) | (F.col("power_kw") > 2000),
    }


def telemetry_vendor_a(bronze: DataFrame) -> tuple[DataFrame, DataFrame]:
    """The logger clock is fixed UTC+0 (winter time all year), so wall clock == UTC.

    Reading it as Europe/Lisbon local time would shift every summer row by one hour.
    """
    df = bronze.select(
        "station_code",
        F.to_timestamp(F.concat_ws(" ", "Data", "Hora"), "dd/MM/yyyy HH:mm").alias("ts_utc"),
        pt_decimal("Caudal_m3h").alias("flow_m3h"),
        pt_decimal("Pressao_bar").alias("pressure_bar"),
        pt_decimal("Nivel_m").alias("level_m"),
        pt_decimal("Potencia_kW").alias("power_kw"),
        F.transform_values("pumps", lambda _, v: v.cast("int")).alias("pumps"),
        F.lit("A").alias("datalogger_vendor"), "_source_file",
    )
    # re-sent buffers after a communication failure: identical rows, keep one
    df = df.dropDuplicates(["station_code", "ts_utc"])
    return split_valid(df, telemetry_rules())


def telemetry_vendor_b(bronze: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Long tag/value pairs -> one row per station and timestamp. Flow L/s -> m3/h."""
    tagged = bronze.select(
        F.split("tag", r"\.").getItem(0).alias("station_code"),
        F.timestamp_millis("ts").alias("ts_utc"),
        F.concat_ws(".", F.split("tag", r"\.").getItem(1), F.split("tag", r"\.").getItem(2))
        .alias("signal"),
        "v", "q", "_source_file",
    )
    bad_quality = (tagged.filter(F.col("q") != GOOD_OPC)
                   .withColumn("_reject_reason", F.lit("bad_opc_quality")))
    good = tagged.filter(F.col("q") == GOOD_OPC)
    wide = (good.groupBy("station_code", "ts_utc")
            .agg(F.first(F.when(F.col("signal") == "FT01.PV", F.col("v") * 3.6), True)
                 .alias("flow_m3h"),
                 F.first(F.when(F.col("signal") == "PT01.PV", F.col("v")), True)
                 .alias("pressure_bar"),
                 F.first(F.when(F.col("signal") == "LT01.PV", F.col("v")), True).alias("level_m"),
                 F.first(F.when(F.col("signal") == "JT01.PV", F.col("v")), True)
                 .alias("power_kw"),
                 F.map_from_entries(F.collect_list(F.when(
                     F.col("signal").endswith(".RUN"),
                     F.struct(F.split("signal", r"\.").getItem(0), F.col("v").cast("int")))))
                 .alias("pumps"),
                 F.first("_source_file").alias("_source_file"))
            .withColumn("datalogger_vendor", F.lit("B")))
    valid, bad = split_valid(wide, telemetry_rules())
    bad_tags = bad_quality.select(
        "station_code", "ts_utc", F.col("signal").alias("signal"), F.col("v").alias("value"),
        "_source_file", "_reject_reason")
    return valid, bad.unionByName(
        bad_tags.select("station_code", "ts_utc", "_source_file", "_reject_reason"),
        allowMissingColumns=True)


def telemetry(a: DataFrame, b: DataFrame) -> DataFrame:
    cols = ["station_code", "ts_utc", "flow_m3h", "pressure_bar", "level_m", "power_kw",
            "pumps", "datalogger_vendor", "_source_file"]
    return a.select(cols).unionByName(b.select(cols))


def pump_status(telem: DataFrame) -> DataFrame:
    """Long table: one row per pump and 5-minute sample."""
    return (telem.select("station_code", "ts_utc", F.explode("pumps").alias("pump_code", "running"))
            .filter(F.col("running").isNotNull()))


# ---------------------------------------------------------------- grid meter ------------
def meter(bronze: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Local date + period number -> exact UTC interval start, also on DST days (92/100)."""
    df = bronze.select(
        F.col("CPE").alias("cpe"),
        F.to_date("Data").alias("local_date"),
        F.col("Periodo").cast("int").alias("period_index"),
        F.col("Hora").alias("local_end_time"),
        pt_decimal("Energia_Ativa_kWh").alias("active_kwh"),
        pt_decimal("Energia_Reativa_kvarh").alias("reactive_kvarh"),
        F.col("Tipo_Leitura").alias("reading_type"),
        "_source_file",
    ).withColumn(
        "interval_start_utc",
        local_day_start_utc(F.col("local_date"), TZ)
        + F.make_dt_interval(F.lit(0), F.lit(0), (F.col("period_index") - 1) * 15),
    )
    per_day = Window.partitionBy("cpe", "local_date")
    df = df.withColumn("periods_in_day", F.count("*").over(per_day))
    expected = (F.unix_timestamp(local_day_start_utc(F.date_add("local_date", 1), TZ))
                - F.unix_timestamp(local_day_start_utc(F.col("local_date"), TZ))) / 900
    df = df.withColumn("expected_periods", expected.cast("int"))
    rules = {
        "bad_period_index": (F.col("period_index") < 1)
        | (F.col("period_index") > F.col("expected_periods")),
        "incomplete_day": F.col("periods_in_day") != F.col("expected_periods"),
        "negative_energy": (F.col("active_kwh") < 0) | (F.col("reactive_kvarh") < 0),
        "unknown_reading_type": ~F.col("reading_type").isin("R", "E"),
    }
    df = df.dropDuplicates(["cpe", "interval_start_utc"])
    valid, bad = split_valid(df, rules)
    return valid.drop("periods_in_day", "expected_periods"), bad


# ---------------------------------------------------------------- invoices --------------
def invoices_alfa(bronze: DataFrame) -> tuple[DataFrame, DataFrame]:
    header = bronze.select(
        F.col("invoice_number"), F.lit("ALFA").alias("supplier_code"),
        F.col("delivery_point").alias("cpe"), F.col("contract_reference").alias("contract_id"),
        F.to_date("issue_date").alias("issue_date"),
        F.to_date("billing_period.from").alias("period_start"),
        F.to_date("billing_period.to").alias("period_end"),
        F.col("reading_type"), F.col("net_amount").cast("double").alias("net_amount"),
        F.col("vat.rate").cast("double").alias("vat_rate"),
        F.col("vat.amount").cast("double").alias("vat_amount"),
        F.col("total_amount").cast("double").alias("total_amount"), "_source_file")
    lines = bronze.select("invoice_number", F.posexplode("lines").alias("line_no", "l")).select(
        "invoice_number", (F.col("line_no") + 1).alias("line_no"),
        F.col("l.line_type").alias("line_type"), F.col("l.tariff_period").alias("tariff_period"),
        F.col("l.unit").alias("unit"), F.col("l.quantity").cast("double").alias("quantity"),
        F.col("l.unit_price").cast("double").alias("unit_price"),
        F.col("l.amount").cast("double").alias("amount"))
    return header, lines


def invoices_beta(bronze: DataFrame) -> tuple[DataFrame, DataFrame]:
    header = bronze.select(
        F.col("numeroFatura").alias("invoice_number"), F.lit("BETA").alias("supplier_code"),
        F.col("cpe"), F.col("contrato").alias("contract_id"),
        F.to_date("dataEmissao", "dd-MM-yyyy").alias("issue_date"),
        F.to_date("periodoInicio", "dd-MM-yyyy").alias("period_start"),
        F.to_date("periodoFim", "dd-MM-yyyy").alias("period_end"),
        F.when(F.col("tipoLeitura") == "ESTIMADA", "estimated").otherwise("real")
        .alias("reading_type"),
        pt_decimal("valorSemIva").alias("net_amount"),
        (F.regexp_replace("taxaIva", "%", "").cast("double") / 100).alias("vat_rate"),
        pt_decimal("valorIva").alias("vat_amount"),
        pt_decimal("valorTotal").alias("total_amount"), "_source_file")
    lines = bronze.select(F.col("numeroFatura").alias("invoice_number"),
                          F.posexplode("linhas").alias("line_no", "l")).select(
        "invoice_number", (F.col("line_no") + 1).alias("line_no"),
        _map_expr(LINE_TYPES, "l.tipo").alias("line_type"),
        _map_expr(PERIOD_CODES, "l.periodoHorario").alias("tariff_period"),
        F.col("l.unidade").alias("unit"), pt_decimal("l.quantidade").alias("quantity"),
        pt_decimal("l.precoUnitario").alias("unit_price"), pt_decimal("l.valor").alias("amount"))
    return header, lines


def invoice_validation(header: DataFrame, lines: DataFrame
                       ) -> tuple[DataFrame, DataFrame, DataFrame]:
    """Structural checks only (can we trust the parse?). Business checks happen in dbt."""
    rules = {
        "missing_invoice_number": F.col("invoice_number").isNull(),
        "missing_period": F.col("period_start").isNull() | F.col("period_end").isNull(),
        "period_end_before_start": F.col("period_end") < F.col("period_start"),
        "unparsed_amount": F.col("total_amount").isNull(),
    }
    valid_h, bad_h = split_valid(header.dropDuplicates(["invoice_number"]), rules)
    valid_l = lines.join(valid_h.select("invoice_number"), "invoice_number", "left_semi")
    return valid_h, valid_l, bad_h


# ---------------------------------------------------------------- reference -------------
def market_prices(bronze: DataFrame) -> DataFrame:
    """OMIE periods are in the Iberian market's clock (CET/CEST). Hourly days (<= 25 periods,
    before 2025-10-01) are spread over four quarter hours so the grain is always 15 minutes."""
    day = F.make_date("year", "month", "day")
    w = Window.partitionBy(day)
    df = (bronze.withColumn("market_date", day)
          .withColumn("periods_in_day", F.max("period").over(w))
          .withColumn("minutes", F.when(F.col("periods_in_day") <= 25, 60).otherwise(15))
          .withColumn("start_utc", local_day_start_utc(F.col("market_date"), "Europe/Madrid")
                      + F.make_dt_interval(F.lit(0), F.lit(0),
                                           (F.col("period") - 1) * F.col("minutes")))
          .withColumn("q", F.explode(F.expr("sequence(0, cast(minutes / 15 as int) - 1)"))))
    return df.select(
        (F.col("start_utc") + F.make_dt_interval(F.lit(0), F.lit(0), F.col("q") * 15))
        .alias("interval_start_utc"),
        "market_date", F.col("price_pt_eur_mwh"),
        F.col("minutes").alias("source_resolution_min"), "_source_file",
    ).dropDuplicates(["interval_start_utc"])


def weather(bronze: DataFrame) -> DataFrame:
    return (bronze.select("station_code",
                          F.to_timestamp("time_utc", "yyyy-MM-dd'T'HH:mm").alias("ts_utc"),
                          "temperature_c", "precipitation_mm", "relative_humidity_pct")
            .dropDuplicates(["station_code", "ts_utc"]))


def holidays(bronze: DataFrame) -> DataFrame:
    return bronze.select(F.to_date("date").alias("holiday_date"),
                         F.col("localName").alias("holiday_name_pt"),
                         F.col("name").alias("holiday_name_en"),
                         F.col("global").alias("is_national"))
