"""Dagster: the whole pipeline as software-defined assets.

    dagster dev -m orchestration.definitions      (UI on localhost:3000)

public_sources ─┐
synthetic_ops ──┴> bronze -> silver -> dbt core (star schema, billing audit)
                                     -> operational_detections (Python)
                                     -> dbt anomaly (events, scorecard) -> anomaly_report
                                                                        -> powerbi_extract
"""
import os

from dagster import (
    AssetExecutionContext,
    AssetKey,
    AssetSpec,
    Definitions,
    MaterializeResult,
    ScheduleDefinition,
    asset,
    define_asset_job,
    multi_asset,
)
from dagster_dbt import DbtCliResource, DbtProject, dbt_assets, get_asset_key_for_model

from pumpwatch.config import REPO_ROOT, load_config

CFG = load_config()
os.environ.setdefault("PUMPWATCH_DATA_DIR", str(CFG.paths.root))  # read by dbt profiles.yml

DBT = DbtProject(project_dir=REPO_ROOT / "dbt", profiles_dir=REPO_ROOT / "dbt")
DBT.prepare_if_dev()


@asset(group_name="extract", description="OMIE prices, Open-Meteo weather, PT holidays (real).")
def public_sources() -> MaterializeResult:
    from pumpwatch.ingest.sources import ingest_all
    return MaterializeResult(metadata=ingest_all(CFG))


@asset(group_name="extract", deps=[public_sources],
       description="SYNTHETIC datalogger, meter, invoices, contracts + ground truth.")
def synthetic_operations() -> MaterializeResult:
    from pumpwatch.synthetic.generate import generate
    return MaterializeResult(metadata=generate(CFG))


@asset(group_name="lakehouse", deps=[synthetic_operations, public_sources])
def bronze() -> MaterializeResult:
    from pumpwatch.spark.jobs import run_bronze
    from pumpwatch.spark.session import get_spark
    return MaterializeResult(metadata=run_bronze(get_spark(), CFG))


SILVER_TABLES = ["telemetry_5min", "pump_status_5min", "meter_15min", "invoice_header",
                 "invoice_line", "market_price_15min", "weather_hourly", "holidays", "stations",
                 "pumps", "contracts", "gt_incidents", "gt_billing_errors"]


@multi_asset(group_name="lakehouse",
             specs=[AssetSpec(AssetKey(["silver", t]), deps=[bronze]) for t in SILVER_TABLES])
def silver():
    """Conformed silver tables (+ quarantine). Keys match dbt's source('silver', ...)."""
    from pumpwatch.spark.jobs import run_silver
    from pumpwatch.spark.session import get_spark
    stats = run_silver(get_spark(), CFG)
    for t in SILVER_TABLES:
        yield MaterializeResult(asset_key=AssetKey(["silver", t]),
                                metadata={"rows": stats.get(t, 0)})


@dbt_assets(manifest=DBT.manifest_path, select="tag:core", name="dbt_core")
def dbt_core(context: AssetExecutionContext, dbt: DbtCliResource):
    """Staging, star schema, billing audit. Each source.silver.* is produced by `silver`."""
    yield from dbt.cli(["build"], context=context).stream()


@multi_asset(
    group_name="detection",
    specs=[AssetSpec(AssetKey(["detections", t]),
                     deps=[get_asset_key_for_model([dbt_core], "fct_station_daily"),
                           get_asset_key_for_model([dbt_core], "fct_pump_daily")])
           for t in ("operational_events", "daily_scores")],
)
def operational_detections():
    """Rule detectors + Isolation Forest on the daily facts (keys = dbt source('detections'))."""
    from pumpwatch.detect.run import run_detection
    stats = run_detection(CFG)
    yield MaterializeResult(asset_key=AssetKey(["detections", "operational_events"]),
                            metadata={"events": stats["events"]})
    yield MaterializeResult(asset_key=AssetKey(["detections", "daily_scores"]),
                            metadata={"scored_days": stats["scored_days"]})


@dbt_assets(manifest=DBT.manifest_path, select="tag:anomaly", name="dbt_anomaly")
def dbt_anomaly(context: AssetExecutionContext, dbt: DbtCliResource):
    """Anomaly events matched to ground truth, detection scorecard."""
    yield from dbt.cli(["build"], context=context).stream()


@asset(group_name="analysis",
       deps=[get_asset_key_for_model([dbt_anomaly], "mart_detection_scorecard")],
       description="reports/anomaly_report.md with figures.")
def anomaly_report() -> MaterializeResult:
    from pumpwatch.report import build_report
    return MaterializeResult(metadata={"path": build_report(CFG)})


@asset(group_name="analysis",
       deps=[get_asset_key_for_model([dbt_anomaly], "mart_detection_scorecard")],
       description="Parquet files in powerbi/data read by the Power BI report.")
def powerbi_extract() -> MaterializeResult:
    from pumpwatch.bi_export import export_bi
    counts = export_bi(CFG)
    return MaterializeResult(metadata={"tables": len(counts), "rows": sum(counts.values())})


everything = define_asset_job("full_pipeline", selection="*")

defs = Definitions(
    assets=[public_sources, synthetic_operations, bronze, silver, dbt_core,
            operational_detections, dbt_anomaly, anomaly_report, powerbi_extract],
    jobs=[everything],
    # invoices arrive monthly: run on the 10th, after suppliers have issued them
    schedules=[ScheduleDefinition(job=everything, cron_schedule="0 6 10 * *",
                                  execution_timezone="Europe/Lisbon")],
    resources={"dbt": DbtCliResource(project_dir=DBT)},
)
