"""Public sources: OMIE day-ahead prices, Open-Meteo weather, Portuguese public holidays."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from pumpwatch.config import Config
from pumpwatch.ingest.common import fetch, record, write_atomic
from pumpwatch.synthetic.stations import STATIONS

log = logging.getLogger(__name__)


def ingest_omie(cfg: Config) -> int:
    """One small text file per day: marginalpdbcpt_YYYYMMDD.1 (PT zone, EUR/MWh)."""
    out_dir = cfg.paths.landing / "omie"
    url_tpl = cfg.sources["omie"]["url"]
    days = [cfg.start + timedelta(d) for d in range((cfg.end - cfg.start).days + 1)]

    def one(day) -> int:
        name = f"marginalpdbcpt_{day:%Y%m%d}.1"
        path = out_dir / name
        if path.exists():
            return 0
        url = url_tpl.format(yyyymmdd=f"{day:%Y%m%d}")
        try:
            content = fetch(url)
        except FileNotFoundError:
            log.warning("OMIE has no file for %s", day)
            return 0
        if not content.startswith(b"MARGINALPDBC"):
            log.warning("OMIE returned something else for %s, skipped", day)
            return 0
        write_atomic(path, content)
        record(out_dir / "_manifest.jsonl", path, "omie", url)
        return 1

    # A few parallel requests only: be polite to a public server.
    with ThreadPoolExecutor(max_workers=4) as pool:
        n = sum(pool.map(one, days))
    log.info("OMIE: %d new daily files", n)
    return n


def ingest_weather(cfg: Config) -> int:
    """Hourly weather per station location, one JSON per station and year."""
    out_dir = cfg.paths.landing / "weather"
    src = cfg.sources["open_meteo"]
    n = 0
    for st in STATIONS:
        for year in cfg.years:
            path = out_dir / f"weather_{st.station_code}_{year}.json"
            if path.exists():
                continue
            start = max(cfg.start, cfg.start.replace(year=year, month=1, day=1))
            end = min(cfg.end, cfg.end.replace(year=year, month=12, day=31))
            params = {
                "latitude": st.latitude, "longitude": st.longitude,
                "start_date": start.isoformat(), "end_date": end.isoformat(),
                "hourly": ",".join(src["variables"]), "timezone": "UTC",
            }
            write_atomic(path, fetch(src["url"], params=params))
            record(out_dir / "_manifest.jsonl", path, "open-meteo", src["url"])
            n += 1
    log.info("Open-Meteo: %d new files", n)
    return n


def ingest_holidays(cfg: Config) -> int:
    out_dir = cfg.paths.landing / "holidays"
    n = 0
    for year in cfg.years:
        path = out_dir / f"holidays_PT_{year}.json"
        if path.exists():
            continue
        url = cfg.sources["holidays"]["url"].format(year=year)
        write_atomic(path, fetch(url))
        record(out_dir / "_manifest.jsonl", path, "nager.date", url)
        n += 1
    return n


def ingest_all(cfg: Config) -> dict[str, int]:
    return {
        "omie": ingest_omie(cfg),
        "weather": ingest_weather(cfg),
        "holidays": ingest_holidays(cfg),
    }
