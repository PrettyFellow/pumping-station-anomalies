"""Build reports/anomaly_report.md (+ PNG figures) from the warehouse.

Static images, so: one light mode, axis and direct labels instead of a table view,
thin 2px lines, ground-truth windows as a neutral band, detections as a coloured band.
"""
from __future__ import annotations

import logging

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from pumpwatch.config import Config  # noqa: E402

log = logging.getLogger(__name__)

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9c9c9c"
TEXT, TEXT2 = "#191919", "#666666"
plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": "#cccccc", "axes.labelcolor": TEXT2,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": "#eeeeee",
    "grid.linewidth": 0.8, "figure.dpi": 100, "savefig.dpi": 200,
    "savefig.bbox": "tight", "axes.titlesize": 11, "axes.titleweight": "bold",
})


def _q(con, sql: str) -> pd.DataFrame:
    return con.sql(sql).df()


def _indicator(con, out, name, station, sql, ylabel, title, anomaly_types, pump=None):
    df = _q(con, sql)
    df["local_date"] = pd.to_datetime(df["local_date"])
    gt = _q(con, f"""select start_date, end_date from staging.stg_gt_incidents
                     where station_code = '{station}'
                       and anomaly_type in ({",".join(f"'{a}'" for a in anomaly_types)})""")
    ev = _q(con, f"""select e.start_date, e.end_date from anomaly.fct_anomaly_event e
                     join core.dim_station s using (station_key)
                     where s.station_code = '{station}'
                       and e.anomaly_type_key in ({",".join(f"'{a}'" for a in anomaly_types)})""")
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for r in gt.itertuples():
        ax.axvspan(pd.Timestamp(r.start_date), pd.Timestamp(r.end_date) + pd.Timedelta(days=1),
                   color=GRAY, alpha=0.18, lw=0)
    for r in ev.itertuples():
        ax.axvspan(pd.Timestamp(r.start_date), pd.Timestamp(r.end_date) + pd.Timedelta(days=1),
                   ymin=0, ymax=0.05, color=ORANGE, lw=0)
    ax.plot(df["local_date"], df["value"], color=BLUE, lw=1.0, alpha=0.45)
    ax.plot(df["local_date"], df["value"].rolling(7, min_periods=1).median(), color=BLUE, lw=2)
    lo, hi = df["value"].quantile([0.005, 0.995])
    pad = (hi - lo) * 0.15 or 0.01
    ax.set_ylim(lo - pad, hi + pad)          # a few gap days must not flatten the story
    ax.set_title(title, loc="left", color=TEXT)
    ax.set_ylabel(ylabel)
    handles = [plt.Rectangle((0, 0), 1, 1, color=GRAY, alpha=0.3),
               plt.Rectangle((0, 0), 1, 1, color=ORANGE),
               plt.Line2D([0], [0], color=BLUE, lw=2)]
    ax.legend(handles, ["injected incident (ground truth)", "detected event",
                        "daily value, 7-day median"], loc="upper left", frameon=False,
              fontsize=8, ncols=3, bbox_to_anchor=(0, -0.12))
    path = out / f"{name}.png"
    fig.savefig(path)
    plt.close(fig)
    return path.name


def build_report(cfg: Config) -> str:
    out = cfg.paths.reports
    figs = out / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(cfg.paths.warehouse), read_only=True)
    try:
        daily = """select local_date, {col} as value from core.fct_station_daily f
                   join core.dim_station s using (station_key) where s.station_code = '{st}'
                   order by 1"""
        pump = """select local_date, alone_specific_energy_kwh_m3 as value
                  from core.fct_pump_daily f join core.dim_pump p using (pump_key)
                  where p.pump_id = '{pid}' and alone_hours >= 1 order by 1"""
        f = {
            "degradation": _indicator(
                con, figs, "pump_degradation_EE05_B2", "EE05", pump.format(pid="EE05-B2"),
                "kWh per m3", "EE05 pump B2: energy per m3 when it runs alone (impeller wear)",
                ["pump_degradation"]),
            "leak": _indicator(
                con, figs, "leak_EE01", "EE01",
                daily.format(col="avg_night_demand_m3h / (demand_m3 / 24)", st="EE01"),
                "night / daily mean demand", "EE01: night consumption ratio (leak in the network)",
                ["leak"]),
            "leak_missed": _indicator(
                con, figs, "leak_EE04_missed", "EE04",
                daily.format(col="avg_night_demand_m3h / (demand_m3 / 24)", st="EE04"),
                "night / daily mean demand",
                "EE04: the leak that was NOT detected (started 6 weeks into the data)", ["leak"]),
            "schedule": _indicator(
                con, figs, "scheduling_fault_EE02", "EE02",
                daily.format(col="avoidable_ponta_share", st="EE02"),
                "share of daily kWh", "EE02: energy pumped in ponta while the tank was not low",
                ["scheduling_fault"]),
            "capacitor": _indicator(
                con, figs, "capacitor_EE03", "EE03", daily.format(col="grid_tan_phi", st="EE03"),
                "kvarh / kWh (tan phi)", "EE03: reactive energy on the utility meter",
                ["capacitor_bank_failure"]),
            "scaling": _indicator(
                con, figs, "logger_vs_meter_EE04", "EE04",
                daily.format(col="logger_to_grid_ratio", st="EE04"), "logger kWh / meter kWh",
                "EE04: datalogger energy vs utility meter (wrong CT ratio after maintenance)",
                ["power_meter_scaling"]),
        }
        score = _q(con, """select anomaly_type, domain, injected, found, events_raised,
                                  events_true, avg_delay_days, iforest_found
                           from anomaly.mart_detection_scorecard order by domain desc, anomaly_type""")
        iso = _q(con, "select * from anomaly.mart_iforest_precision")
        findings = _q(con, """select station_code, finding_type, invoice_number,
                                     cast(period_start as string) || ' to ' || cast(period_end as string) as period,
                                     detail, round(amount_at_stake_eur, 2) as eur
                              from analytics.mart_billing_findings order by station_code, period_start""")
        events = _q(con, """select s.station_code, coalesce(p.pump_code, '') as pump,
                                   e.anomaly_type_key as anomaly_type, cast(e.start_date as string) as start_date,
                                   cast(e.end_date as string) as end_date,
                                   e.detection_delay_days as delay, e.evidence, e.is_true_positive as tp
                            from anomaly.fct_anomaly_event e
                            join core.dim_station s using (station_key)
                            left join core.dim_pump p using (pump_key)
                            where e.detection_source = 'operational_rules'
                            order by 1, 4""")
        tariff = _q(con, """select s.station_code, round(sum(t.energy_cost_eur)) as energy_cost_eur,
                                   round(sum(t.ponta_kwh) / sum(t.grid_kwh) * 100, 1) as ponta_pct,
                                   round(sum(t.shift_saving_eur)) as shift_saving_eur,
                                   round(sum(t.energy_cost_eur) / sum(t.volume_pumped_m3), 4) as eur_per_m3
                            from analytics.mart_tariff_optimization t
                            join core.dim_station s using (station_key) group by 1 order by 1""")
        totals = _q(con, """select count(*) as invoices, round(sum(total_amount)) as invoiced_eur
                            from core.fct_invoice""").iloc[0]
        stake = findings["eur"].clip(lower=0).sum()
    finally:
        con.close()

    def md(df: pd.DataFrame) -> str:
        return df.to_markdown(index=False)

    ops = score[score["domain"] != "billing"]
    bill = score[score["domain"] == "billing"]
    text = f"""# Pumping station anomaly report, 2025

> Operational data (datalogger, utility meter, invoices, contracts) is **synthetic** with known
> injected problems, so detection can be scored. OMIE prices, weather and holidays are **real**.
> Regenerate with `pumpwatch report`.

## Headline

* **Billing audit:** {int(bill['found'].sum())} of {int(bill['injected'].sum())} injected invoice
  errors found, {int(bill['events_raised'].sum() - bill['events_true'].sum())} false alarms,
  over {int(totals.invoices)} invoices worth EUR {totals.invoiced_eur:,.0f}.
  Money at stake (overbilled, plus one month never invoiced): **EUR {stake:,.0f}**.
* **Operations:** {int(ops['found'].sum())} of {int(ops['injected'].sum())} injected incidents
  found, {int(ops['events_raised'].sum() - ops['events_true'].sum())} false alarms.
* **Unsupervised check:** the Isolation Forest flagged {int(iso.flagged_days[0])} station-days,
  {iso.day_precision[0]:.0%} of them inside an injected incident, and touched
  {int(ops['iforest_found'].sum())} of {int(ops['injected'].sum())} incidents, without naming them.

## Detection scorecard

{md(score)}

`avg_delay_days` = days from the start of the injected incident to the start of the event
(negative = flagged a day early because the indicator is smoothed). Slow drifts are found
late by design: a 20% efficiency loss reached over 3 months is only clear once it exceeds
the day-to-day noise.

## Operational events

{md(events)}

![]({'figures/' + f['degradation']})

Pump wear is only visible per pump: the station's overall kWh/m3 moves with the mix of one
and two pumps running. Using intervals where the pump runs **alone** isolates it, and a
falling head separates real wear from a flow meter reading low (which raises kWh/m3 of
**every** pump at once with normal pressure, see EE02 in the table).

![]({'figures/' + f['leak']})

Night consumption comes from a tank mass balance (pumped volume minus the change in stored
volume), divided by the day's mean so a hot week does not look like a leak.

![]({'figures/' + f['leak_missed']})

**Missed:** this leak began on 10 February, 40 days into the data, while the baseline was
still forming; it also added only about 10% to the night/day ratio. Both are real limits:
a detector needs history, and small leaks hide in demand noise.

![]({'figures/' + f['schedule']})

![]({'figures/' + f['capacitor']})

The capacitor failure also shows up on the invoices as reactive energy charges: the same
fault seen from operations and from billing.

![]({'figures/' + f['scaling']})

## Billing findings

{md(findings)}

## Energy cost and tariff periods

{md(tariff)}

`shift_saving_eur` is an upper bound: what ponta energy would have cost at each station's
average vazio price, if the tank could always absorb the shift.
"""
    path = out / "anomaly_report.md"
    path.write_text(text, encoding="utf-8")
    log.info("report written to %s", path)
    return str(path)
