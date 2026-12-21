# Running on Databricks Free Edition

The same code runs on Databricks; only the storage changes:

| Local | Databricks |
|---|---|
| `data/landing` folder | Unity Catalog volume `<catalog>.pumpwatch_landing.files` |
| parquet folders in `data/bronze`, `data/silver` | Delta tables `<catalog>.pumpwatch_bronze.*`, `pumpwatch_silver.*` |
| `dbt --target duckdb` | `dbt --target databricks` (SQL warehouse) |
| `data/detections/*.parquet` | Delta tables `<catalog>.pumpwatch_detections.*` |

The switch is one environment variable, `PUMPWATCH_UC_CATALOG`, read by `spark/jobs.py`
(`Writer`) and `detect/run.py`. SQL that differs between DuckDB and Spark SQL (time zones,
15-minute buckets, interval arithmetic, day of week) goes through the macros in
`dbt/macros/cross_db.sql`.

## Steps

1. Create a free workspace at <https://www.databricks.com/learn/free-edition>.
2. Install the Databricks CLI and log in: `databricks auth login --host https://<workspace-url>`.
3. From the repository root: `databricks bundle deploy`, then `databricks bundle run pumpwatch_pipeline`.
   The job (`databricks/resources/pipeline_job.yml`) runs three notebooks on serverless compute:
   land the data, bronze/silver, then dbt + detection.
4. For the dbt task, add `DBT_DATABRICKS_HOST`, `DBT_DATABRICKS_HTTP_PATH` (of a SQL warehouse) and
   `DATABRICKS_TOKEN` as job environment variables or secrets.

## Status

The Spark transforms are the ones tested locally (Spark 4.0). The Databricks path (bundle,
notebooks, Spark SQL dispatch of the dbt macros) was written for Databricks but **has not been
run against a workspace** in this version: expect small dialect fixes on the first run.
