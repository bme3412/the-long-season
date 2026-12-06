"""ESPN public site API ingestion.

Raw payloads are written verbatim (gzip-compressed) under data/raw/espn/... and never edited.
Months that ended more than 3 days ago are treated as immutable and not re-fetched
unless --refresh-all is given. Every run appends a record to
data/logs/ingestion_runs.jsonl (the `data_ingestion_runs` table)."""
from __future__ import annotations

import gzip
import json
import time
from datetime import date, datetime, timedelta, timezone

import httpx

from ..paths import LOGS, RAW

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
HEADERS = {"User-Agent": "nbafc-forecast/0.1 (research)", "Accept-Encoding": "gzip"}
MONTH_LIMIT = 500


def _get(client: httpx.Client, url: str, params: dict, retries: int = 4) -> dict:
    delay = 1.5
    for attempt in range(retries):
        try:
            r = client.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}"
        except (httpx.HTTPError, json.JSONDecodeError) as e:  # network / decode
            err = repr(e)
        if attempt < retries - 1:
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"GET {url} {params} failed after {retries} attempts: {err}")


def month_iter(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def fetch_scoreboards(start: date, end: date, refresh_all: bool = False) -> dict:
    out_dir = RAW / "espn" / "scoreboard"
    out_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).date()
    fetched, skipped, events = [], [], 0
    with httpx.Client(headers=HEADERS) as client:
        for y, m in month_iter(start, end):
            path = out_dir / f"{y}{m:02d}.json.gz"
            month_end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
            immutable = month_end < today - timedelta(days=3)
            if path.exists() and immutable and not refresh_all:
                skipped.append(path.name)
                continue
            payload = _get(client, f"{BASE}/scoreboard", {"dates": f"{y}{m:02d}", "limit": MONTH_LIMIT})
            n = len(payload.get("events", []))
            if n >= MONTH_LIMIT:
                raise RuntimeError(f"{y}-{m:02d}: hit limit {MONTH_LIMIT}; results may be truncated")
            payload["_fetched_at"] = datetime.now(timezone.utc).isoformat()
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps(payload).encode()))
            tmp.replace(path)  # atomic: a failed run never leaves a half-written file
            fetched.append(path.name)
            events += n
            time.sleep(0.25)
    return {"fetched": fetched, "skipped": len(skipped), "events_fetched": events}


def fetch_injuries() -> dict:
    out_dir = RAW / "espn" / "injuries"
    out_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=HEADERS) as client:
        payload = _get(client, f"{BASE}/injuries", {})
    ts = datetime.now(timezone.utc)
    payload["_fetched_at"] = ts.isoformat()
    path = out_dir / f"{ts:%Y%m%dT%H%M%SZ}.json.gz"  # snapshots kept: injury status changes over time
    path.write_bytes(gzip.compress(json.dumps(payload).encode()))
    return {"file": path.name, "teams": len(payload.get("injuries", []))}


def log_run(kind: str, status: str, detail: dict, started: float) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    rec = {
        "kind": kind,
        "status": status,
        "started_at": datetime.fromtimestamp(started, timezone.utc).isoformat(),
        "duration_s": round(time.time() - started, 2),
        **detail,
    }
    with open(LOGS / "ingestion_runs.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")
