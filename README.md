# Integração de Dados de Faturação Energética e de Dataloggers para Deteção de Erros e Anomalias Operacionais em Estações Elevatórias de Abastecimento de Água

**Energy billing + datalogger integration to detect billing errors and operational anomalies in
water supply pumping stations.**

A water utility pays for electricity at dozens of pumping stations. Three systems describe the
same kilowatt-hours and never talk to each other: the **datalogger / SCADA** (flow, pressure,
tank level, pump power, every 5 minutes), the **utility meter** (15-minute load curve from the
grid operator) and the **supplier's invoices** (monthly, per tariff period). This project joins
them in one star schema and uses each to check the others:

* **Billing audit:** re-bill every invoice from the meter curve, the contract valid at the time
  and the real OMIE market price, and flag what does not match.
* **Operational anomalies:** pump wear, leaks, pumping in peak hours, failed capacitor banks,
  pumps out of service, and sensors that lie.

Everything runs on free tools, on a laptop with Docker, and is written to run on
**Databricks Free Edition**.

```mermaid
flowchart LR
    R[Real: OMIE prices,<br/>weather, holidays] --> L[(landing)]
    S[Synthetic: datalogger x2 formats,<br/>meter, invoices x2 formats,<br/>contracts + ground truth] --> L
    L -->|PySpark| B[(bronze)] -->|PySpark| SV[(silver + quarantine)]
    SV -->|dbt| STAR[star schema<br/>+ billing audit SQL]
    STAR -->|Python| D[detectors +<br/>Isolation Forest]
    D -->|dbt| E[anomaly events<br/>+ scorecard] --> REP[report]
    E -->|Parquet| PBI[Power BI report]
    DG{{Dagster}} -.-> L & B & SV & STAR & D & REP & PBI
```

## Results (2025, 6 stations)

Detection is scored against problems injected on purpose (see [docs/DATA.md](docs/DATA.md)).

| | Injected | Found | False alarms |
|---|---:|---:|---:|
| Invoice errors (9 types, 72 invoices, EUR 357k) | 13 | **13** | 0 |
| Operational incidents (8 types) | 11 | **10** | 0 |
| Isolation Forest alone (unsupervised, no labels) | 11 | touched 7 | 15% of flagged days outside incidents |

* EUR 12k of money at stake found in the invoices: a duplicated invoice, a supplier that kept
  billing 250 kW after the contract went down to 200 kW, energy billed 10% above the meter,
  prices above contract, a month never invoiced.
* The one miss is a leak that started 40 days into the data, before the baseline had formed, and
  only added ~10% to night consumption: a real limit, shown in the report rather than tuned away.
* Slow drifts (pump wear, a flow meter drifting) are found 2–3 weeks after they start, once they
  rise above day-to-day noise.

Full report with charts: **[reports/anomaly_report.md](reports/anomaly_report.md)**.

![EE05 pump wear](reports/figures/pump_degradation_EE05_B2.png)

## What it demonstrates

| Skill | Where |
|---|---|
| **Python ETL**: retries with backoff, atomic writes, idempotent re-runs, a manifest with checksums | `src/pumpwatch/ingest/` |
| **PySpark**: two datalogger dialects (wide CSV with decimal commas vs long JSON tags with OPC quality), pivot, map columns, dedup of re-sent buffers, DST-exact meter timestamps, nested invoice JSON in two languages, OMIE hourly→15-min explode, rule-based quarantine with reasons | `src/pumpwatch/transforms/` |
| **Data modelling**: Kimball star schema, two business processes on conformed dimensions, **SCD type 2** contracts used as-of in facts, degenerate dimension, a 15-minute spine so gaps are visible | `dbt/models/marts/core/` |
| **SQL**: window functions (`lead`, `lag`, `last_value ignore nulls`), mass balance, as-of joins, a full independent re-billing, 9 audit rules, cross-database macros (`adapter.dispatch`) | `dbt/models/` |
| **Data quality**: 97 dbt tests incl. custom generic tests (SCD2 overlap, ranges, composite keys) and reconciliation tests (no kWh lost between layers, every day fully tariff-classified) | `dbt/tests/`, `_core.yml` |
| **Analysis / anomaly detection**: physics-informed indicators, robust baselines that never learn from flagged days, Isolation Forest second opinion, **evaluation with precision, recall and delay** | `src/pumpwatch/detect/`, `anomaly.mart_detection_scorecard` |
| **BI**: Power BI project (PBIP) on the same star schema: TMDL semantic model with 18 tables, 33 relationships and 48 DAX measures, 4 report pages (overview, billing audit, operations, tariffs). Plain text, reviewable in git | `powerbi/` |
| **Orchestration**: Dagster assets with dbt lineage, Spark → dbt → Python → dbt in one graph, a monthly schedule | `orchestration/definitions.py` |
| **Databricks**: Unity Catalog volume + Delta tables via one switch, Asset Bundle job on serverless, dbt target | `databricks/`, `databricks.yml` |
| **Engineering**: Docker, unit tests (incl. Spark), ruff, CI running the whole pipeline | `Dockerfile`, `tests/`, `.github/` |

## Quick start

```bash
docker compose build                                  # once
docker compose run --rm app make all                  # download, simulate, run everything (~5 min)
docker compose up dagster dbt-docs                    # localhost:3000 (Dagster), :8080 (dbt docs)
```

Steps one by one: `pumpwatch ingest | generate | bronze | silver | dbt-core | detect | dbt-anomaly | report | export-bi`.

**Power BI:** open `powerbi/PumpWatch.pbip` in Power BI Desktop (free, Windows) and click
*Refresh*. The extract is committed, so this works without running the pipeline. Setup and
model details: [powerbi/README.md](powerbi/README.md).
Another period: `pumpwatch all --start 2025-01-01 --end 2025-06-30` (after `ingest` and `generate`
with the same dates). The container is capped at 3 GB of memory (`PUMPWATCH_MEM_LIMIT`).

## Data

* **Real:** OMIE day-ahead prices for Portugal (hourly, then 15-minute from October 2025),
  Open-Meteo hourly weather at each station, Portuguese public holidays, the ERSE weekly tariff cycle.
* **Synthetic, clearly labelled:** a fictional utility with 6 stations in Alentejo towns. A
  physics simulator (pump curves, system curve, tank mass balance, a tariff-aware PLC) produces
  the datalogger and meter data; invoices are computed from them as Portuguese MT supplies are
  billed. Problems are injected with ground truth so detection can be scored.

Why synthetic: no public dataset links a utility's station telemetry to its energy invoices, and
real invoices are confidential. Details in [docs/DATA.md](docs/DATA.md).

## Design decisions, and why

* **Same stack as the NYC project (PySpark, dbt + DuckDB, Dagster, Docker, Databricks),** because
  it fits: Spark earns its place on the messy multi-format parsing and the ~2.3M raw logger
  records, and is what runs on Databricks; DuckDB is the right warehouse at this size on a laptop.
* **Added scikit-learn** for the Isolation Forest, and kept the main detectors **rule-based**: an
  operations engineer has to trust and act on an alert, and "specific energy of pump B2 is 17%
  above its own baseline while its head falls" is actionable; an anomaly score alone is not.
* **Two analysis outputs for two audiences:** a markdown report with static figures (versioned,
  renders on GitHub) explains the method; a Power BI report on the same star schema is what an
  energy or operations manager would actually filter and drill into.
* **Power BI as a project (PBIP), fed by Parquet:** the model and report are text files in git,
  not a binary .pbix. Power BI has no DuckDB connector, so the gold tables are exported to
  Parquet, which it reads natively (on Databricks it would connect to the SQL warehouse instead).
* **Detectors scored against ground truth,** because "it found some anomalies" proves nothing.
* **Each indicator removes a known confounder:** pump energy per m³ is measured only when the
  pump runs alone (the 1-vs-2-pumps mix would hide wear); night consumption is divided by the
  day's mean (heat is not a leak); ponta energy counts only when the tank was not low (a leak that
  empties the tank forces legitimate ponta pumping); the logger/meter ratio uses only complete
  intervals with pumps running (gaps and auxiliary loads are not calibration errors).
* **Baselines skip the last two weeks and never learn from flagged days,** so a slow drift or a
  six-week incident does not become the new normal.

## Limits (read before trusting the numbers)

* Thresholds were tuned on the same synthetic year they are scored on, so the scorecard is
  optimistic. A second, differently seeded year would be the honest test.
* The simulator is simpler than reality: one demand zone per station, no valves, no variable
  speed drives, perfect pump status signals.
* Billing rules find the errors I know to look for; the Isolation Forest is there for the rest.
* The Databricks path is written but not yet run against a workspace ([docs/DATABRICKS.md](docs/DATABRICKS.md)).

## Layout

```
config/pipeline.yml          period, paths, source URLs
src/pumpwatch/ingest/        real public data downloads
src/pumpwatch/synthetic/     stations, simulator, billing, file writers (+ ground truth)
src/pumpwatch/transforms/    bronze and silver (PySpark)
src/pumpwatch/detect/        operational detectors, Isolation Forest
src/pumpwatch/report.py      markdown report + figures
src/pumpwatch/bi_export.py   star schema -> Parquet for Power BI
powerbi/                     Power BI project: semantic model (TMDL), report (PBIR), data
dbt/                         staging, intermediate, star schema, billing audit, anomaly marts
orchestration/               Dagster
databricks/                  bundle job + notebooks
docs/                        ARCHITECTURE (star schema), DATA, DATABRICKS
```
