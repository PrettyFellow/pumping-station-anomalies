# Power BI report

A Power BI project (PBIP) on the pipeline's star schema: the semantic model is in TMDL and the
report is in PBIR. Both are plain text files, so they can be reviewed in git.

| Page | Answers |
| --- | --- |
| **Overview** | What does energy cost per station and month, how efficient is each station (kWh/m3, EUR/m3), and how much is used in each tariff period? |
| **Billing audit** | Which invoices are wrong, why, and how much money is at stake? How does invoiced energy compare with metered energy? |
| **Operations** | Which operational incidents were detected and when? How does each pump's specific energy drift? How does detection score against the injected incidents? |
| **Tariffs and prices** | What is the load profile by hour and tariff period? What did OMIE prices do? Which stations pump in ponta? |

Every page has a station slicer, and a second slicer for month, supplier, domain or day type.

## Open it

1. Install **Power BI Desktop**. It is free from the Microsoft Store and runs on Windows only.
2. Open `powerbi/PumpWatch.pbip`.
3. Click **Refresh now** in the yellow bar, or **Home > Refresh**. The project has no data cached
   in it, so the first load reads the Parquet files in `powerbi/data/`. This takes about a minute.

The Parquet extract is committed, so the report works without running the pipeline first.

### If the repository is not at `C:\Projects\pumping-station-anomalies`

The model reads its files from a parameter called `DataFolder`. Point it at your copy, then
refresh:

**Home > Transform data > Edit parameters > DataFolder** = `<your clone>\powerbi\data`

You can also regenerate the project with your path:

```powershell
python powerbi\tools\build_pbip.py --data-folder "D:\code\pumping-station-anomalies\powerbi\data"
```

## Refresh the data

```bash
pumpwatch all          # the whole pipeline; its last step writes powerbi/data/*.parquet
pumpwatch export-bi    # only re-export, from an existing data/warehouse.duckdb
```

In Docker the repository is mounted at `/workspace`, so `docker compose run --rm app pumpwatch export-bi`
writes straight into `powerbi/data/` on your machine. In Dagster the same step is the
`powerbi_extract` asset. Then click **Refresh** in Power BI.

## Semantic model

The model is a star schema with dimensions shared across 10 fact tables:

* **Dimensions:** Calendar (marked as the date table), Time of day, Tariff period, Station,
  Pump, Contract (SCD2), Supplier, Anomaly type.
* **Facts:** Station 15min (210,240 rows), Station daily, Pump daily, Invoice, Invoice line,
  Invoice reconciliation, Billing finding, Anomaly event, Daily anomaly score, Detection scorecard.
* **Relationships:** 33, all many-to-one and single-direction, from facts to dimensions. There
  are no relationships between dimensions or between facts, so there is no ambiguity.
* **Measures:** 48 DAX measures, grouped in display folders, for example `Specific energy kWh/m3`,
  `Ponta share`, `EUR at stake`, `kWh difference %`, `Event precision` and `Recall`. The raw
  fact columns are hidden, so report authors work with measures. Dimensions have
  business-friendly names.
* **Storage:** import mode. Automatic date tables are switched off, because the model has its
  own Calendar.

Why Parquet: Power BI has no built-in DuckDB connector, and Parquet keeps types and loads fast.
On Databricks the model would connect to the SQL warehouse tables instead, with the same star schema.

## How it is built

`tools/build_pbip.py` generates `PumpWatch.SemanticModel/` and `PumpWatch.Report/` from a spec:
tables, measures, relationships and page layouts. It reads the columns from the Parquet files,
so the model always matches the export. Use it to bootstrap the project. Once you change the
report in Power BI Desktop and save it there, stop regenerating, or your changes will be
overwritten.

Power BI Desktop writes `.pbi/localSettings.json` and `.pbi/cache.abf` next to the model when
you save. They are local, and `.gitignore` excludes them.
