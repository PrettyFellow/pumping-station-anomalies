"""Download helpers: retries with backoff, atomic writes, idempotent skips, a manifest."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

log = logging.getLogger(__name__)
USER_AGENT = "pumpwatch-portfolio-pipeline/0.1"


def fetch(url: str, params: dict | None = None, retries: int = 4, timeout: int = 60) -> bytes:
    """GET with exponential backoff. 404 is final (no file for that day), the rest retries."""
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": USER_AGENT})
            if r.status_code == 404:
                raise FileNotFoundError(url)
            r.raise_for_status()
            return r.content
        except requests.RequestException as exc:
            if attempt == retries:
                raise
            wait = 2 ** attempt
            log.warning("GET %s failed (%s), retry in %ss", url, exc, wait)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(content)
    tmp.replace(path)


def record(manifest: Path, path: Path, source: str, url: str) -> None:
    """Append one line per landed file: what, from where, when, checksum."""
    manifest.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "file": path.name,
        "source": source,
        "url": url,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "landed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with manifest.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
