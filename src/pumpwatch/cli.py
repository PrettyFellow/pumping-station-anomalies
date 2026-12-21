"""Command line: `pumpwatch <step>`; `pumpwatch all` runs everything after ingest + generate."""
from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys

from pumpwatch.config import REPO_ROOT, load_config

STEPS = ["ingest", "generate", "bronze", "silver", "dbt-core", "detect", "dbt-anomaly",
         "report", "export-bi", "all", "clean"]


def run_dbt(cfg, selector: str) -> None:
    import os
    env = dict(os.environ, PUMPWATCH_DATA_DIR=str(cfg.paths.root))
    cmd = ["dbt", "build", "--project-dir", str(REPO_ROOT / "dbt"),
           "--profiles-dir", str(REPO_ROOT / "dbt"), "--select", selector,
           "--indirect-selection", "buildable",
           "--vars", f'{{start_date: "{cfg.start}", end_date: "{cfg.end}"}}']
    if not shutil.which("dbt"):
        cmd[0:1] = [sys.executable, "-m", "dbt.cli.main"]
    subprocess.run(cmd, env=env, check=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="pumpwatch")
    ap.add_argument("step", choices=STEPS)
    ap.add_argument("--start")
    ap.add_argument("--end")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = load_config(start=args.start, end=args.end)

    if args.step == "ingest":
        from pumpwatch.ingest.sources import ingest_all
        print(ingest_all(cfg))
    elif args.step == "generate":
        from pumpwatch.synthetic.generate import generate
        print(generate(cfg))
    elif args.step in ("bronze", "silver"):
        from pumpwatch.spark.jobs import run_bronze, run_silver
        from pumpwatch.spark.session import get_spark
        (run_bronze if args.step == "bronze" else run_silver)(get_spark(), cfg)
    elif args.step == "dbt-core":
        run_dbt(cfg, "tag:core")
    elif args.step == "detect":
        from pumpwatch.detect.run import run_detection
        print(run_detection(cfg))
    elif args.step == "dbt-anomaly":
        run_dbt(cfg, "tag:anomaly")
    elif args.step == "report":
        from pumpwatch.report import build_report
        print(build_report(cfg))
    elif args.step == "export-bi":
        from pumpwatch.bi_export import export_bi
        print(export_bi(cfg))
    elif args.step == "all":
        from pumpwatch.detect.run import run_detection
        from pumpwatch.report import build_report
        from pumpwatch.spark.jobs import run_bronze, run_silver
        from pumpwatch.spark.session import get_spark
        spark = get_spark()
        run_bronze(spark, cfg)
        run_silver(spark, cfg)
        spark.stop()
        run_dbt(cfg, "tag:core")
        run_detection(cfg)
        run_dbt(cfg, "tag:anomaly")
        build_report(cfg)
        from pumpwatch.bi_export import export_bi
        export_bi(cfg)
    elif args.step == "clean":
        for p in (cfg.paths.bronze, cfg.paths.silver, cfg.paths.quarantine):
            shutil.rmtree(p, ignore_errors=True)
        cfg.paths.warehouse.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
