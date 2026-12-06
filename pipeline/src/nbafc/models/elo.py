"""Model A: Elo.

538-style Elo with a margin-of-victory multiplier, home-court advantage,
between-season regression to the mean, and an optional back-to-back penalty.
All parameters are fit by walk-forward backtest (see backtest.py); the defaults
below are the fitted values written by `nbafc fit-elo`.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass

import numpy as np
import polars as pl

from ..paths import NORMALIZED
from ..teams import ABBRS, INDEX

MEAN = 1500.0


@dataclass(frozen=True)
class EloParams:
    k: float = 20.0
    hca: float = 70.0            # Elo points for home court
    regress: float = 0.25        # fraction pulled back to MEAN between seasons
    b2b: float = 0.0             # Elo penalty for playing on the 2nd night of a back-to-back
    mov_exp: float = 0.8         # exponent on (margin + 3)
    playoff_k_mult: float = 1.0

    @classmethod
    def load(cls) -> "EloParams":
        p = NORMALIZED.parent / "models" / "elo_params.json"
        if p.exists():
            return cls(**json.loads(p.read_text())["params"])
        return cls()

    def to_dict(self) -> dict:
        return asdict(self)


def win_prob(diff: np.ndarray | float) -> np.ndarray | float:
    return 1.0 / (1.0 + 10.0 ** (-np.asarray(diff) / 400.0))


def game_diff(p: EloParams, elo_h, elo_a, neutral, h_b2b, a_b2b):
    """Rating difference (home minus away) including situational adjustments."""
    return elo_h - elo_a + np.where(neutral, 0.0, p.hca) - p.b2b * h_b2b + p.b2b * a_b2b


def run(games: pl.DataFrame, p: EloParams, start_ratings: dict[str, float] | None = None):
    """Process finals in chronological order.

    Returns (pre_game_frame, ratings_by_team, history) where pre_game_frame has
    elo_h/elo_a/diff/prob for *every* row in `games` (scheduled rows get ratings as of
    the latest completed game before them, which is what a forecast made then would use).
    """
    g = games.sort("start_utc", "game_id")
    n = g.height
    home = np.array([INDEX[t] for t in g["home"]])
    away = np.array([INDEX[t] for t in g["away"]])
    season = g["season"].to_numpy()
    final = (g["status"] == "final").to_numpy()
    hs = g["home_score"].fill_null(0).to_numpy()
    as_ = g["away_score"].fill_null(0).to_numpy()
    neutral = g["neutral"].to_numpy()
    hb = g["h_b2b"].to_numpy().astype(float)
    ab = g["a_b2b"].to_numpy().astype(float)
    playoff = (g["season_type"] != "regular").to_numpy()
    dates = g["game_date"].to_list()

    r = np.full(30, MEAN)
    if start_ratings:
        for t, v in start_ratings.items():
            r[INDEX[t]] = v
    pre_h, pre_a = np.empty(n), np.empty(n)
    cur_season = season[0] if n else None
    history = []  # (date, team, rating) after each game
    for i in range(n):
        if season[i] != cur_season:
            r = MEAN + (1 - p.regress) * (r - MEAN)
            cur_season = season[i]
        h, a = home[i], away[i]
        pre_h[i], pre_a[i] = r[h], r[a]
        if not final[i]:
            continue
        d = r[h] - r[a] + (0.0 if neutral[i] else p.hca) - p.b2b * hb[i] + p.b2b * ab[i]
        exp_h = 1.0 / (1.0 + 10.0 ** (-d / 400.0))
        margin = hs[i] - as_[i]
        won = 1.0 if margin > 0 else 0.0
        # MOV multiplier; autocorrelation term uses the winner's rating edge
        w_diff = d if margin > 0 else -d
        mult = (abs(margin) + 3.0) ** p.mov_exp / (7.5 + 0.006 * w_diff)
        k = p.k * (p.playoff_k_mult if playoff[i] else 1.0)
        shift = k * mult * (won - exp_h)
        r[h] += shift
        r[a] -= shift
        history.append((dates[i], season[i], ABBRS[h], r[h]))
        history.append((dates[i], season[i], ABBRS[a], r[a]))

    diff = game_diff(p, pre_h, pre_a, neutral, hb, ab)
    out = g.with_columns(
        elo_h=pl.Series(pre_h), elo_a=pl.Series(pre_a), elo_diff=pl.Series(diff),
        elo_prob=pl.Series(win_prob(diff)),
    )
    ratings = {ABBRS[i]: float(r[i]) for i in range(30)}
    hist = pl.DataFrame(history, schema=["date", "season", "team", "rating"], orient="row")
    return out, ratings, hist


def log_loss(prob: np.ndarray, y: np.ndarray) -> float:
    prob = np.clip(prob, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(prob) + (1 - y) * np.log(1 - prob)))


def brier(prob: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((prob - y) ** 2))
