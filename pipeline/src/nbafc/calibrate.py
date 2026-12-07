"""Season-level backtest: calibrate team-strength uncertainty (sigma_team) and
in-sim Elo updating by replaying past seasons from fixed checkpoints and scoring
final win totals, playoff qualification and championship probabilities against
what actually happened. Point-in-time: each checkpoint only sees earlier results."""
from __future__ import annotations

import json
import time
from datetime import date

import numpy as np
import polars as pl

from .backtest import MODELS_DIR
from .features import load_games
from .simulate.engine import SimConfig, simulate
from .state import build
from .teams import ABBRS, INDEX

SEASONS = [2016, 2017, 2018, 2019, 2022, 2023, 2024, 2025, 2026]
FIRST_PLAY_IN = 2021      # 2020-21 introduced the 7-10 play-in; before it, seeds 7 and 8 went straight in
CHECKPOINTS = [(11, 15), (12, 15), (1, 15), (2, 15), (3, 15)]
CONFIGS = [
    ("elo", 0.0, True), ("elo", 0.75, True), ("elo", 1.5, True), ("elo", 3.0, True), ("elo", 1.5, False),
    ("blend", 0.0, False), ("blend", 1.5, False), ("blend", 2.25, False), ("blend", 3.0, False), ("blend", 4.5, False),
]


def actuals(games: pl.DataFrame, season: int):
    g = games.filter(pl.col("season") == season, pl.col("status") == "final")
    reg = g.filter(pl.col("season_type") == "regular")
    wins = np.zeros(30)
    for h, a, hs, as_ in reg.select("home", "away", "home_score", "away_score").iter_rows():
        wins[INDEX[h] if hs > as_ else INDEX[a]] += 1
    po = g.filter(pl.col("season_type") == "playoffs").sort("start_utc")
    made = np.zeros(30, bool)
    for h, a in po.select("home", "away").iter_rows():
        made[INDEX[h]] = made[INDEX[a]] = True
    last = po.row(-1, named=True)
    champ = np.zeros(30, bool)
    champ[INDEX[last["home"] if last["home_score"] > last["away_score"] else last["away"]]] = True
    return wins, made, champ


def crps_samples(samples: np.ndarray, y: float) -> float:
    s = np.sort(samples)
    n = len(s)
    term1 = np.abs(s - y).mean()
    term2 = (2 * np.arange(1, n + 1) - n - 1) @ s / (n * n)
    return float(term1 - term2)


def run(n_sims: int = 4000) -> dict:
    games = load_games()
    rows = []
    t0 = time.time()
    for season in SEASONS:
        wins_act, made_act, champ_act = actuals(games, season)
        for m, d in CHECKPOINTS:
            as_of = date(season - 1 if m >= 10 else season, m, d)
            views, meta = build(games, season, as_of, 13.19)
            for model, sig, dyn in CONFIGS:
                v, sch = views[model]
                cfg = SimConfig(n_sims=n_sims, seed=season * 100 + m, sigma_team=sig,
                                dyn_k=v.dyn_k if dyn else 0.0, hca_playoff=v.hca_playoff, track_games=0)
                r = simulate(v.rating, sch, cfg, play_in=season >= FIRST_PLAY_IN)
                w = r.wins.astype(float)
                lo, hi = np.percentile(w, [10, 90], axis=0)
                p_po = (r.round >= 1).mean(0)
                p_ch = (r.round == 5).mean(0)
                rows.append({
                    "season": season, "checkpoint": f"{m:02d}-{d:02d}", "model": model, "sigma_team": sig, "dyn": dyn,
                    "win_mae": float(np.abs(w.mean(0) - wins_act).mean()),
                    "win_crps": float(np.mean([crps_samples(w[:, i], wins_act[i]) for i in range(30)])),
                    "cover80": float(((wins_act >= lo) & (wins_act <= hi)).mean()),
                    "po_brier": float(((p_po - made_act) ** 2).mean()),
                    "champ_brier": float(((p_ch - champ_act) ** 2).mean()),
                    "champ_logp": float(np.log(max(p_ch[champ_act][0], 1e-4))),
                    "po_probs": p_po.round(4).tolist(), "po_actual": made_act.tolist(),
                })
        print(f"season {season} done  {time.time() - t0:.0f}s", flush=True)
    df = pl.DataFrame(rows)
    summary = (
        df.group_by("model", "sigma_team", "dyn")
        .agg(pl.col("win_mae", "win_crps", "cover80", "po_brier", "champ_brier", "champ_logp").mean())
        .sort("model", "dyn", "sigma_team")
    )
    by_cp = (
        df.group_by("model", "sigma_team", "dyn", "checkpoint")
        .agg(pl.col("win_mae", "cover80", "po_brier").mean()).sort("model", "sigma_team", "checkpoint")
    )
    # playoff-probability reliability, pooled over checkpoints, per config
    rel = {}
    for (model, sig, dyn), sub in df.group_by("model", "sigma_team", "dyn"):
        p = np.concatenate([np.array(x) for x in sub["po_probs"]])
        y = np.concatenate([np.array(x) for x in sub["po_actual"]]).astype(float)
        bins = np.array([0, .05, .2, .4, .6, .8, .95, 1.0001])
        rel[f"{model}|{sig}|{dyn}"] = [
            {"lo": float(lo), "hi": float(min(hi, 1)), "n": int(mk.sum()), "predicted": float(p[mk].mean()), "observed": float(y[mk].mean())}
            for lo, hi in zip(bins[:-1], bins[1:]) if (mk := (p >= lo) & (p < hi)).sum() > 0
        ]
    out = {"n_sims": n_sims, "seasons": SEASONS, "checkpoints": [f"{m:02d}-{d:02d}" for m, d in CHECKPOINTS],
           "summary": summary.to_dicts(), "by_checkpoint": by_cp.to_dicts(), "playoff_reliability": rel}
    (MODELS_DIR / "season_calibration.json").write_text(json.dumps(out, indent=2))
    print(summary)
    return out


if __name__ == "__main__":
    run()
