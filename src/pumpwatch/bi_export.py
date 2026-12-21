"""Export the star schema to Parquet files that Power BI reads (powerbi/data/).

Power BI Desktop has no built-in DuckDB connector, but it reads Parquet natively, so each
gold table is written as one Parquet file. Dimensions get business-friendly column names
(they are what report users click on); fact columns keep their snake_case names and are
hidden in the semantic model behind DAX measures.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import duckdb

from pumpwatch.config import REPO_ROOT, Config

log = logging.getLogger(__name__)

BI_DIR = Path(os.environ.get("PUMPWATCH_BI_DIR", REPO_ROOT / "powerbi" / "data"))

EXPORTS: dict[str, str] = {
    # ---------------------------------------------------------------- dimensions
    "dim_date": """
        select date_key as "DateKey", date_day as "Date", year::int as "Year",
               'Q' || quarter as "Quarter", month::int as "Month number",
               strftime(date_day, '%b') as "Month", strftime(date_day, '%Y-%m') as "Year-month",
               iso_week::int as "ISO week", isodow(date_day)::int as "Weekday number",
               strftime(date_day, '%a') as "Weekday", is_weekend as "Weekend",
               is_holiday as "Holiday", holiday_name as "Holiday name",
               case when is_weekend or is_holiday then 'Weekend or holiday' else 'Working day' end
                   as "Day type",
               climate_season as "Season"
        from core.dim_date""",
    "dim_time_of_day": """
        select time_key as "TimeKey", hour_of_day as "Hour", hhmm as "Time",
               day_part as "Day part", is_night_window as "Night window"
        from core.dim_time_of_day""",
    "dim_tariff_period": """
        select tariff_period_key as "TariffPeriodKey", tariff_period_name_pt as "Tariff period",
               tariff_period_name_en as "Tariff period (EN)", price_rank as "Price rank",
               is_outside_vazio as "Outside vazio"
        from core.dim_tariff_period""",
    "dim_station": """
        select station_key as "StationKey", station_code as "Station",
               station_name as "Station name", municipality as "Municipality",
               latitude as "Latitude", longitude as "Longitude",
               datalogger_vendor as "Datalogger vendor", installed_pumps::int as "Installed pumps",
               installed_motor_kw as "Installed motor kW", static_head_m as "Static head m",
               tank_area_m2 as "Tank area m2", cpe as "CPE"
        from core.dim_station""",
    "dim_pump": """
        select pump_key as "PumpKey", pump_id as "Pump", station_code as "Pump station",
               pump_code as "Pump code", role_default as "Default role",
               rated_flow_m3h as "Rated flow m3/h", rated_head_m as "Rated head m",
               rated_efficiency as "Rated efficiency", motor_kw as "Motor kW",
               rated_specific_energy_kwh_m3 as "Rated kWh/m3"
        from core.dim_pump""",
    "dim_contract": """
        select contract_key as "ContractKey", contract_id as "Contract",
               station_code as "Contract station", supplier_name as "Contract supplier",
               pricing as "Pricing", contracted_power_kw as "Contracted power kW",
               valid_from as "Valid from", valid_to as "Valid to", is_current as "Current version",
               version::int as "Version"
        from core.dim_contract""",
    "dim_supplier": """
        select supplier_key as "SupplierKey", supplier_name as "Supplier"
        from core.dim_supplier""",
    "dim_anomaly_type": """
        select anomaly_type_key as "AnomalyTypeKey", anomaly_type_name as "Anomaly type",
               domain as "Domain", detection_method as "Detection method",
               recommended_action as "Recommended action"
        from core.dim_anomaly_type""",
    # --------------------------------------------------------------------- facts
    "fct_station_15min": """
        select station_key, date_key, time_key, tariff_period_key, contract_key,
               interval_start_local, volume_pumped_m3, demand_m3, logger_kwh, grid_kwh,
               grid_kvarh, meter_is_estimated, avg_level_m, avg_pressure_bar,
               pump_run_minutes::double as pump_run_minutes, omie_price_eur_mwh,
               energy_price_eur_kwh, energy_cost_eur, temperature_c
        from core.fct_station_15min""",
    "fct_station_daily": """
        select station_key, date_key, volume_pumped_m3, demand_m3, logger_kwh, grid_kwh,
               grid_kvarh, specific_energy_kwh_m3, grid_tan_phi, logger_to_grid_ratio,
               ponta_share, avoidable_ponta_share, avg_night_demand_m3h, pump_run_hours,
               avg_pressure_bar, min_level_m, energy_cost_eur, avg_omie_price_eur_mwh,
               avg_temperature_c, logger_completeness
        from core.fct_station_daily""",
    "fct_pump_daily": """
        select pump_key, station_key, date_key, run_hours, starts, alone_hours,
               alone_volume_m3, alone_kwh, alone_specific_energy_kwh_m3, alone_avg_pressure_bar
        from core.fct_pump_daily""",
    "fct_invoice": """
        select invoice_number as "Invoice", station_key, contract_key, supplier_key,
               period_start_date_key as date_key, period_start as "Period start",
               period_end as "Period end", reading_type as "Reading type",
               net_amount, vat_amount, total_amount
        from core.fct_invoice""",
    "fct_invoice_line": """
        select invoice_number as "Invoice", line_no, station_key, contract_key, supplier_key,
               period_start_date_key as date_key, tariff_period_key, line_type as "Line type",
               unit as "Unit", quantity, unit_price, amount
        from core.fct_invoice_line""",
    "fct_invoice_reconciliation": """
        select invoice_number as "Invoice", station_key, supplier_key,
               cast(strftime(period_start, '%Y%m%d') as int) as date_key, tariff_period_key,
               reading_type as "Reading type", invoiced_kwh, metered_kwh, kwh_difference,
               invoiced_unit_price, expected_unit_price, invoiced_energy_eur, expected_energy_eur
        from analytics.mart_invoice_reconciliation""",
    "fct_billing_finding": """
        select coalesce(invoice_number, '(not invoiced)') as "Invoice", station_key,
               cast(strftime(period_start, '%Y%m%d') as int) as date_key,
               finding_type as anomaly_type_key, period_start as "Period start",
               period_end as "Period end", detail as "Detail", amount_at_stake_eur
        from analytics.mart_billing_findings""",
    "fct_anomaly_event": """
        select anomaly_event_key, station_key, pump_key, anomaly_type_key,
               start_date_key as date_key, start_date as "Start date", end_date as "End date",
               duration_days::int as duration_days,
               case detection_source when 'billing_audit' then 'Billing audit (SQL rules)'
                    else 'Operational rules (Python)' end as "Detection source",
               detector as "Detector", invoice_number as "Invoice", evidence as "Evidence",
               amount_at_stake_eur, is_true_positive::int as is_true_positive,
               detection_delay_days::int as detection_delay_days
        from anomaly.fct_anomaly_event""",
    "fct_daily_anomaly_score": """
        select station_key, date_key, leak_z, ponta_z, tanphi_z, logger_grid_z, max_pump_se_z,
               iforest_score, iforest_flag::int as iforest_flag,
               iforest_top_feature as "IForest top feature"
        from anomaly.fct_daily_anomaly_score""",
    "fct_detection_scorecard": """
        select anomaly_type as anomaly_type_key, domain as "Scorecard domain",
               injected::int as injected, found::int as found,
               events_raised::int as events_raised, events_true::int as events_true,
               avg_delay_days, iforest_found::int as iforest_found
        from anomaly.mart_detection_scorecard""",
}


def export_bi(cfg: Config, out_dir: Path = BI_DIR) -> dict[str, int]:
    """Write one Parquet file per table; returns row counts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(cfg.paths.warehouse), read_only=True)
    counts: dict[str, int] = {}
    try:
        for name, sql in EXPORTS.items():
            target = out_dir / f"{name}.parquet"
            tmp = target.with_suffix(".parquet.tmp")
            con.execute(f"copy ({sql}) to '{tmp.as_posix()}' (format parquet, compression zstd)")
            tmp.replace(target)
            counts[name] = con.execute(f"select count(*) from read_parquet('{target.as_posix()}')").fetchall()[0][0]
            log.info("bi export %s: %s rows", name, counts[name])
    finally:
        con.close()
    return counts
