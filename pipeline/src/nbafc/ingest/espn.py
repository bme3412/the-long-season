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
    _write_gz(path, payload)   # atomic: readers take the newest file, never a half-written one
    return {"file": path.name, "teams": len(payload.get("injuries", []))}


CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"
SUMMARY_KEYS = ("boxscore", "header", "gameInfo")  # plays/news/odds/video dropped to keep raw small


def _write_gz(path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(payload).encode()))
    tmp.replace(path)


def fetch_boxscores(games: list[tuple[int, str]], workers: int = 3, pause: float = 0.6,
                    progress_every: int = 500, refresh_after: dict[str, datetime] | None = None) -> dict:
    """Player box scores for final games, one file per game.
    `games` is [(season, game_id)]. Resumable: existing files are skipped, except games in
    `refresh_after` (game_id -> time) whose file was fetched before that time: the league
    corrects stats overnight, so a box score fetched right after the final is fetched once more."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out_dir = RAW / "espn" / "summary"
    refresh_after = refresh_after or {}
    now = datetime.now(timezone.utc)

    def stale(s, g) -> bool:
        p = out_dir / str(s) / f"{g}.json.gz"
        if not p.exists():
            return True
        due = refresh_after.get(g)
        if due is None or now < due:
            return False
        fetched = json.loads(gzip.decompress(p.read_bytes())).get("_fetched_at")
        return fetched is None or datetime.fromisoformat(fetched) < due

    todo = [(s, g) for s, g in games if stale(s, g)]
    done, failed = 0, []

    def one(client, season, gid):
        payload = _get(client, f"{BASE}/summary", {"event": gid})
        keep = {k: payload[k] for k in SUMMARY_KEYS if k in payload}
        if not keep.get("boxscore", {}).get("players"):
            raise RuntimeError(f"{gid}: no player box score")
        keep["_fetched_at"] = datetime.now(timezone.utc).isoformat()
        _write_gz(out_dir / str(season) / f"{gid}.json.gz", keep)
        time.sleep(pause)

    with httpx.Client(headers=HEADERS) as client, ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(one, client, s, g): g for s, g in todo}
        for f in as_completed(futs):
            try:
                f.result()
                done += 1
            except Exception as e:  # keep going; failures are retried on the next run
                failed.append(f"{futs[f]}: {e}"[:200])
            if progress_every and (done + len(failed)) % progress_every == 0:
                print(f"  boxscores {done + len(failed)}/{len(todo)} ({len(failed)} failed)", flush=True)
    return {"requested": len(todo), "fetched": done, "failed": len(failed), "failures": failed[:20],
            "already_had": len(games) - len(todo)}


def fetch_athletes(ids: list[str], max_age_days: int = 7, pause: float = 0.25) -> dict:
    """Player bios (age, height, weight, draft, experience, position), refreshed weekly."""
    out_dir = RAW / "espn" / "athletes"
    now = time.time()
    todo = [i for i in ids if not (p := out_dir / f"{i}.json.gz").exists() or now - p.stat().st_mtime > max_age_days * 86400]
    fetched, failed = 0, []
    with httpx.Client(headers=HEADERS) as client:
        for aid in todo:
            try:
                d = _get(client, f"{CORE}/athletes/{aid}", {})
                keep = {k: d.get(k) for k in ("id", "displayName", "firstName", "lastName", "dateOfBirth", "age",
                                               "height", "weight", "displayHeight", "experience", "draft", "jersey", "active", "birthPlace")}
                pos = d.get("position") or {}
                keep["position"] = {k: pos.get(k) for k in ("abbreviation", "name") if k in pos}
                keep["_fetched_at"] = datetime.now(timezone.utc).isoformat()
                _write_gz(out_dir / f"{aid}.json.gz", keep)
                fetched += 1
            except Exception as e:
                failed.append(f"{aid}: {e}"[:200])
            time.sleep(pause)
    return {"requested": len(todo), "fetched": fetched, "failed": len(failed), "failures": failed[:10]}


def fetch_awards(seasons: list[int]) -> dict:
    """Award winners and team selections per season (MVP, All-NBA, ...). One file per season."""
    out_dir = RAW / "espn" / "awards"
    got = 0
    with httpx.Client(headers=HEADERS) as client:
        for y in seasons:
            path = out_dir / f"{y}.json.gz"
            if path.exists():
                continue
            idx = _get(client, f"{CORE}/seasons/{y}/awards", {"limit": 100})
            awards = []
            for it in idx.get("items", []):
                a = _get(client, it["$ref"].replace("http://", "https://"), {})
                awards.append({"id": a.get("id"), "name": a.get("name"),
                               "winners": [{"athlete": (w.get("athlete") or {}).get("$ref", "").split("/athletes/")[-1].split("?")[0],
                                            "team": (w.get("team") or {}).get("$ref", "").split("/teams/")[-1].split("?")[0]}
                                           for w in a.get("winners", [])]})
                time.sleep(0.2)
            _write_gz(path, {"season": y, "awards": awards, "_fetched_at": datetime.now(timezone.utc).isoformat()})
            got += 1
    return {"seasons_fetched": got}


NOT_ALL_STAR_TEAMS = {"Team Candace"}   # 2025: the Rising Stars winner joined the All-Star mini-tournament


def fetch_allstar() -> dict:
    """All-Star rosters per season from the All-Star game box scores (competition type ALLSTAR in the
    February/March schedule). Every listed player counts as selected, including injured selections and
    their replacements, which is how the league counts All-Stars. One file per season, written once."""
    out_dir = RAW / "espn" / "allstar"
    events: dict[int, list[str]] = {}
    for f in sorted((RAW / "espn" / "scoreboard").glob("*.json.gz")):
        if f.name[4:6] not in ("02", "03"):
            continue
        d = json.loads(gzip.decompress(f.read_bytes()))
        for e in d.get("events", []):
            c = e["competitions"][0]
            if (c.get("type") or {}).get("abbreviation") == "ALLSTAR":
                events.setdefault(int(f.name[:4]), []).append(e["id"])
    got = 0
    with httpx.Client(headers=HEADERS) as client:
        for season, ids in events.items():
            path = out_dir / f"{season}.json.gz"
            if path.exists():
                continue
            roster: dict[str, dict] = {}
            for gid in ids:
                box = _get(client, f"{BASE}/summary", {"event": gid}).get("boxscore", {})
                for side in box.get("players", []):
                    tname = (side.get("team") or {}).get("displayName", "")
                    if tname in NOT_ALL_STAR_TEAMS:
                        continue
                    for a in side["statistics"][0]["athletes"]:
                        ath = a["athlete"]
                        if "id" in ath:
                            roster[str(ath["id"])] = {"id": str(ath["id"]), "name": ath.get("displayName"), "team": tname}
                time.sleep(0.3)
            if len(roster) < 15:   # game not played yet (or box score not posted): try again next run
                continue
            _write_gz(path, {"season": season, "events": ids, "players": list(roster.values()),
                             "_fetched_at": datetime.now(timezone.utc).isoformat()})
            got += 1
    return {"seasons": sorted(events), "fetched": got}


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


def injury_athlete_id(athlete: dict) -> str | None:
    """Injury records carry no athlete id field; it's embedded in the athlete's profile links (/id/<n>/)."""
    if athlete.get("id"):
        return str(athlete["id"])
    import re
    for link in athlete.get("links") or []:
        m = re.search(r"/id/(\d+)", link.get("href", ""))
        if m:
            return m.group(1)
    return None
