"""Publish the player forecast as static JSON for the web app.

web/public/data/players/index.json        every player, key numbers + award odds
web/public/data/players/top-by-team.json  each team's five best players by WAR (team panel)
web/public/data/players/<slug>.json       detail: percentiles, season history, game log, comparables
web/public/data/awards/latest.json        award tables (MVP, All-NBA)
web/public/data/awards/healthy.json       the same odds if every player stays healthy from here (injury toggle)
web/public/data/awards/history.json       daily award odds for the race charts (from replays)
web/public/data/awards/snapshots/<date>.json  the award tables as of each earlier morning (date picker, change since)
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from .normalize_players import load_player_games

from .models.players import REPLACEMENT, _combine_player, impact_raw, load_params, player_seasons
from .paths import FORECASTS, NORMALIZED, WEB_DATA
from .teams import BY_ABBR

OUT = WEB_DATA / "players"
AW = WEB_DATA / "awards"

# Percentile strips on the player page: (key, label, group, higher_is_better)
PROFILE = [
    ("ts", "True shooting %", "Scoring", True), ("usage100", "Usage /100", "Scoring", True),
    ("ft_pct", "Free throw %", "Scoring", True),
    ("fg3a_rate", "3-pt attempt rate", "Tendencies", None), ("fta_rate", "Free throw rate", "Tendencies", None),
    ("ast100", "Assists /100", "Playmaking", True), ("tov100", "Turnovers /100", "Playmaking", False),
    ("dreb100", "Def. rebounds /100", "Defense and rebounding", True),
    ("oreb100", "Off. rebounds /100", "Defense and rebounding", True),
    ("blk100", "Blocks /100", "Defense and rebounding", True), ("stl100", "Steals /100", "Defense and rebounding", True),
]
COMP_FEATURES = ["pts_100", "ast_100", "reb_100", "stl_100", "blk_100", "tov_100", "fg3a_rate", "fta_rate", "ts", "impact_season",
                 "age", "height_in"]
COMP_WEIGHTS = {"age": 1.5, "impact_season": 1.5}   # comparable = similar style, similar quality, similar age


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    # indent=0 puts each value on its own line, so git stores only the lines that change between updates
    tmp.write_text(json.dumps(obj, indent=0, separators=(",", ":"), ensure_ascii=False))
    os.replace(tmp, path)


def latest_run(live: bool = True) -> dict:
    runs = []
    for d in (FORECASTS / "players").glob("*/players.json"):
        doc = json.loads(d.read_text())
        if doc["run"]["replay"] != live:
            runs.append(doc)
    if not runs:
        raise SystemExit("no player run; run `nbafc players` first")
    return max(runs, key=lambda r: r["run"]["forecast_ts"])


def _history(pg: pl.DataFrame, p) -> pl.DataFrame:
    ps = player_seasons(pg)
    h = _combine_player(impact_raw(ps, p))
    return h.with_columns(war=(pl.col("impact_season") - REPLACEMENT) * pl.col("poss_on") / 100 / p.pts_per_win)


def _comp_table(pg: pl.DataFrame, p) -> pl.DataFrame:
    ps = impact_raw(player_seasons(pg), p)
    t = ps.group_by("player_id", "season").agg(
        [pl.col(c).sum() for c in ["pts", "ast", "oreb", "dreb", "stl", "blk", "tov", "fga", "fta", "fg3a", "min", "poss_on"]]
        + [(pl.col("impact_season") * pl.col("poss_on")).sum().alias("_ip"), pl.col("name").last()])
    t = t.with_columns(impact_season=pl.col("_ip") / pl.col("poss_on"),
                       **{f"{c}_100": 100 * pl.col(c) / pl.col("poss_on") for c in ["pts", "ast", "stl", "blk", "tov"]},
                       reb_100=100 * (pl.col("oreb") + pl.col("dreb")) / pl.col("poss_on"),
                       fg3a_rate=pl.col("fg3a") / pl.col("fga"), fta_rate=pl.col("fta") / pl.col("fga"),
                       ts=pl.col("pts") / (2 * (pl.col("fga") + 0.44 * pl.col("fta"))))
    bios = pl.read_parquet(NORMALIZED / "players.parquet") if (NORMALIZED / "players.parquet").exists() else None
    if bios is not None and bios.height:
        b = bios.select("player_id", pl.col("dob").str.slice(0, 4).cast(pl.Int64, strict=False).alias("birth_year"), "height_in")
        t = t.join(b, on="player_id", how="left").with_columns(age=(pl.col("season") - pl.col("birth_year")).cast(pl.Float64))
    else:
        t = t.with_columns(age=pl.lit(None, pl.Float64), height_in=pl.lit(None, pl.Float64))
    return t.drop("_ip")


def publish(season: int) -> dict:
    run = latest_run(live=True)
    p = load_params()
    pg = load_player_games().filter(pl.col("season_type") == "regular")
    players = run["players"]

    # Percentiles among players with at least 250 minutes this season.
    qual = [x for x in players if x["min"] >= 250]
    for x in players:
        x["percentiles"] = {}
        for key, _label, _g, better in PROFILE:
            vals = np.array([q[key] for q in qual if q.get(key) is not None])
            if x.get(key) is None or not len(vals):
                continue
            x["percentiles"][key] = int(round(100 * (vals < x[key]).mean()))

    hist = _history(pg, p)
    comps_t = _comp_table(pg, p)
    hist_by = {}
    for r in hist.sort("season").iter_rows(named=True):
        hist_by.setdefault(r["player_id"], []).append(r)
    pool = comps_t.filter((pl.col("min") >= 1000) & (pl.col("season") < season))
    P = pool.select(COMP_FEATURES).to_numpy().astype(float)
    mu, sd = np.nanmean(P, 0), np.nanstd(P, 0)
    sd = np.where(np.isfinite(sd) & (sd > 0), sd, 1.0)
    cw = np.array([COMP_WEIGHTS.get(f, 1.0) for f in COMP_FEATURES])
    Pz = np.nan_to_num((P - mu) / sd) * cw          # missing bio values sit at the mean (0)
    pool_rows = pool.select("player_id", "season", "name").to_dicts()
    # Similarity scale: a typical nearest-neighbour distance in the pool maps to ~60.
    rng = np.random.default_rng(0)
    samp = rng.choice(len(Pz), size=min(300, len(Pz)), replace=False) if len(Pz) else []
    nn = [np.sort(np.sqrt(((Pz - Pz[i]) ** 2).sum(1)))[1] for i in samp]
    d_ref = float(np.median(nn)) if len(nn) else 1.0
    cur_t = {r["player_id"]: r for r in comps_t.filter(pl.col("season") == season).iter_rows(named=True)}

    log = pg.filter(pl.col("season") == season).sort("game_date")
    logs = {}
    for r in log.select("player_id", "game_date", "opp", "min", "pts", "reb", "ast", "pm", "dnp").iter_rows(named=True):
        logs.setdefault(r["player_id"], []).append(r)

    index = []
    for x in players:
        team = BY_ABBR[x["team"]]
        x["team_name"], x["team_color"] = team.name, team.color
        h = [{"season": r["season"], "impact": round(r["impact_season"], 1), "war": round(r["war"], 1), "gp": int(r["gp"])}
             for r in hist_by.get(x["id"], []) if r["season"] < season]
        comps = []
        c = cur_t.get(x["id"])
        if c and c["min"] >= 300 and len(Pz):
            v = np.nan_to_num((np.array([c[f] if c[f] is not None else np.nan for f in COMP_FEATURES], dtype=float) - mu) / sd) * cw
            d = np.sqrt(((Pz - v) ** 2).sum(1))
            for j in np.argsort(d):
                pr = pool_rows[j]
                if pr["player_id"] == x["id"] or any(cc["id"] == pr["player_id"] for cc in comps):
                    continue
                nxt = [{"season": r["season"], "war": round(r["war"], 1)} for r in hist_by.get(pr["player_id"], [])
                       if pr["season"] - 1 <= r["season"] <= pr["season"] + 4]
                comps.append({"id": pr["player_id"], "name": pr["name"], "season": pr["season"],
                              "similarity": int(round(100 * np.exp(-0.5 * (d[j] / d_ref) ** 2))), "seasons": nxt})
                if len(comps) == 6:
                    break
        gl = [{"date": str(r["game_date"]), "opp": r["opp"], "min": r["min"], "pts": r["pts"], "reb": r["reb"],
               "ast": r["ast"], "pm": r["pm"], "dnp": r["dnp"]} for r in logs.get(x["id"], [])][-20:]
        detail = {**x, "history": h, "comps": comps, "game_log": gl,
                  "profile": [{"key": k, "label": lbl, "group": g, "better": b} for k, lbl, g, b in PROFILE]}
        _write(OUT / f"{x['slug']}.json", {"run": run["run"], "player": detail})
        index.append({k: x.get(k) for k in ("id", "slug", "name", "team", "team_name", "team_color", "pos", "jersey", "country",
                                             "country_code", "gp", "gp65", "p65",
                                             "mpg", "ppg", "rpg", "apg", "spg", "bpg", "ts", "impact", "war", "proj_war", "awards",
                                             "can_miss", "ineligible_65", "injury", "games_left", "max_gp", "min", "stocks100",
                                             "team_drtg", "d_ppg", "d_impact", "bench_share", "rookie", "gs")})
    _write(OUT / "index.json", {"run": run["run"], "players": index})
    # Each team's five best players by WAR, for the team panel (so it needn't load the whole index).
    top: dict[str, list] = {}
    for x in sorted(index, key=lambda x: -x["war"]):
        if len(top.setdefault(x["team"], [])) < 5:
            top[x["team"]].append({k: x[k] for k in ("id", "slug", "name", "jersey", "team_color", "country", "country_code",
                                                     "ppg", "impact", "war")})
    _write(OUT / "top-by-team.json", top)

    from .models.awards import AWARDS, load_models
    fitted = load_models()

    healthy = run.get("healthy") or {}
    today = _morning(run["run"])
    snaps = award_snapshots(fitted, AWARDS, before=today)
    latest = {"run": run["run"], "date": today, "awards": _award_meta(index, fitted, AWARDS, healthy), "snapshots": snaps}
    _write(AW / "latest.json", latest)
    # The injury toggle's "everyone stays healthy" odds, for the players the award tables show.
    shown = {i for a in latest["awards"].values() for i in a["ids"]}
    _write(AW / "healthy.json", {"run": run["run"], "players": {i: healthy[i] for i in shown if i in healthy}})
    _write(AW / "history.json", award_history())
    return {"players": len(index), "files": len(index) + 5 + len(snaps)}


def _odds(v) -> float:
    return v["any"] if isinstance(v, dict) else v


def _award_meta(players: list, fitted: dict, awards: dict, healthy: dict | None = None) -> dict:
    """Each award's table: its labels and rules, and the ids of the leading candidates."""
    out = {}
    for key, spec in awards.items():
        if key not in fitted:
            continue
        n = 20 if spec["picks"] == 1 else max(25, min(40, 2 * spec["picks"]))
        kind = "single" if spec["picks"] == 1 else ("select" if len(spec["groups"]) == 1 else "teams")
        top = lambda src: [x["id"] for x in sorted(players, key=lambda x: -_odds(src(x).get(key, 0)))[:n]]
        ids = top(lambda x: x["awards"])
        if healthy:   # plus anyone who'd lead if everyone stayed healthy
            ids += top(lambda x: healthy.get(x["id"], {}).get("awards", {}))
        out[key] = {"label": spec["label"], "short": spec["short"], "kind": kind, "spots": spec["picks"],
                    "teams": len(spec["groups"]) if spec["picks"] > 1 else 0, "rules": spec["rules"],
                    "confidence": spec.get("confidence", "normal"), "ids": list(dict.fromkeys(ids))}
    return out


# The fields the award tables read, for the dated snapshots (the full index row is much larger).
SNAP_FIELDS = ("id", "slug", "name", "team", "team_name", "team_color", "jersey", "country", "country_code", "gp", "gp65", "p65",
               "mpg", "ppg", "rpg", "apg", "impact", "war", "awards", "can_miss", "ineligible_65", "games_left", "stocks100",
               "team_drtg", "d_ppg", "d_impact", "bench_share")


def _morning(run: dict) -> str:
    """The morning a run forecasts from: a replay's as_of, else the ET date the live run was made
    (a late-evening run is still that day's, not tomorrow's as its UTC date would say)."""
    if run["as_of"]:
        return run["as_of"]
    return str(datetime.fromisoformat(run["forecast_ts"]).astimezone(ZoneInfo("America/New_York")).date())


def _daily_runs(replays_only: bool = False) -> dict[str, dict]:
    """One player run per day (the newest), keyed by the morning it forecasts from. The live run counts as today."""
    days: dict[str, dict] = {}
    for f in (FORECASTS / "players").glob("*/players.json"):
        doc = json.loads(f.read_text())
        if replays_only and not doc["run"]["replay"]:
            continue
        d = _morning(doc["run"])
        if d in days and days[d]["run"]["forecast_ts"] >= doc["run"]["forecast_ts"]:
            continue
        days[d] = doc
    return days


def award_snapshots(fitted: dict, awards: dict, before: str) -> list[str]:
    """awards/snapshots/<date>.json: the award tables as they stood each earlier morning (from replays),
    for the date picker and "change since" arrows. Mornings from `before` on are the live table's. Returns the dates written."""
    days = _daily_runs(replays_only=True)
    out = AW / "snapshots"
    dates = sorted(d for d in days if d < before)
    for d in dates:
        doc = days[d]
        meta = _award_meta(doc["players"], fitted, awards)
        shown = {i for a in meta.values() for i in a["ids"]}
        rows = []
        for x in doc["players"]:
            if x["id"] not in shown:
                continue
            team = BY_ABBR[x["team"]]
            rows.append({k: x.get(k) for k in SNAP_FIELDS} | {"team_name": team.name, "team_color": team.color})
        # Everyone else with a real chance at anything: a later riser's "change since" needs where he started.
        rnd = lambda v: {k: round(z, 4) for k, z in v.items()} if isinstance(v, dict) else round(v, 4)
        # (awards he had under a 0.1% chance at are left out and read as 0)
        odds = {x["id"]: {k: rnd(v) for k, v in x["awards"].items() if _odds(v) >= 0.001} for x in doc["players"] if x["id"] not in shown}
        odds = {i: o for i, o in odds.items() if o}
        _write(out / f"{d}.json", {"run": doc["run"], "awards": meta, "players": rows, "odds": odds})
    if out.exists():
        for f in out.glob("*.json"):
            if f.stem not in dates:
                f.unlink()
    return dates


def award_history() -> dict:
    """Daily odds per award (replays, with the latest live run as today) for the race charts.
    Team awards store the chance of making any team."""
    days = _daily_runs()
    dates = sorted(days)
    val = lambda v: v["any"] if isinstance(v, dict) else v
    keys = sorted({k for doc in days.values() for x in doc["players"] for k in x["awards"]})
    thresh = {k: (0.02 if all(not isinstance(x["awards"].get(k), dict) for x in days[dates[-1]]["players"][:5]) else 0.25) for k in keys}
    series = {}
    for i, d in enumerate(dates):
        for x in days[d]["players"]:
            for k, v in x["awards"].items():
                if val(v) < thresh[k] and x["id"] not in series.get(k, {}):
                    continue
                s = series.setdefault(k, {}).setdefault(x["id"], {"name": x["name"], "team": x["team"], "values": [None] * len(dates)})
                s["values"][i] = val(v)
                s["team"] = x["team"]
    return {"dates": dates, "awards": series}
