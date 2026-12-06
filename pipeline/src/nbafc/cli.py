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

from .paths import DATA, FORECASTS, LOGS, RAW, WEB_DATA

SEASON = 2027
OPENING_NIGHT = date(2026, 10, 20)
MODELS = ("elo", "blend")
LIVE_SIMS = 50_000
REPLAY_SIMS = 10_000
SEED = 20262027


def cmd_ingest(args) -> dict:
    from .ingest.espn import fetch_injuries, fetch_scoreboards, log_run
    t = time.time()
    today = date.today()
    start = date(2014, 10, 1) if args.full else date(today.year, today.month, 1) - timedelta(days=40)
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
            # Presentation metadata (team colours) comes from the current team table, so a
            # palette fix applies to every published date. The stored run itself is untouched.
            from .teams import BY_ABBR
            for t in snap.get("teams", []):
                if t.get("abbr") in BY_ABBR:
                    t["color"] = BY_ABBR[t["abbr"]].color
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
    for name in ("elo_params", "model_b", "season_calibration", "fte_comparison"):
        p = DATA / "models" / f"{name}.json"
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


def cmd_update(args) -> None:
    """Full pipeline. On failure the previously published files are left untouched
    and status.json records the error, so the site keeps serving the last valid
    forecast with its timestamp."""
    stages = [("ingest", cmd_ingest), ("normalize", cmd_normalize), ("forecast", cmd_forecast),
              ("backfill", cmd_backfill), ("publish", cmd_publish)]
    LOGS.mkdir(parents=True, exist_ok=True)
    for name, fn in stages:
        t = time.time()
        try:
            fn(args)
        except Exception:
            err = traceback.format_exc()
            _record_failure(name, err)
            with open(LOGS / "pipeline.jsonl", "a") as f:
                f.write(json.dumps({"stage": name, "status": "error", "error": err[-2000:], "at": datetime.now(timezone.utc).isoformat()}) + "\n")
            print(err, file=sys.stderr)
            raise SystemExit(1)
        with open(LOGS / "pipeline.jsonl", "a") as f:
            f.write(json.dumps({"stage": name, "status": "ok", "duration_s": round(time.time() - t, 2), "at": datetime.now(timezone.utc).isoformat()}) + "\n")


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
    p = sub.add_parser("forecast"); p.add_argument("--sims", type=int, default=LIVE_SIMS); p.set_defaults(fn=cmd_forecast)
    p = sub.add_parser("backfill-history"); p.add_argument("--sims", type=int, default=REPLAY_SIMS)
    p.add_argument("--step", type=int, default=1); p.set_defaults(fn=cmd_backfill)
    sub.add_parser("publish").set_defaults(fn=cmd_publish)
    sub.add_parser("fit").set_defaults(fn=cmd_fit)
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
