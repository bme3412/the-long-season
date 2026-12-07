"""Forecast runs: simulate, aggregate, and write an immutable snapshot.

Layout (never overwritten):
  data/forecasts/<model>/<run_id>/forecast.json   full snapshot consumed by the web app
  data/forecasts/<model>/<run_id>/sims.npz        compact per-sim arrays (wins, seed, round)
  data/forecasts/runs.jsonl                       append-only registry (forecast_runs)
run_id = <as_of or cutoff date>__<data hash>__<config hash>, so re-running on identical
inputs is a no-op (dedup) and any change in data or parameters creates a new run.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from .paths import FORECASTS
from .simulate.engine import SimConfig, SimResult, simulate
from .state import build
from .teams import ABBRS, BY_ABBR, INDEX

ET = ZoneInfo("America/New_York")

PIPELINE_VERSION = "0.1.0"
LOGO = "/logos/{}.png"   # served by the site (web/public/logos), 256px
SIGMA_GAME = 13.19
SIGMA_TEAM = {"elo": 0.0, "blend": 2.25}   # set from season_calibration.json (see MODEL_METHODOLOGY.md)


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:10]


def _records(done: pl.DataFrame):
    rec = {t: {"w": 0, "l": 0, "hw": 0, "hl": 0, "aw": 0, "al": 0, "pf": 0, "pa": 0, "seq": []} for t in ABBRS}
    for h, a, hs, as_ in done.sort("start_utc").select("home", "away", "home_score", "away_score").iter_rows():
        hw = hs > as_
        rec[h]["w" if hw else "l"] += 1
        rec[a]["l" if hw else "w"] += 1
        rec[h]["hw" if hw else "hl"] += 1
        rec[a]["al" if hw else "aw"] += 1
        rec[h]["pf"] += hs; rec[h]["pa"] += as_
        rec[a]["pf"] += as_; rec[a]["pa"] += hs
        rec[h]["seq"].append(1 if hw else 0)
        rec[a]["seq"].append(0 if hw else 1)
    return rec


def aggregate(view, sch, meta, r: SimResult, cfg: SimConfig) -> dict:
    S = cfg.n_sims
    rec = _records(meta["done_frame"])
    wins = r.wins.astype(np.int64)
    rounds = r.round
    p_po = (rounds >= 1).mean(0)
    teams = []
    for i, t in enumerate(ABBRS):
        tm = BY_ABBR[t]
        w = wins[:, i]
        hist = np.bincount(w, minlength=83)[:83] / S
        seedp = np.bincount(r.seed[:, i].astype(np.int64), minlength=16)[1:16] / S
        # remaining strength of schedule: mean base rating of remaining opponents
        opp = np.concatenate([sch.rem_a[sch.rem_h == i], sch.rem_h[sch.rem_a == i]])
        rr = rec[t]
        last10 = rr["seq"][-10:]
        teams.append({
            "abbr": t, "name": tm.name, "location": tm.location, "conf": tm.conference, "div": tm.division,
            "color": tm.color, "logo": LOGO.format(tm.abbr.lower()),
            "w": rr["w"], "l": rr["l"], "home": f'{rr["hw"]}-{rr["hl"]}', "away": f'{rr["aw"]}-{rr["al"]}',
            "last10": f"{sum(last10)}-{len(last10) - sum(last10)}",
            "pts_diff_pg": round((rr["pf"] - rr["pa"]) / max(1, rr["w"] + rr["l"]), 2),
            "rating": round(float(view.display_rating[i]), 2),
            "rating_pts": round(float(view.rating[i]), 2),
            "off": None if view.off is None else round(float(view.off[i]), 2),
            "def": None if view.deff is None else round(float(view.deff[i]), 2),
            "proj_w": round(float(w.mean()), 2),
            "proj_l": round(float(82 - w.mean()), 2) if True else None,
            "win_p10": int(np.percentile(w, 10)), "win_p50": int(np.percentile(w, 50)), "win_p90": int(np.percentile(w, 90)),
            "win_p025": int(np.percentile(w, 2.5)), "win_p975": int(np.percentile(w, 97.5)),
            "win_hist": [round(float(x), 5) for x in hist],
            "seed_probs": [round(float(x), 5) for x in seedp],
            "p_top6": round(float((r.seed[:, i] <= 6).mean()), 5),
            "p_playin": round(float(r.playin[:, i].mean()), 5),
            "p_playoffs": round(float(p_po[i]), 5),
            "p_r2": round(float((rounds[:, i] >= 2).mean()), 5),
            "p_cf": round(float((rounds[:, i] >= 3).mean()), 5),
            "p_finals": round(float((rounds[:, i] >= 4).mean()), 5),
            "p_champ": round(float((rounds[:, i] == 5).mean()), 5),
            "sos_remaining": round(float(view.rating[opp].mean()), 2) if len(opp) else None,
            "games_remaining": int(len(opp)),
            # estimated points per game currently lost to players ruled out (player model, live runs only)
            "injury_pts": meta.get("injury_pts", {}).get(t) if view.key == "blend" else None,
        })
    # Playoff pathways: most likely opponents per round
    names = ["First round", "Second round", "Conference finals", "Finals"]
    for i, t in enumerate(teams):
        paths = []
        for rd in range(4):
            row = r.matchups[rd, i] / S
            top = np.argsort(-row)[:4]
            paths.append({"round": names[rd], "opponents": [{"abbr": ABBRS[o], "p": round(float(row[o]), 4)} for o in top if row[o] >= 0.005]})
        t["pathways"] = paths

    # Game importance: swing in every team's playoff odds between the two outcomes
    rem = meta["rem_frame"]
    gid_to_row = {g: k for k, g in enumerate(rem["game_id"].to_list())}
    upcoming = []
    po = rounds >= 1
    ch = rounds == 5
    for k, gid in enumerate(r.tracked_ids):
        if gid.startswith("slot:"):
            continue
        hw = r.tracked_home_win[:, k]
        n1, n0 = hw.sum(), (~hw).sum()
        if n1 < 50 or n0 < 50:
            continue
        d_po = po[hw].mean(0) - po[~hw].mean(0)
        d_ch = ch[hw].mean(0) - ch[~hw].mean(0)
        row = rem.row(gid_to_row[gid], named=True)
        hi, ai = INDEX[row["home"]], INDEX[row["away"]]
        upcoming.append({
            "game_id": gid, "date": str(row["game_date"]), "start_utc": row["start_utc"].isoformat(),
            "home": row["home"], "away": row["away"], "note": row["note"],
            "p_home": round(float(view.game_prob[k]), 4),
            "home_po_if_win": round(float(po[hw, hi].mean()), 4), "home_po_if_loss": round(float(po[~hw, hi].mean()), 4),
            "away_po_if_win": round(float(po[~hw, ai].mean()), 4), "away_po_if_loss": round(float(po[hw, ai].mean()), 4),
            "importance": round(float(np.abs(d_po).sum()), 4),
            "champ_swing": round(float(np.abs(d_ch).sum()), 4),
            "most_affected": [{"abbr": ABBRS[j], "d_po": round(float(d_po[j]), 4)} for j in np.argsort(-np.abs(d_po))[:4]],
        })
    return {"teams": teams, "upcoming": upcoming}


def data_quality(meta, games: pl.DataFrame) -> dict:
    checks = []
    done = meta["done_frame"]
    checks.append({"check": "completed games have scores", "ok": bool(done["home_score"].null_count() == 0)})
    checks.append({"check": "unresolved schedule slots", "ok": True, "detail": meta["unresolved_slots"]})
    status = "ok" if all(c["ok"] for c in checks) else "degraded"
    return {"status": status, "checks": checks}


def run_forecast(games: pl.DataFrame, season: int, as_of: date | None, model: str, n_sims: int, seed: int,
                 fetched_at: str | None = None, write: bool = True, views_meta=None) -> dict:
    t0 = time.time()
    views, meta = views_meta or build(games, season, as_of, SIGMA_GAME)
    view, sch = views[model]
    cfg = SimConfig(n_sims=n_sims, seed=seed, sigma_game=SIGMA_GAME, sigma_team=SIGMA_TEAM[model],
                    dyn_k=view.dyn_k, elo_per_point=view.elo_per_point, hca_playoff=view.hca_playoff)
    data_hash = _hash([meta["done_frame"].select("game_id", "home_score", "away_score").rows(),
                       meta["rem_frame"].select("game_id", "home", "away", "game_date").rows()])
    cfg_hash = _hash([cfg.__dict__, view.params, view.version, PIPELINE_VERSION])
    label_date = str(as_of) if as_of else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    run_id = f"{label_date}__{data_hash}__{cfg_hash}"
    out_dir = FORECASTS / model / run_id
    if write and out_dir.exists():
        return json.loads((out_dir / "forecast.json").read_text())  # dedup: identical inputs
    r = simulate(view.rating, sch, cfg)
    body = aggregate(view, sch, meta, r, cfg)
    snapshot = {
        "run": {
            "run_id": run_id, "model": model, "model_label": view.label, "model_version": view.version,
            "pipeline_version": PIPELINE_VERSION,
            "forecast_ts": datetime.now(timezone.utc).isoformat(),
            # Replays know results through the previous day: the cutoff is midnight Eastern (EDT or EST).
            "data_cutoff": fetched_at if as_of is None else datetime.combine(as_of, datetime.min.time(), ET).isoformat(),
            "as_of": str(as_of) if as_of else None, "replay": as_of is not None,
            "last_completed_date": meta["last_completed_date"],
            "season": season, "season_label": f"{season - 1}-{str(season)[2:]}",
            "n_sims": n_sims, "seed": seed, "sigma_team": cfg.sigma_team, "sigma_game": cfg.sigma_game,
            "dyn_k": cfg.dyn_k, "params": view.params, "rating_label": view.rating_label,
            "completed_games": meta["completed_games"], "remaining_games": meta["remaining_games"],
            "unresolved_slots": meta["unresolved_slots"],
            "data_quality": data_quality(meta, games),
            "mc_se_max": round(float(0.5 / np.sqrt(n_sims)), 5),
        },
        **body,
    }
    snapshot["run"]["duration_s"] = round(time.time() - t0, 2)
    _validate(snapshot, r, meta)
    if write:
        out_dir.mkdir(parents=True, exist_ok=False)
        (out_dir / "forecast.json").write_text(json.dumps(snapshot, separators=(",", ":")))
        if as_of is None:  # live runs keep per-sim arrays (for what-if conditioning); replays don't
            np.savez_compressed(out_dir / "sims.npz", wins=r.wins, seed=r.seed, round=r.round)
        with open(FORECASTS / "runs.jsonl", "a") as f:
            f.write(json.dumps({k: snapshot["run"][k] for k in (
                "run_id", "model", "model_version", "forecast_ts", "data_cutoff", "as_of", "n_sims", "seed",
                "duration_s", "completed_games")} | {"quality": snapshot["run"]["data_quality"]["status"]}) + "\n")
    return snapshot


class ForecastValidationError(Exception):
    pass


def _validate(snap: dict, r: SimResult, meta) -> None:
    """Invariants that must hold for every published forecast."""
    S = r.round.shape[0]
    champs = (r.round == 5).sum(1)
    if not (champs == 1).all():
        raise ForecastValidationError("not exactly one champion per simulation")
    if not ((r.round >= 1).sum(1) == 16).all():
        raise ForecastValidationError("not exactly 16 playoff teams per simulation")
    from .simulate.engine import CONF_OF
    for c in range(2):
        if not ((r.round[:, CONF_OF == c] >= 4).sum(1) == 1).all():
            raise ForecastValidationError("not exactly one finalist per conference")
        if not (r.playin[:, CONF_OF == c].sum(1) == 4).all():
            raise ForecastValidationError("not exactly 4 play-in teams per conference")
    teams = snap["teams"]
    if abs(sum(t["p_champ"] for t in teams) - 1) > 1e-3:
        raise ForecastValidationError("championship probabilities do not sum to 1")
    for t in teams:
        seq = [t["p_playoffs"], t["p_r2"], t["p_cf"], t["p_finals"], t["p_champ"]]
        if any(a + 1e-9 < b for a, b in zip(seq, seq[1:])):
            raise ForecastValidationError(f"round probabilities not monotone for {t['abbr']}")
        if abs(sum(t["seed_probs"]) - 1) > 1e-3:
            raise ForecastValidationError(f"seed probabilities do not sum to 1 for {t['abbr']}")
        if t["win_p10"] < t["w"] or t["win_p90"] > t["w"] + t["games_remaining"]:
            raise ForecastValidationError(f"win range inconsistent with record for {t['abbr']}")
