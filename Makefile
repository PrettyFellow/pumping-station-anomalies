# Use inside the container (`docker compose run --rm app bash`) or on Linux/WSL.
.PHONY: all ingest generate pipeline test lint clean

all: ingest generate pipeline   ## everything, from downloads to the report (~5 min)

ingest:      ## real public data: OMIE prices, Open-Meteo weather, holidays
	pumpwatch ingest

generate:    ## synthetic datalogger, meter, invoices, contracts + ground truth
	pumpwatch generate

pipeline:    ## bronze -> silver -> dbt core -> detection -> dbt anomaly -> report
	pumpwatch all

test:
	pytest -q

lint:
	ruff check src tests orchestration

clean:
	pumpwatch clean
