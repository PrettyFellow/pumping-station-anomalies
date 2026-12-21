# Databricks notebook source
# MAGIC %run ./_setup

# COMMAND ----------
# dbt runs the same models on the SQL warehouse (target "databricks"); set the connection in
# the job's environment: DBT_DATABRICKS_HOST, DBT_DATABRICKS_HTTP_PATH, DATABRICKS_TOKEN.
import os
import subprocess

os.environ["DBT_TARGET"] = "databricks"
dbt = ["dbt", "build", "--project-dir", f"{REPO}/dbt", "--profiles-dir", f"{REPO}/dbt"]
subprocess.run(dbt + ["--select", "tag:core"], check=True)

# COMMAND ----------
from pumpwatch.config import load_config
from pumpwatch.detect.run import run_detection

print(run_detection(load_config()))
subprocess.run(dbt + ["--select", "tag:anomaly"], check=True)

# COMMAND ----------
display(spark.table(f"{CATALOG}.anomaly.mart_detection_scorecard"))  # noqa: F821
