"""Spark transform tests (need Java; run in the Docker image or CI)."""
import shutil
from datetime import date

import pytest

pytest.importorskip("pyspark")
if shutil.which("java") is None:
    pytest.skip("Java not installed", allow_module_level=True)

from pumpwatch.spark.session import get_spark  # noqa: E402
from pumpwatch.transforms import silver as S  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    return get_spark("pumpwatch-tests")


def test_meter_dst_day_has_100_quarter_hours_in_utc(spark):
    rows = [("PT01", "2025-10-26", str(i), "00:00", "1,000", "0,100", "R", "f")
            for i in range(1, 101)]
    df = spark.createDataFrame(rows, ["CPE", "Data", "Periodo", "Hora", "Energia_Ativa_kWh",
                                      "Energia_Reativa_kvarh", "Tipo_Leitura", "_source_file"])
    ok, bad = S.meter(df)
    assert bad.count() == 0
    r = ok.agg({"interval_start_utc": "min"}).collect()[0][0]
    assert str(r).startswith("2025-10-25 23:00")      # local midnight in summer time = 23:00 UTC


def test_meter_incomplete_day_is_quarantined(spark):
    rows = [("PT01", "2025-06-01", str(i), "00:00", "1,0", "0,1", "R", "f") for i in range(1, 90)]
    df = spark.createDataFrame(rows, ["CPE", "Data", "Periodo", "Hora", "Energia_Ativa_kWh",
                                      "Energia_Reativa_kvarh", "Tipo_Leitura", "_source_file"])
    ok, bad = S.meter(df)
    assert ok.count() == 0
    assert {r[0] for r in bad.select("_reject_reason").collect()} == {"incomplete_day"}


def test_vendor_a_dedupes_resent_rows_and_reads_utc_clock(spark):
    row = ("EE01", "01/07/2025", "10:00", "100,5", "6,1", "3,2", "50,0", {"B1": "1"}, "f")
    df = spark.createDataFrame([row, row], ["station_code", "Data", "Hora", "Caudal_m3h",
                                            "Pressao_bar", "Nivel_m", "Potencia_kW", "pumps",
                                            "_source_file"])
    ok, _ = S.telemetry_vendor_a(df)
    rows = ok.collect()
    assert len(rows) == 1
    assert rows[0]["flow_m3h"] == 100.5
    assert rows[0]["ts_utc"].hour == 10              # logger clock is UTC+0, not Lisbon time
    assert rows[0]["ts_utc"].date() == date(2025, 7, 1)
