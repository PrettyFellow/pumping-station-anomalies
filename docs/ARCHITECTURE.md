# Architecture and data model

## Pipeline

```mermaid
flowchart LR
    subgraph Real["Real public data"]
        O[OMIE day-ahead price<br/>PT zone, daily files]
        W[Open-Meteo<br/>hourly weather]
        H[nager.date<br/>PT holidays]
    end
    subgraph Synth["Synthetic operations (ground truth kept)"]
        SIM[[physics simulator<br/>6 stations, 5-min]]
        DA[datalogger vendor A<br/>CSV ; decimal comma, UTC+0 clock]
        DB[datalogger vendor B<br/>JSON lines, tags, L/s, OPC quality]
        M[utility meter<br/>15-min load curve, DST periods]
        I[invoices<br/>2 suppliers, 2 JSON dialects]
        C[contracts<br/>versioned]
        SIM --> DA & DB & M
        M --> I
    end
    subgraph Lake["Lakehouse (PySpark)"]
        L[(landing)] --> BZ[(bronze<br/>typed, lineage)]
        BZ --> SV[(silver<br/>UTC, units, deduped)]
        BZ --> Q[(quarantine<br/>+ reason)]
    end
    subgraph Gold["Warehouse (dbt + DuckDB / Databricks)"]
        STG[staging] --> INT[intermediate<br/>15-min spine + ERSE cycle]
        INT --> STAR[star schema]
        STAR --> BA[billing audit<br/>SQL rules]
        STAR --> DET{{Python detectors<br/>rules + Isolation Forest}}
        DET --> AN[anomaly events<br/>+ scorecard]
        BA --> AN
    end
    O & W & H --> L
    DA & DB & M & I & C --> L
    SV --> STG
    AN --> R[report.md + figures]
    DAG{{Dagster}} -.orchestrates.-> L & BZ & SV & STG & DET & R
```

## Star schema

Two business processes share conformed dimensions: **station operation** (datalogger + meter,
15-minute and daily grain) and **energy billing** (invoice and invoice-line grain). A third fact,
**anomaly events**, records what the detectors found.

```mermaid
erDiagram
    dim_date ||--o{ fct_station_15min : date_key
    dim_time_of_day ||--o{ fct_station_15min : time_key
    dim_tariff_period ||--o{ fct_station_15min : tariff_period_key
    dim_station ||--o{ fct_station_15min : station_key
    dim_contract ||--o{ fct_station_15min : contract_key

    dim_station ||--o{ fct_station_daily : station_key
    dim_date ||--o{ fct_station_daily : date_key
    dim_pump ||--o{ fct_pump_daily : pump_key
    dim_station ||--o{ dim_pump : station_key

    dim_station ||--o{ fct_invoice : station_key
    dim_contract ||--o{ fct_invoice : contract_key
    dim_supplier ||--o{ fct_invoice : supplier_key
    fct_invoice ||--|{ fct_invoice_line : invoice_number
    dim_tariff_period ||--o{ fct_invoice_line : tariff_period_key

    dim_station ||--o{ fct_anomaly_event : station_key
    dim_pump |o--o{ fct_anomaly_event : pump_key
    dim_anomaly_type ||--o{ fct_anomaly_event : anomaly_type_key
    dim_date ||--o{ fct_anomaly_event : start_date_key

    fct_station_15min {
        double volume_pumped_m3
        double demand_m3 "tank mass balance"
        double logger_kwh "datalogger"
        double grid_kwh "utility meter"
        double grid_kvarh
        double omie_price_eur_mwh
        double energy_cost_eur
        double avg_pressure_bar
        double avg_level_m
    }
    dim_contract {
        int contract_key PK
        string contract_id
        string pricing "fixed | indexed"
        double contracted_power_kw
        date valid_from "SCD2"
        date valid_to "SCD2"
        bool is_current
    }
    fct_invoice_line {
        string invoice_number "degenerate dim"
        string line_type
        double quantity
        double unit_price
        double amount
    }
```

| Table | Grain | Notes |
|---|---|---|
| `fct_station_15min` | station × 15 min (UTC) | The integration point: datalogger, meter, OMIE price, weather and the contract valid that day in one row. Every interval exists, so gaps are visible. |
| `fct_station_daily` | station × local day | Feature table for detection: specific energy, ponta share, night demand ratio, tan φ, logger/meter ratio. |
| `fct_pump_daily` | pump × local day | Run hours, starts, and energy per m³ **when the pump runs alone**. |
| `fct_invoice`, `fct_invoice_line` | invoice, invoice line | Both suppliers' formats harmonised in silver. `contract_key` is the SCD2 version valid at the start of the billed period. |
| `fct_anomaly_event` | detected event | Operational (Python) and billing (SQL) events, matched to the ground truth. |
| `fct_daily_anomaly_score` | station × day | Continuous scores, including the Isolation Forest. |

Tariff period is a dimension on the fact, not an attribute of `dim_time_of_day`, because the
same clock time is ponta on a winter weekday and vazio on a Sunday.

## Time, the hard part

* **Logger A** keeps a fixed UTC+0 clock all year (common in the field). Reading it as Lisbon
  local time would shift every summer row by an hour and misclassify ponta. Silver reads it as UTC.
* **Logger B** sends epoch milliseconds (UTC).
* **The meter** sends a local date and a period number. Days have 92, 96 or 100 quarter hours;
  the UTC start is `local midnight → UTC + (period − 1) × 15 min`, which is exact on DST days.
* **OMIE** publishes per market day in CET/CEST, hourly until 30 Sep 2025 and per quarter hour
  from 1 Oct 2025. Silver expands hourly prices to quarter hours so the grain is always 15 min.
* **ERSE cycle** is evaluated on Lisbon local time; the summer schedule applies while DST is on.
  `int_quarter_hours` builds the UTC spine and classifies it; a dbt test checks every day has
  92/96/100 classified quarter hours and that weekdays (only) contain ponta.
