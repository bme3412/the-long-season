"""nbafc command line.

  nbafc update            ingest -> normalize -> forecast (both models) -> publish
  nbafc backfill-history  replay forecasts for every date since opening night
  nbafc fit               refit Elo + Model B + season calibration (slow-ish)
  nbafc publish           copy latest snapshots + history to web/public/data
"""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone

import polars as pl

from .paths import DATA, FORECASTS, LOGS, NORMALIZED, RAW, WEB_DATA

SEASON = 2027
OPENING_NIGHT = date(2026, 10, 20)
MODELS = ("elo", "blend")
LIVE_SIMS = 50_000
REPLAY_SIMS = 10_000
REPLAY_PLAYER_SIMS = 4000
SEED = 20262027


def cmd_ingest(args) -> dict:
    from .ingest.espn import fetch_injuries, fetch_scoreboards, log_run
    t = time.time()
    today = date.today()
    # normalize rebuilds games.parquet from every raw month on disk, so all of history must be there.
    # CI keeps raw data in a cache; when that cache is new or evicted, download every season again.
    have_history = (RAW / "espn" / "scoreboard" / "201410.json.gz").exists()
    full = args.full or not have_history
    start = date(2014, 10, 1) if full else date(today.year, today.month, 1) - timedelta(days=40)
    r = fetch_scoreboards(start, date(SEASON, 6, 30), refresh_all=False)
    try:
        inj = fetch_injuries()
    except Exception as e:  # injuries are informational; never block a forecast
        inj = {"error": repr(e)}
    log_run("ingest", "ok", {"scoreboard": r, "injuries": inj}, t)
    return r


def cmd_normalize(args) -> dict:
    from .normalize import build
    return build()


def _latest_fetch() -> str | None:
    p = RAW / "espn" / "scoreboard" / f"{date.today():%Y%m}.json.gz"
    if p.exists():
        return json.loads(gzip.decompress(p.read_bytes())).get("_fetched_at")
    return None


def cmd_forecast(args) -> list[dict]:
    from .features import load_games
    from .forecast import SIGMA_GAME, run_forecast
    from .state import build
    games = load_games()
    vm = build(games, SEASON, None, SIGMA_GAME)
    out = []
    for m in MODELS:
        s = run_forecast(games, SEASON, None, m, args.sims, SEED, fetched_at=_latest_fetch(), views_meta=vm)
        print(f"{m}: {s['run']['run_id']}  {s['run']['duration_s']}s")
        out.append(s)
    return out


def cmd_backfill(args) -> None:
    from .features import load_games
    from .forecast import SIGMA_GAME, run_forecast
    from .state import build
    games = load_games()
    last = games.filter(pl.col("season") == SEASON, pl.col("status") == "final")["game_date"].max()
    d = OPENING_NIGHT
    while d <= last:
        vm = build(games, SEASON, d, SIGMA_GAME)
        for m in MODELS:
            s = run_forecast(games, SEASON, d, m, args.sims, SEED, views_meta=vm)
        print(d, s["run"]["completed_games"], flush=True)
        d += timedelta(days=args.step)


def _runs(model: str) -> list[dict]:
    out = []
    for p in sorted((FORECASTS / model).glob("*/forecast.json")):
        out.append({"path": p, "id": p.parent.name})
    return out


def cmd_publish(args) -> dict:
    """Assemble the static data contract for the web app:
       latest-<model>.json, history-<model>.json, snapshots/<model>/<date>.json,
       evaluation.json, status.json, injuries.json"""
    from .forecast import PIPELINE_VERSION
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    status = {"published_at": datetime.now(timezone.utc).isoformat(), "pipeline_version": PIPELINE_VERSION, "models": {}}
    for m in MODELS:
        replays, live = {}, []
        for r in _runs(m):
            snap = json.loads(r["path"].read_text())
            # Presentation metadata (team colours, logo paths) comes from the current team table, so a
            # palette fix applies to every published date. The stored run itself is untouched.
            from .teams import BY_ABBR
            for t in snap.get("teams", []):
                if t.get("abbr") in BY_ABBR:
                    t["color"] = BY_ABBR[t["abbr"]].color
                    t["logo"] = f"/logos/{t['abbr'].lower()}.png"   # logos are hosted by the site
            run = snap["run"]
            if run["season"] != SEASON:
                continue
            if run["replay"]:
                prev = replays.get(run["as_of"])
                if prev is None or run["forecast_ts"] > prev["run"]["forecast_ts"]:
                    replays[run["as_of"]] = snap
            else:
                live.append(snap)
        if not live:
            raise SystemExit(f"no live forecast for {m}; run `nbafc forecast` first")
        latest = max(live, key=lambda s: s["run"]["forecast_ts"])
        snapdir = WEB_DATA / "snapshots" / m
        snapdir.mkdir(parents=True, exist_ok=True)
        for d, s in replays.items():
            (snapdir / f"{d}.json").write_text(json.dumps(s, separators=(",", ":")))
        (WEB_DATA / f"latest-{m}.json").write_text(json.dumps(latest, separators=(",", ":")))
        # Time series for charts: replays by date, then the live run as the final point
        series = sorted(replays.values(), key=lambda s: s["run"]["as_of"])
        live_date = (date.fromisoformat(latest["run"]["last_completed_date"]) + timedelta(days=1)).isoformat()
        series = [s for s in series if s["run"]["as_of"] < live_date] + [latest]
        hist = {"model": m, "dates": [], "teams": {}}
        for s in series:
            hist["dates"].append(s["run"]["as_of"] or live_date)
            for t in s["teams"]:
                h = hist["teams"].setdefault(t["abbr"], {k: [] for k in ("p_champ", "p_playoffs", "p_finals", "proj_w", "rating", "w", "l")})
                for k in h:
                    h[k].append(t[k])
        (WEB_DATA / f"history-{m}.json").write_text(json.dumps(hist, separators=(",", ":")))
        status["models"][m] = {"run_id": latest["run"]["run_id"], "forecast_ts": latest["run"]["forecast_ts"],
                               "data_cutoff": latest["run"]["data_cutoff"], "snapshots": sorted(replays)}
    # evaluation bundle
    ev = {}
    for name in ("elo_params", "model_b", "season_calibration", "player_rating", "awards", "model_c"):
        p = DATA / "models" / f"{'model_c_eval' if name == 'model_c' else name}.json"
        if p.exists():
            ev[name] = json.loads(p.read_text())
    (WEB_DATA / "evaluation.json").write_text(json.dumps(ev, separators=(",", ":")))
    # injuries (informational; not used by v1 models)
    inj_files = sorted((RAW / "espn" / "injuries").glob("*.json.gz"))
    if inj_files:
        raw = json.loads(gzip.decompress(inj_files[-1].read_bytes()))
        from .teams import BY_ESPN_ID
        injuries = {"fetched_at": raw.get("_fetched_at"), "teams": {}}
        for team in raw.get("injuries", []):
            tm = BY_ESPN_ID.get(str(team.get("id")))
            if not tm:
                continue
            # Structured fields only. ESPN's short/long comments are licensed news prose
            # and are deliberately not republished.
            injuries["teams"][tm.abbr] = [
                {"player": i.get("athlete", {}).get("displayName"), "status": i.get("status"),
                 "injury": _injury_label(i.get("details") or {}),
                 "return_date": (i.get("details") or {}).get("returnDate"), "date": i.get("date")}
                for i in team.get("injuries", [])
            ]
        (WEB_DATA / "injuries.json").write_text(json.dumps(injuries, separators=(",", ":")))
    # carry last error forward so the UI can show a stale-data banner
    sp = WEB_DATA / "status.json"
    status["last_error"] = None
    sp.write_text(json.dumps(status, indent=1))
    return status


def _injury_label(d: dict) -> str | None:
    """'Left shoulder bruise' from ESPN's structured injury fields."""
    parts = [d.get("side"), d.get("type"), d.get("detail")]
    parts = [str(x).strip() for x in parts if x and str(x).strip().lower() not in ("not specified", "other")]
    if not parts:
        return None
    label = " ".join(parts).lower()
    return label[0].upper() + label[1:]


def _record_failure(stage: str, err: str) -> None:
    sp = WEB_DATA / "status.json"
    status = json.loads(sp.read_text()) if sp.exists() else {}
    status["last_error"] = {"stage": stage, "at": datetime.now(timezone.utc).isoformat(), "error": err[-2000:]}
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(status, indent=1))


WAVE_GAP_MIN = 90   # while games are still in progress, publish at most this often


def cmd_check(args) -> bool:
    """Is there anything new to forecast? Two scoreboard requests (yesterday and today, ET).

    Runs the update when a game has gone final that games.parquet doesn't have yet. While other
    games are still being played, it waits until either they finish or WAVE_GAP_MIN minutes have
    passed since the last publish, so a full slate gives an update per wave of finals, not per game.
    Prints `run=true|false` (appended to $GITHUB_OUTPUT when set)."""
    import os
    from zoneinfo import ZoneInfo

    import httpx

    from .ingest.espn import BASE, HEADERS, _get
    from .normalize import STATUS
    today_et = datetime.now(ZoneInfo("America/New_York")).date()
    events = []
    with httpx.Client(headers=HEADERS) as client:
        for d in (today_et - timedelta(days=1), today_et):
            events += _get(client, f"{BASE}/scoreboard", {"dates": f"{d:%Y%m%d}"}).get("events", [])
    status = {ev["id"]: STATUS.get(ev["competitions"][0]["status"]["type"]["name"]) for ev in events}
    known = set(pl.read_parquet(NORMALIZED / "games.parquet").filter(pl.col("status") == "final")["game_id"].cast(pl.Utf8))
    new_finals = [g for g, s in status.items() if s == "final" and g not in known]
    playing = [g for g, s in status.items() if s == "in_progress"]
    sp = WEB_DATA / "status.json"
    published = datetime.fromisoformat(json.loads(sp.read_text())["published_at"]) if sp.exists() else None
    since = (datetime.now(timezone.utc) - published).total_seconds() / 60 if published else float("inf")
    run = bool(new_finals) and (not playing or since >= WAVE_GAP_MIN)
    print(f"new finals {len(new_finals)}, in progress {len(playing)}, last publish {since:.0f} min ago -> run={str(run).lower()}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"run={str(run).lower()}\n")
    return run


def cmd_update(args) -> None:
    """Full pipeline. On failure the previously published files are left untouched
    and status.json records the error, so the site keeps serving the last valid
    forecast with its timestamp."""
    # (name, function, required). Player stages are optional: on failure the team forecast still runs and
    # publishes (Model C then falls back to the box scores already on disk, or to Model B).
    stages = [("ingest", cmd_ingest, True), ("normalize", cmd_normalize, True), ("players_ingest", cmd_players_ingest, False),
              # Replays always run at REPLAY_SIMS: --sims sets the live run only. The sim count is part of a
              # snapshot's id, so passing the live count here re-simulates every past date.
              ("forecast", cmd_forecast, True), ("backfill", lambda a: cmd_backfill(argparse.Namespace(**{**vars(a), "sims": REPLAY_SIMS})), True), ("publish", cmd_publish, True),
              ("players", cmd_players, False)]
    LOGS.mkdir(parents=True, exist_ok=True)
    warnings = []
    for name, fn, required in stages:
        t = time.time()
        try:
            out = fn(args)
            status, err = "ok", None
            if isinstance(out, dict) and out.get("warning"):
                warnings.append({"stage": name, "message": out["warning"]})
        except Exception:
            err = traceback.format_exc()
            print(err, file=sys.stderr)
            status = "error"
            if required:
                _record_failure(name, err)
            else:   # optional stage: the forecast still publishes, but say so
                warnings.append({"stage": name, "message": err.strip().splitlines()[-1][:300]})
        with open(LOGS / "pipeline.jsonl", "a") as f:
            f.write(json.dumps({"stage": name, "status": status, "required": required, "error": err[-2000:] if err else None,
                                "duration_s": round(time.time() - t, 2), "at": datetime.now(timezone.utc).isoformat()}) + "\n")
        if status == "error" and required:
            raise SystemExit(1)
    _record_warnings(warnings)
    pruned = prune_live_runs()
    if pruned:
        print(f"pruned {pruned} superseded live runs")


def _record_warnings(warnings: list[dict]) -> None:
    """Optional-stage problems: listed in status.json for the site and annotated on the Actions run."""
    for w in warnings:
        print(f"::warning title=nbafc {w['stage']}::{w['message']}")
    sp = WEB_DATA / "status.json"
    if sp.exists():
        status = json.loads(sp.read_text())
        status["warnings"] = [{**w, "at": datetime.now(timezone.utc).isoformat()} for w in warnings]
        sp.write_text(json.dumps(status, indent=1))


def prune_live_runs() -> int:
    """Delete live runs superseded later the same day (UTC). Nothing reads them: publish uses the
    newest live run, and the history charts use replays plus the newest run of each day."""
    removed = 0
    for model in (*MODELS, "players"):
        name = "players.json" if model == "players" else "forecast.json"
        newest: dict[str, tuple[str, Path]] = {}
        stale = []
        for f in (FORECASTS / model).glob(f"*/{name}"):
            run = json.loads(f.read_text())["run"]
            if run.get("replay"):
                continue
            day, ts = run["forecast_ts"][:10], run["forecast_ts"]
            if day in newest and newest[day][0] >= ts:
                stale.append(f.parent)
                continue
            if day in newest:
                stale.append(newest[day][1])
            newest[day] = (ts, f.parent)
        for d in stale:
            shutil.rmtree(d)
            removed += 1
    return removed


def cmd_social(args) -> None:
    """Draft social posts from the latest published forecast (no effect on the forecast)."""
    from .social import run
    doc = run(use_ai=not args.no_ai)
    w = doc["writer"]
    print(f"{len(doc['stories'])} stories · writer: {w['model'] or 'templates'}"
          + (f" (error: {w['error']})" if w["error"] else "")
          + (f" · rejected drafts: {sum(len(v) for v in w['rejected'].values())}" if w["rejected"] else ""))
    if args.issue_body:
        from pathlib import Path
        from .social.issue import render
        title, body = render()
        Path(args.issue_body).write_text(body)
        Path(args.issue_body + ".title").write_text(title)
    for s in doc["stories"]:
        print(f"\n[{s['kind']}] {s['angle']}")
        for p in s["posts"]:
            print(f"  ({p['style']}, {len(p['text'])}) {p['text']}")


def cmd_players_ingest(args) -> dict:
    """Box scores for newly final games, bios for this season's players, then player tables."""
    from . import normalize_players
    from .ingest.espn import fetch_allstar, fetch_athletes, fetch_awards, fetch_boxscores, log_run
    t = time.time()
    # Past seasons are committed as normalized partitions; only this season's box scores are fetched daily.
    g = pl.read_parquet(NORMALIZED / "games.parquet").filter((pl.col("status") == "final") & (pl.col("season") == SEASON))
    games = [(r["season"], r["game_id"]) for r in g.select("season", "game_id").iter_rows(named=True)]
    # Games from the last two days get one more fetch 12 hours after tip-off, after overnight stat corrections.
    recent = g.filter(pl.col("game_date") >= date.today() - timedelta(days=2))
    refresh = {r["game_id"]: r["start_utc"].replace(tzinfo=timezone.utc) + timedelta(hours=12)
               for r in recent.select("game_id", "start_utc").iter_rows(named=True)}
    box = fetch_boxscores(games, progress_every=0, refresh_after=refresh)
    fetch_awards(list(range(2015, SEASON)))
    try:
        fetch_allstar()
    except Exception as e:  # All-Star rosters are optional input; never block the player stage
        print(f"all-star rosters skipped: {e}", file=sys.stderr)
    info = normalize_players.build(seasons=[SEASON])
    pg = normalize_players.load_player_games()
    ath = fetch_athletes(pg.filter(pl.col("season") == SEASON)["player_id"].unique().to_list())
    info = normalize_players.build(seasons=[SEASON]) if ath["fetched"] else info
    log_run("players_ingest", "ok" if not box["failed"] else "partial", {"boxscores": {k: v for k, v in box.items() if k != "failures"},
                                                                         "athletes": ath["fetched"]}, t)
    if box["failed"]:
        info["warning"] = f"{len(box['failed'])} box scores failed to download (retried next run), e.g. {box['failed'][0]}"
    return info


def cmd_players(args) -> dict:
    """Live player forecast (coupled to the latest team sims), missing daily replays, then publish."""
    from . import players as P
    from .publish_players import publish
    wins, team_run = P._latest_team_sims("blend")
    doc = P.run(SEASON, team_wins=wins, team_run=team_run)
    print(f"players: {doc['run']['run_id']}")
    from .models import awards as A
    from .models.players import load_params
    cfg = P.config_hash(A.load_models(), load_params(), REPLAY_PLAYER_SIMS)
    have = set()
    log = FORECASTS / "players" / "runs.jsonl"
    if log.exists():
        for line in log.read_text().splitlines():
            r = json.loads(line)
            if r.get("as_of") and r.get("config") == cfg:
                have.add(r["as_of"])
    g = pl.read_parquet(NORMALIZED / "games.parquet")
    last = g.filter(pl.col("season") == SEASON, pl.col("status") == "final")["game_date"].max()
    d = OPENING_NIGHT + timedelta(days=7)          # a week of games before the first replay
    # Replays (results known before each morning) run through the day after the last final game, so the
    # race history compares like with like: every point uses the same method, including today's.
    while d <= last + timedelta(days=1):
        if d.isoformat() not in have:
            P.run(SEASON, as_of=d, n=REPLAY_PLAYER_SIMS, team_wins=P.team_sims_for(SEASON, d), team_run=f"replay-{d}")
        d += timedelta(days=1)
    return publish(SEASON)


def cmd_fit_players(args) -> None:
    from .models import awards as A
    from .models import players as R
    p = R.fit()
    print("rating:", p.fit_report["chosen"], {k: p.fit_report[k] for k in p.fit_report if k not in ("grid", "chosen")})
    pg = R.load()
    games = pl.read_parquet(NORMALIZED / "games.parquet")
    aw = pl.read_parquet(NORMALIZED / "awards.parquet")
    out = A.fit_all(pg, p, games, aw, list(range(2016, SEASON)))
    for k, v in out.items():
        print(k, v["theta"], v["backtest"]["mean"], "beats baseline:", v["backtest"]["beats_baseline"])


def cmd_fit(args) -> None:
    from . import calibrate
    from .backtest import compare_538, fit_elo, fit_model_b
    from .features import add_rest, load_games
    from .models.elo import EloParams, run
    fit_elo()
    out, _, _ = run(add_rest(load_games()), EloParams.load())
    (DATA / "models" / "fte_comparison.json").write_text(json.dumps(compare_538(out), indent=2))
    fit_model_b()
    calibrate.run()


def main() -> None:
    ap = argparse.ArgumentParser(prog="nbafc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest"); p.add_argument("--full", action="store_true"); p.set_defaults(fn=cmd_ingest)
    sub.add_parser("normalize").set_defaults(fn=cmd_normalize)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    p = sub.add_parser("forecast"); p.add_argument("--sims", type=int, default=LIVE_SIMS); p.set_defaults(fn=cmd_forecast)
    p = sub.add_parser("backfill-history"); p.add_argument("--sims", type=int, default=REPLAY_SIMS)
    p.add_argument("--step", type=int, default=1); p.set_defaults(fn=cmd_backfill)
    sub.add_parser("publish").set_defaults(fn=cmd_publish)
    sub.add_parser("fit").set_defaults(fn=cmd_fit)
    sub.add_parser("players-ingest").set_defaults(fn=cmd_players_ingest)
    sub.add_parser("players").set_defaults(fn=cmd_players)
    sub.add_parser("fit-players").set_defaults(fn=cmd_fit_players)
    p = sub.add_parser("social"); p.add_argument("--no-ai", action="store_true")
    p.add_argument("--issue-body", help="also write the daily GitHub issue body (markdown) to this path")
    p.set_defaults(fn=cmd_social)
    p = sub.add_parser("update"); p.add_argument("--full", action="store_true")
    p.add_argument("--sims", type=int, default=LIVE_SIMS); p.add_argument("--step", type=int, default=1)
    p.set_defaults(fn=cmd_update)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
