"""Model B: adjusted team strength.

For every game date we refit, using only that season's results *before* the date:

    points(team vs opp) = mu + off[team] - def[opp] + hca*is_home + noise

by weighted ridge regression. Observations decay exponentially with age (recency
weighting), and each team's off/def is shrunk toward a preseason prior derived from
its regressed end-of-last-season Elo (opponent strength is handled by the
regression itself). Ratings are in points per game, not per 100 possessions: the
public ESPN feed does not carry turnovers or offensive rebounds, so possessions
cannot be estimated reliably for history (see DATA_SOURCES.md).

The win probability for Model B is a logistic regression over
[adjusted margin, Elo difference, rest/back-to-back flags], fit walk-forward
(season s is predicted by a model trained only on seasons < s).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from ..teams import INDEX


@dataclass(frozen=True)
class AdjParams:
    halflife_days: float = 45.0
    prior_games: float = 12.0      # prior weight, in game-equivalents per team


def _solve(rows_t, rows_o, rows_home, y, w, prior_net, mu0, p: AdjParams):
    """Weighted ridge with priors. Unknowns: mu, hca, off[30], def[30]."""
    n = len(y)
    X = np.zeros((n + 60, 62))
    X[:n, 0] = 1.0
    X[:n, 1] = rows_home
    X[np.arange(n), 2 + rows_t] = 1.0
    X[np.arange(n), 32 + rows_o] = -1.0
    yy = np.concatenate([y, prior_net / 2.0, prior_net / 2.0])  # split prior evenly off/def
    ww = np.concatenate([w, np.full(60, p.prior_games)])
    # prior rows: off[t] = prior/2 ; def[t] = prior/2  (def positive = good defense)
    X[n + np.arange(30), 2 + np.arange(30)] = 1.0
    X[n + 30 + np.arange(30), 32 + np.arange(30)] = 1.0
    # weak priors on mu, hca keep early-season solves well-posed
    X = np.vstack([X, np.eye(62)[[0, 1]]])
    yy = np.concatenate([yy, [mu0, 2.5]])
    ww = np.concatenate([ww, [5.0, 50.0]])
    sw = np.sqrt(ww)
    beta, *_ = np.linalg.lstsq(X * sw[:, None], yy * sw, rcond=None)
    return beta


def walk_forward(games: pl.DataFrame, preseason_net: dict[int, np.ndarray], p: AdjParams) -> pl.DataFrame:
    """Adds adj_margin (home-perspective predicted margin, no HCA/rest) and per-team
    off/def snapshots for every game row, using only prior same-season finals.

    preseason_net[season] -> array(30) of prior net rating in points."""
    out = []
    prev_mu = 112.0
    for season, g in games.sort("start_utc").group_by("season", maintain_order=True):
        season = season[0]
        g = g.with_row_index("_i")
        fin = g.filter(pl.col("status") == "final")
        f_dates = fin["game_date"].to_numpy()
        fh = np.array([INDEX[t] for t in fin["home"]])
        fa = np.array([INDEX[t] for t in fin["away"]])
        fhs = fin["home_score"].to_numpy().astype(float)
        fas = fin["away_score"].to_numpy().astype(float)
        fneu = fin["neutral"].to_numpy()
        prior = preseason_net.get(season, np.zeros(30))
        # Scoring-level prior from the previous season: this season's average isn't known yet.
        mu0 = prev_mu
        if len(fhs):
            prev_mu = float(np.mean(np.concatenate([fhs, fas])))
        dates = g["game_date"].unique().sort().to_list()
        margin = np.zeros(g.height)
        off_h = np.zeros(g.height); def_h = np.zeros(g.height)
        off_a = np.zeros(g.height); def_a = np.zeros(g.height)
        gh = np.array([INDEX[t] for t in g["home"]])
        ga = np.array([INDEX[t] for t in g["away"]])
        gdates = g["game_date"].to_numpy()
        cache_key, beta = None, None
        for d in dates:
            m = f_dates < np.datetime64(d)
            k = int(m.sum())
            if k != cache_key:
                age = (np.datetime64(d) - f_dates[m]).astype("timedelta64[D]").astype(float)
                w = 0.5 ** (age / p.halflife_days)
                rows_t = np.concatenate([fh[m], fa[m]])
                rows_o = np.concatenate([fa[m], fh[m]])
                # home flag only for the home side's scoring row
                home = np.concatenate([(~fneu[m]).astype(float), np.zeros(k)])
                y = np.concatenate([fhs[m], fas[m]])
                beta = _solve(rows_t, rows_o, home, y, np.concatenate([w, w]), prior, mu0, p)
                cache_key = k
            idx = np.where(gdates == np.datetime64(d))[0]
            off, de = beta[2:32], beta[32:62]
            off_h[idx], def_h[idx] = off[gh[idx]], de[gh[idx]]
            off_a[idx], def_a[idx] = off[ga[idx]], de[ga[idx]]
            margin[idx] = (off[gh[idx]] + de[gh[idx]]) - (off[ga[idx]] + de[ga[idx]])
        out.append(g.with_columns(
            adj_margin=pl.Series(margin), off_h=pl.Series(off_h), def_h=pl.Series(def_h),
            off_a=pl.Series(off_a), def_a=pl.Series(def_a),
        ).drop("_i"))
    return pl.concat(out)


def current_ratings(games: pl.DataFrame, season: int, prior: np.ndarray, p: AdjParams, as_of) -> dict:
    """Off/def/net for each team as of `as_of` (exclusive)."""
    fin = games.filter(pl.col("season") == season, pl.col("status") == "final", pl.col("game_date") < as_of)
    fh = np.array([INDEX[t] for t in fin["home"]], dtype=int)
    fa = np.array([INDEX[t] for t in fin["away"]], dtype=int)
    hs = fin["home_score"].to_numpy().astype(float)
    as_ = fin["away_score"].to_numpy().astype(float)
    age = (np.datetime64(as_of) - fin["game_date"].to_numpy()).astype("timedelta64[D]").astype(float)
    w = 0.5 ** (age / p.halflife_days)
    k = len(fh)
    home = np.concatenate([(~fin["neutral"].to_numpy()).astype(float), np.zeros(k)])
    mu0 = float(np.mean(np.concatenate([hs, as_]))) if k else 112.0
    beta = _solve(np.concatenate([fh, fa]), np.concatenate([fa, fh]), home,
                  np.concatenate([hs, as_]), np.concatenate([w, w]), prior, mu0, p)
    return {"mu": beta[0], "hca": beta[1], "off": beta[2:32], "def": beta[32:62], "net": beta[2:32] + beta[32:62]}
