"""Build the point-in-time season state and model ratings for a forecast.

as_of=None   live mode: every game ESPN marks final is known.
as_of=date   replay mode: only finals with game_date < as_of are known; everything
             after is treated as unplayed (used for historical snapshots/backtests).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

import numpy as np
import polars as pl

from .backtest import FEATURES, MODELS_DIR, preseason_net_from_elo
from .features import add_rest
from .models.adjusted import AdjParams, current_ratings
from .models.elo import MEAN, EloParams, run
from .simulate.engine import CONF_OF, Schedule
from .teams import ABBRS, INDEX

SEASON_LENGTH = {2020: None, 2021: 72}


@dataclass
class ModelView:
    key: str                  # "elo" | "blend"
    label: str
    version: str
    params: dict
    rating: np.ndarray        # points above average (what the engine consumes)
    display_rating: np.ndarray  # what the matrix shows (Elo, or net pts)
    rating_label: str
    off: np.ndarray | None
    deff: np.ndarray | None
    sit: np.ndarray           # per remaining game
    hca_playoff: float
    dyn_k: float
    elo_per_point: float
    game_prob: np.ndarray     # P(home win) per remaining game, model's single-game estimate


def load_reports():
    elo_rep = json.loads((MODELS_DIR / "elo_params.json").read_text())
    b_rep = json.loads((MODELS_DIR / "model_b.json").read_text())
    return elo_rep, b_rep


def known_mask(g: pl.DataFrame, as_of: date | None) -> pl.Series:
    if as_of is None:
        return g["status"] == "final"
    return (g["status"] == "final") & (g["game_date"] < as_of)


def build(games: pl.DataFrame, season: int, as_of: date | None, sigma_game: float):
    elo_rep, b_rep = load_reports()
    ep = EloParams(**elo_rep["params"])
    epp = elo_rep["margin_model"]["elo_per_point"]

    g_all = add_rest(games.filter(pl.col("season") <= season))
    known = known_mask(g_all, as_of)
    # Hide unknown results from the rating models
    g_masked = g_all.with_columns(
        status=pl.when(known).then(pl.lit("final")).otherwise(pl.lit("scheduled")),
        home_score=pl.when(known).then(pl.col("home_score")),
        away_score=pl.when(known).then(pl.col("away_score")),
    )
    elo_out, elo_ratings, elo_hist = run(g_masked, ep)
    elo_arr = np.array([elo_ratings[t] for t in ABBRS])

    cur = g_masked.filter(pl.col("season") == season, pl.col("season_type") == "regular")
    done = cur.filter(pl.col("status") == "final")
    rem = cur.filter(pl.col("status") != "final").sort("start_utc", "game_id")
    first_day = cur["game_date"].min()

    # Unresolved schedule slots (e.g. NBA Cup knockout games not yet assigned):
    target = SEASON_LENGTH.get(season, 82)
    counts = np.zeros(30, int)
    for h, a in cur.select("home", "away").iter_rows():
        counts[INDEX[h]] += 1
        counts[INDEX[a]] += 1
    slots = []
    if target:
        deficit = {t: target - counts[INDEX[t]] for t in ABBRS if counts[INDEX[t]] < target}
        pool = [t for t, d in deficit.items() for _ in range(d)]
        pool.sort(key=lambda t: (CONF_OF[INDEX[t]], t))
        while len(pool) >= 2:
            t = pool.pop(0)
            j = next((i for i, o in enumerate(pool) if o != t and CONF_OF[INDEX[o]] == CONF_OF[INDEX[t]]), None)
            if j is None:
                j = next(i for i, o in enumerate(pool) if o != t)
            slots.append((t, pool.pop(j)))
        if counts.max() > target:
            raise ValueError(f"team scheduled for more than {target} games")

    # ---- Model A: Elo
    rem_neutral = rem["neutral"].to_numpy()
    hb = rem["h_b2b"].to_numpy().astype(float)
    ab = rem["a_b2b"].to_numpy().astype(float)
    rest_diff = (rem["h_rest"] - rem["a_rest"]).to_numpy().astype(float)
    rh = np.array([INDEX[t] for t in rem["home"]], dtype=np.int64)
    ra = np.array([INDEX[t] for t in rem["away"]], dtype=np.int64)
    sit_a = (np.where(rem_neutral, 0.0, ep.hca) - ep.b2b * hb + ep.b2b * ab) / epp
    rating_a = (elo_arr - MEAN) / epp

    # ---- Model B: adjusted strength + logistic blend
    adj = AdjParams(**b_rep["adj_params"])
    prior_all = preseason_net_from_elo(elo_out, epp)
    cutoff = as_of or (done["game_date"].max() + np.timedelta64(1, "D") if done.height else first_day)
    adj_r = current_ratings(g_masked, season, prior_all[season], adj, cutoff)
    coef = dict(zip(FEATURES, b_rep["production_logistic"]["coef"]))
    c0 = b_rep["production_logistic"]["intercept"]
    to_pts = sigma_game / 1.702  # logit -> probit -> points
    rating_b = to_pts * (coef["adj_margin"] * adj_r["net"] + coef["elo_diff_raw"] * (elo_arr - MEAN))
    home_b = to_pts * (c0 + coef["home_flag"])
    sit_b = (np.where(rem_neutral, 0.0, home_b) + to_pts * (coef["h_b2b_f"] * hb + coef["a_b2b_f"] * ab
                                                           + coef["rest_diff"] * rest_diff))

    def add_slots(arr_h, arr_a, sit):
        if not slots:
            return arr_h, arr_a, sit
        sh = np.array([INDEX[a] for a, _ in slots])
        sa = np.array([INDEX[b] for _, b in slots])
        return np.concatenate([arr_h, sh]), np.concatenate([arr_a, sa]), np.concatenate([sit, np.zeros(len(slots))])

    rem_day = np.array([(d - first_day).days for d in rem["game_date"].to_list()], dtype=np.int64)
    rem_day = np.concatenate([rem_day, 10_000 + np.arange(len(slots))])
    rem_ids = rem["game_id"].to_list() + [f"slot:{a}-{b}" for a, b in slots]
    fh = np.array([INDEX[t] for t in done["home"]], dtype=np.int64)
    fa = np.array([INDEX[t] for t in done["away"]], dtype=np.int64)
    fm = (done["home_score"] - done["away_score"]).to_numpy()

    views = {}
    for key, label, rating, disp, rlabel, sit, hca_p, dyn_k, off, deff, params in (
        ("elo", "Elo", rating_a, elo_arr, "Elo", sit_a, ep.hca / epp, ep.k, None, None,
         {**ep.to_dict(), "elo_per_point": epp}),
        ("blend", "Adjusted strength", rating_b, rating_b, "Net pts", sit_b, home_b, 0.0,
         adj_r["off"], adj_r["def"], {**b_rep["adj_params"], "logistic": b_rep["production_logistic"]}),
    ):
        H, A, SIT = add_slots(rh, ra, sit)
        sch = Schedule(fh, fa, fm, H, A, SIT, rem_day, rem_ids)
        prob = 1.0 / (1.0 + np.exp(-(rating[H] - rating[A] + SIT) / to_pts)) if key == "blend" else \
            1.0 / (1.0 + 10 ** (-((rating[H] - rating[A] + SIT) * epp) / 400))
        views[key] = (ModelView(key, label, f"{key}-v1", params, rating, disp, rlabel, off, deff, SIT,
                                hca_p, dyn_k, epp, prob), sch)
    meta = {
        "season": season,
        "as_of": str(as_of) if as_of else None,
        "completed_games": done.height,
        "remaining_games": rem.height,
        "unresolved_slots": [list(s) for s in slots],
        "last_completed_date": str(done["game_date"].max()) if done.height else None,
        "rem_frame": rem,
        "done_frame": done,
        "elo_hist": elo_hist.filter(pl.col("season") == season),
    }
    return views, meta
