"""Raw ESPN payloads -> normalized analytical tables (Parquet).

games.parquet  one row per NBA game (regular season, play-in, playoffs).
               Excluded: preseason, All-Star, and the NBA Cup championship game
               (it does not count in standings).
teams.parquet  canonical franchise table.
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import polars as pl

from .paths import NORMALIZED, RAW
from .teams import BY_ESPN_ID, TEAMS

ET = ZoneInfo("America/New_York")
SEASON_TYPES = {2: "regular", 3: "playoffs", 5: "playin"}
STATUS = {
    "STATUS_FINAL": "final",
    "STATUS_SCHEDULED": "scheduled",
    "STATUS_IN_PROGRESS": "in_progress",
    "STATUS_HALFTIME": "in_progress",
    "STATUS_END_PERIOD": "in_progress",
    "STATUS_POSTPONED": "postponed",
    "STATUS_CANCELED": "canceled",
    "STATUS_SUSPENDED": "postponed",
    "STATUS_DELAYED": "scheduled",
}


class NormalizationError(Exception):
    pass


def _stat(comp: dict, name: str):
    for s in comp.get("statistics", []):
        if s["name"] == name:
            try:
                return int(float(s["displayValue"]))
            except (TypeError, ValueError):
                return None
    return None


def parse_event(ev: dict) -> dict | None:
    stype = ev["season"]["type"]
    if stype not in SEASON_TYPES:
        return None
    comp = ev["competitions"][0]
    if comp.get("type", {}).get("abbreviation") == "CC":  # NBA Cup final: not a standings game
        return None
    status_name = comp["status"]["type"]["name"]
    status = STATUS.get(status_name)
    if status is None:
        raise NormalizationError(f"unknown status {status_name} in event {ev['id']}")
    sides = {c["homeAway"]: c for c in comp["competitors"]}
    home_id, away_id = sides["home"]["team"].get("id"), sides["away"]["team"].get("id")
    home, away = BY_ESPN_ID.get(home_id), BY_ESPN_ID.get(away_id)
    placeholder = {home_id, away_id} - set(BY_ESPN_ID)
    if placeholder and not all(str(p).startswith("-") for p in placeholder):
        return None  # All-Star / Rising Stars / exhibitions vs non-NBA clubs
    tbd = home is None or away is None
    if tbd and status == "final":
        raise NormalizationError(f"final game {ev['id']} with unknown team ids {home_id}/{away_id}")
    start = datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
    notes = [n.get("headline", "") for n in comp.get("notes", [])]
    hs = int(sides["home"]["score"]) if status == "final" else None
    as_ = int(sides["away"]["score"]) if status == "final" else None
    if status == "final" and hs == as_:
        raise NormalizationError(f"tied final score in {ev['id']}")
    row = {
        "game_id": ev["id"],
        "season": int(ev["season"]["year"]),
        "season_type": SEASON_TYPES[stype],
        "start_utc": start,
        "game_date": start.astimezone(ET).date(),
        "home": home.abbr if home else None,
        "away": away.abbr if away else None,
        "home_score": hs,
        "away_score": as_,
        "status": status,
        "neutral": bool(comp.get("neutralSite", False)),
        "tbd": tbd,
        "note": " | ".join(n for n in notes if n) or None,
        "cup_knockout": any("NBA Cup -" in n and "Group" not in n for n in notes),
    }
    for side, key in (("home", "h"), ("away", "a")):
        for stat, col in (("fieldGoalsAttempted", "fga"), ("freeThrowsAttempted", "fta"),
                          ("threePointFieldGoalsAttempted", "fg3a"), ("rebounds", "reb")):
            row[f"{key}_{col}"] = _stat(sides[side], stat) if status == "final" else None
    return row


def build() -> dict:
    rows, seen = [], {}
    files = sorted((RAW / "espn" / "scoreboard").glob("*.json.gz"))
    fetched_at = {}
    for f in files:
        payload = json.loads(gzip.decompress(f.read_bytes()))
        fetched_at[f.name] = payload.get("_fetched_at")
        for ev in payload.get("events", []):
            r = parse_event(ev)
            if r is None:
                continue
            if r["game_id"] in seen:  # month files can overlap at UTC boundaries
                continue
            seen[r["game_id"]] = True
            rows.append(r)
    games = pl.DataFrame(rows, infer_schema_length=None).sort("start_utc", "game_id")
    validate(games)
    _check_not_shrunk(games, NORMALIZED / "games.parquet")
    NORMALIZED.mkdir(parents=True, exist_ok=True)
    games.write_parquet(NORMALIZED / "games.parquet")
    pl.DataFrame([t.__dict__ for t in TEAMS]).write_parquet(NORMALIZED / "teams.parquet")
    latest_fetch = max(v for v in fetched_at.values() if v)
    return {"games": games.height, "latest_fetch": latest_fetch}


def _check_not_shrunk(games: pl.DataFrame, prev_path) -> None:
    """games.parquet is rebuilt from whatever raw files are on disk. If the raw cache was lost, that is
    only the last few weeks, and writing it would replace years of history. Refuse instead."""
    if not prev_path.exists():
        return
    prev = pl.read_parquet(prev_path, columns=["season"]).group_by("season").len()
    new = dict(games.group_by("season").len().iter_rows())
    cur = games["season"].max()
    for season, n_prev in prev.iter_rows():
        n_new = new.get(season, 0)
        limit = 0.95 * n_prev if season >= cur else n_prev   # the current schedule can lose a few TBD games
        if n_new < limit:
            raise NormalizationError(
                f"season {season}: {n_new} games, was {n_prev}. Raw data looks incomplete; "
                "run `nbafc ingest --full` to re-download it before normalizing.")


def validate(games: pl.DataFrame) -> None:
    """Hard checks: a failure aborts the run so a bad feed can't silently corrupt a forecast."""
    dup = games.group_by("game_id").len().filter(pl.col("len") > 1)
    if dup.height:
        raise NormalizationError(f"duplicate game ids: {dup['game_id'].to_list()[:5]}")
    fin = games.filter(pl.col("status") == "final")
    bad = fin.filter(pl.col("home") == pl.col("away"))
    if bad.height:
        raise NormalizationError("team playing itself")
    # Completed regular seasons must have 82 games per team (except shortened seasons).
    reg = fin.filter(pl.col("season_type") == "regular")
    counts = (
        pl.concat([reg.select("season", t=pl.col("home")), reg.select("season", t=pl.col("away"))])
        .group_by("season", "t").len()
    )
    over = counts.filter(pl.col("len") > 82)
    if over.height:
        raise NormalizationError(f"team with >82 regular-season games: {over.head(3).to_dicts()}")
