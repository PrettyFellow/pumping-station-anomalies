# Databricks notebook source
# MAGIC %run ./_setup

# COMMAND ----------
from pumpwatch.config import load_config
from pumpwatch.ingest.sources import ingest_all
from pumpwatch.synthetic.generate import generate

cfg = load_config()
print(ingest_all(cfg))     # real: OMIE, Open-Meteo, holidays
print(generate(cfg))       # synthetic: datalogger, meter, invoices + ground truth
