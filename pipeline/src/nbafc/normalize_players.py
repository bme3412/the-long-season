"""Normalize raw box scores, bios and award history into player tables.

player_games/<season>.parquet  one row per player per game (DNPs included, minutes 0). Partitioned by
                      season so finished seasons never change on disk (and in git); only the current one is rewritten.
players.parquet       one row per player: bio + derived rookie season
awards.parquet        one row per (season, award, player)

Box scores are validated against the final score: a game whose player points don't add up
to within 3 of the team's score is excluded (a few early-2014 games have empty box scores) and counted.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import polars as pl

from .paths import NORMALIZED, RAW
from .teams import BY_ESPN_ID

STAT_KEYS = {
    "minutes": "min", "points": "pts", "rebounds": "reb", "assists": "ast", "turnovers": "tov", "steals": "stl",
    "blocks": "blk", "offensiveRebounds": "oreb", "defensiveRebounds": "dreb", "fouls": "pf", "plusMinus": "pm",
}
PAIRS = {
    "fieldGoalsMade-fieldGoalsAttempted": ("fgm", "fga"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("fg3m", "fg3a"),
    "freeThrowsMade-freeThrowsAttempted": ("ftm", "fta"),
}
NUM_COLS = ["min", "pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "reb", "ast", "stl", "blk", "tov", "pf", "pm"]


def _num(v: str) -> float:
    if v in (None, "", "--", "-"):
        return 0.0
    try:
        return float(v.replace("+", ""))
    except ValueError:
        return 0.0


def parse_boxscore(d: dict) -> tuple[list[dict], bool]:
    """Rows for one game, and whether player points match the final score."""
    comp = d["header"]["competitions"][0]
    score = {c["team"]["id"]: int(c.get("score") or 0) for c in comp["competitors"]}
    rows, ok = [], True
    for side in d["boxscore"]["players"]:
        tid = side["team"]["id"]
        team = BY_ESPN_ID.get(str(tid))
        if team is None:
            return [], False
        opp_id = next(k for k in score if k != tid)
        opp = BY_ESPN_ID.get(str(opp_id))
        st = side["statistics"][0]
        keys = st.get("keys") or []
        team_pts = 0.0
        for a in st["athletes"]:
            ath = a["athlete"]
            if "id" not in ath:  # occasional unnamed placeholder rows; keep their points in the check
                pi = keys.index("points") if "points" in keys else None
                if pi is not None and a.get("stats"):
                    team_pts += _num(a["stats"][pi])
                continue
            r = {"player_id": str(ath["id"]), "name": ath.get("displayName"), "jersey": ath.get("jersey"),
                 "pos": (ath.get("position") or {}).get("abbreviation"), "team": team.abbr,
                 "opp": opp.abbr if opp else None, "starter": bool(a.get("starter")),
                 "dnp": bool(a.get("didNotPlay")) or not a.get("stats"), "reason": a.get("reason")}
            for c in NUM_COLS:
                r[c] = 0.0
            for k, v in zip(keys, a.get("stats") or []):
                if k in STAT_KEYS:
                    r[STAT_KEYS[k]] = _num(v)
                elif k in PAIRS and "-" in str(v):
                    m, att = str(v).split("-", 1)
                    r[PAIRS[k][0]], r[PAIRS[k][1]] = _num(m), _num(att)
            if r["min"] == 0 and r["pts"] == 0 and r["fga"] == 0:
                r["dnp"] = True
            team_pts += r["pts"]
            rows.append(r)
        # The feed occasionally drops a basket from an unnamed placeholder row; tolerate ≤3 points,
        # but reject empty box scores outright.
        ok &= abs(team_pts - score[tid]) <= 3 and team_pts > 0
    return rows, ok


def build_player_games(games: pl.DataFrame, seasons: list[int] | None = None) -> tuple[pl.DataFrame, dict]:
    meta = {r["game_id"]: r for r in games.select("game_id", "season", "season_type", "game_date").iter_rows(named=True)}
    rows, bad, seen = [], [], 0
    files = (sorted(f for s in seasons for f in (RAW / "espn" / "summary" / str(s)).glob("*.json.gz")) if seasons
             else sorted((RAW / "espn" / "summary").glob("*/*.json.gz")))
    for f in files:
        gid = f.name.split(".")[0]
        if gid not in meta:
            continue
        seen += 1
        r, ok = parse_boxscore(json.loads(gzip.decompress(f.read_bytes())))
        if not ok:
            bad.append(gid)
            continue
        m = meta[gid]
        for x in r:
            x.update(game_id=gid, season=m["season"], season_type=m["season_type"], game_date=m["game_date"])
        rows.extend(r)
    df = pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()
    if rows:
        df = df.with_columns([pl.col(c).cast(pl.Float64) for c in NUM_COLS])
    return df, {"games_parsed": seen, "games_excluded": len(bad), "excluded_sample": bad[:10]}


def load_player_games() -> pl.DataFrame:
    """All seasons of player box scores (reads the per-season partition)."""
    return pl.read_parquet(NORMALIZED / "player_games" / "*.parquet")


def _height_in(a: dict) -> float | None:
    h = a.get("height")
    return float(h) if h else None


def build_players() -> pl.DataFrame:
    """Bios from raw files, merged over the existing table (CI only has this season's bios cached)."""
    rows = []
    for f in (RAW / "espn" / "athletes").glob("*.json.gz"):
        a = json.loads(gzip.decompress(f.read_bytes()))
        dr = a.get("draft") or {}
        rows.append({"player_id": str(a.get("id")), "name": a.get("displayName"), "dob": (a.get("dateOfBirth") or "")[:10] or None,
                     "height_in": _height_in(a), "weight_lb": a.get("weight"), "jersey": a.get("jersey"),
                     "pos": (a.get("position") or {}).get("abbreviation"),
                     "experience": (a.get("experience") or {}).get("years"),
                     "draft_year": dr.get("year"), "draft_pick": dr.get("selection"), "draft_round": dr.get("round"),
                     "birth_country": (a.get("birthPlace") or {}).get("country")})
    new = pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()
    old_path = NORMALIZED / "players.parquet"
    if old_path.exists():
        old = pl.read_parquet(old_path)
        if new.height:   # new rows replace old ones; columns are the union (new fields appear as null for old rows)
            return pl.concat([old.filter(~pl.col("player_id").is_in(new["player_id"].implode())), new], how="diagonal_relaxed")
        return old
    return new


AWARD_KEYS = {
    "MVP": "mvp", "Defensive Player of the Year": "dpoy", "Rookie of the Year": "roy", "Sixth Man of the Year": "smoy",
    "Most Improved Player": "mip", "All-NBA 1st Team": "all_nba_1", "All-NBA 2nd Team": "all_nba_2",
    "All-NBA 3rd Team": "all_nba_3", "All-Defensive 1st Team": "all_def_1", "All-Defensive 2nd Team": "all_def_2",
    "All-Rookie 1st Team": "all_rookie_1", "All-Rookie 2nd Team": "all_rookie_2", "Clutch Player of the Year": "clutch",
}


def build_awards() -> pl.DataFrame:
    rows = []
    for f in (RAW / "espn" / "awards").glob("*.json.gz"):
        d = json.loads(gzip.decompress(f.read_bytes()))
        for a in d["awards"]:
            key = AWARD_KEYS.get(a["name"])
            if not key:
                continue
            for w in a["winners"]:
                if w["athlete"]:
                    rows.append({"season": int(d["season"]), "award": key, "player_id": w["athlete"]})
    for f in (RAW / "espn" / "allstar").glob("*.json.gz"):
        d = json.loads(gzip.decompress(f.read_bytes()))
        rows += [{"season": int(d["season"]), "award": "all_star", "player_id": p["id"]} for p in d["players"]]
    return pl.DataFrame(rows) if rows else pl.DataFrame(schema={"season": pl.Int64, "award": pl.Utf8, "player_id": pl.Utf8})


def build(games_path: Path | None = None, seasons: list[int] | None = None) -> dict:
    """seasons=None rebuilds every season found in raw; the daily job passes only the current season."""
    games = pl.read_parquet(games_path or NORMALIZED / "games.parquet")
    pg, info = build_player_games(games, seasons)
    out = {"player_games": pg.height, **info}
    if pg.height:
        validate_player_games(pg, games)
        out_dir = NORMALIZED / "player_games"
        out_dir.mkdir(exist_ok=True)
        for (season,), part in pg.group_by("season"):
            path = out_dir / f"{season}.parquet"
            part = part.sort("game_date", "game_id", "team", "player_id")
            if path.exists() and pl.read_parquet(path).equals(part):
                continue  # unchanged season: leave the file (and git) alone
            _atomic(part, path)
    pl_df = build_players()
    if pl_df.height:
        _atomic(pl_df, NORMALIZED / "players.parquet")
    aw = build_awards()
    if aw.height and (not (NORMALIZED / "awards.parquet").exists() or aw.height >= pl.read_parquet(NORMALIZED / "awards.parquet").height):
        _atomic(aw, NORMALIZED / "awards.parquet")
    out.update(players=pl_df.height, award_rows=aw.height)
    return out


def validate_player_games(pg: pl.DataFrame, games: pl.DataFrame) -> None:
    """Team minutes per game must be ~240 (+25 per overtime); points already checked per game."""
    tm = pg.group_by("game_id", "team").agg(pl.col("min").sum())
    off = tm.filter((pl.col("min") < 235) | (((pl.col("min") - 240) % 25 > 6) & ((pl.col("min") - 240) % 25 < 19)))
    if off.height > max(5, 0.005 * tm.height):  # rounding of minutes is coarse; allow a handful
        raise ValueError(f"{off.height} team-games with implausible minute totals, e.g. {off.head(3).to_dicts()}")


def _atomic(df: pl.DataFrame, path: Path) -> None:
    tmp = path.with_suffix(".tmp.parquet")
    df.write_parquet(tmp)
    tmp.replace(path)
