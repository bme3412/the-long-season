"""Monte Carlo season simulator.

One engine serves every model: a model supplies a base rating per team (points
above average) and a situational adjustment per remaining game (home court, rest).
The engine adds
  * team-strength uncertainty: one N(0, sigma_team) draw per team per simulation,
    held for the rest of the season (models "we don't know exactly how good they are");
  * optional in-simulation Elo updating (dyn_k > 0): ratings drift with simulated
    results, as in FiveThirtyEight's "hot" simulations, so uncertainty compounds
    over a long remaining schedule;
  * game noise: margin ~ Normal(mean, sigma_game).
Completed games are fixed inputs and never re-simulated.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.special import ndtr

from ..teams import ABBRS, BY_ABBR, INDEX
from .tiebreak import seed_all

CONF_OF = np.array([0 if BY_ABBR[a].conference == "E" else 1 for a in ABBRS], dtype=np.int64)
_DIVS = sorted({t.division for t in BY_ABBR.values()})
DIV_OF = np.array([_DIVS.index(BY_ABBR[a].division) for a in ABBRS], dtype=np.int64)


@dataclass
class Schedule:
    """Regular season split at the data cutoff."""
    done_h: np.ndarray
    done_a: np.ndarray
    done_margin: np.ndarray          # home minus away, completed games
    rem_h: np.ndarray
    rem_a: np.ndarray
    rem_sit: np.ndarray              # situational adjustment in points (home court, rest)
    rem_day: np.ndarray              # integer day index, for grouping same-day games
    rem_ids: list[str] = field(default_factory=list)  # game ids ("slot:*" for unresolved)


@dataclass
class SimConfig:
    n_sims: int = 50_000
    seed: int = 20270101
    sigma_game: float = 13.19
    sigma_team: float = 1.5
    dyn_k: float = 0.0               # Elo K used inside the sim; 0 = static ratings
    elo_per_point: float = 24.27
    hca_playoff: float = 2.27        # points
    track_games: int = 60            # store per-sim outcomes of the next N games


@dataclass
class SimResult:
    wins: np.ndarray                 # (S, 30) final regular-season wins
    seed: np.ndarray                 # (S, 30) conference seed 1..15
    round: np.ndarray                # (S, 30) 0 missed, 1 made R1, 2 R2, 3 CF, 4 Finals, 5 champion
    playin: np.ndarray               # (S, 30) bool: took part in play-in
    matchups: np.ndarray             # (4, 30, 30) count of series team vs opp by round
    tracked_ids: list[str]
    tracked_home_win: np.ndarray     # (S, n_tracked) bool
    final_rating: np.ndarray         # (S, 30) end-of-season strength used in playoffs


def _fixed_tables(sch: Schedule):
    for f in ("done_h", "done_a", "rem_h", "rem_a", "rem_day"):
        setattr(sch, f, np.asarray(getattr(sch, f), dtype=np.int64))
    h2h_g = np.zeros((30, 30), np.int16)
    for h, a in zip(np.concatenate([sch.done_h, sch.rem_h]), np.concatenate([sch.done_a, sch.rem_a])):
        h2h_g[h, a] += 1
        h2h_g[a, h] += 1
    same_conf = CONF_OF[:, None] == CONF_OF[None, :]
    same_div = DIV_OF[:, None] == DIV_OF[None, :]
    conf_g = (h2h_g * same_conf).sum(1).astype(np.float64)
    div_g = (h2h_g * same_div).sum(1).astype(np.float64)
    return h2h_g.astype(np.float64), conf_g, div_g, same_conf, same_div


def simulate(base_rating: np.ndarray, sch: Schedule, cfg: SimConfig, play_in: bool = True) -> SimResult:
    """play_in=False: seeds 7 and 8 go straight to the playoffs (the format before 2020-21).
    Kept out of SimConfig so it doesn't enter the config hash of live and replay runs."""
    S = cfg.n_sims
    rng = np.random.default_rng(cfg.seed)
    h2h_g, conf_g, div_g, same_conf, same_div = _fixed_tables(sch)

    # --- completed games (identical in every simulation)
    wins0 = np.zeros(30)
    h2h0 = np.zeros((30, 30))
    pd0 = np.zeros(30)
    for h, a, m in zip(sch.done_h, sch.done_a, sch.done_margin):
        w, l = (h, a) if m > 0 else (a, h)
        wins0[w] += 1
        h2h0[w, l] += 1
        pd0[h] += m
        pd0[a] -= m
    wins = np.tile(wins0.astype(np.int16), (S, 1))
    h2h_w = np.tile(h2h0.astype(np.int16), (S, 1, 1))
    pdiff = np.tile(pd0.astype(np.float32), (S, 1))

    u = rng.normal(0.0, cfg.sigma_team, (S, 30)) if cfg.sigma_team > 0 else np.zeros((S, 30))
    dyn = np.zeros((S, 30))
    n_track = min(cfg.track_games, len(sch.rem_h))
    tracked = np.zeros((S, n_track), bool)

    # --- remaining games, one day at a time (a team plays at most once per day)
    order = np.argsort(sch.rem_day, kind="stable")
    days = sch.rem_day[order]
    breaks = np.flatnonzero(np.diff(days)) + 1
    for idx in np.split(order, breaks):
        if len(idx) == 0:
            continue
        h, a = sch.rem_h[idx], sch.rem_a[idx]
        assert len(np.unique(np.concatenate([h, a]))) == 2 * len(idx), "team plays twice in one day"
        strength = base_rating + u + dyn
        mean = strength[:, h] - strength[:, a] + sch.rem_sit[idx]
        margin = mean + cfg.sigma_game * rng.standard_normal((S, len(idx)))
        hw = margin > 0
        wins[:, h] += hw
        wins[:, a] += ~hw
        h2h_w[:, h, a] += hw
        h2h_w[:, a, h] += ~hw
        pdiff[:, h] += margin
        pdiff[:, a] -= margin
        if cfg.dyn_k > 0:
            d = mean * cfg.elo_per_point
            exp_h = 1.0 / (1.0 + 10.0 ** (-d / 400.0))
            wdiff = np.where(hw, d, -d)
            mult = (np.abs(margin) + 3.0) ** 0.8 / (7.5 + 0.006 * wdiff)
            shift = cfg.dyn_k * mult * (hw - exp_h) / cfg.elo_per_point
            dyn[:, h] += shift   # teams are unique within a day, so plain indexing is safe
            dyn[:, a] -= shift
        sel = idx < n_track
        if sel.any():
            tracked[:, idx[sel]] = hw[:, sel]

    # conference / division wins derived from the h2h matrix
    h2h_f = h2h_w.astype(np.float64)
    conf_w = (h2h_f * same_conf).sum(2)
    div_w = (h2h_f * same_div).sum(2)
    rnd = rng.random((S, 30))
    seeds, _ = seed_all(wins.astype(np.int64), h2h_f, h2h_g, div_w, div_g, conf_w, conf_g,
                        pdiff.astype(np.float64), CONF_OF, DIV_OF, rnd)
    seed_of = np.empty((S, 30), np.int64)
    for c in range(2):
        for k in range(15):
            seed_of[np.arange(S), seeds[:, c, k]] = k + 1

    # --- postseason
    final = base_rating + u + dyn
    ar = np.arange(S)

    def p_home(hm, aw, hca):
        return ndtr((final[ar, hm] - final[ar, aw] + hca) / cfg.sigma_game)

    def single(hm, aw):
        hw = rng.random(S) < p_home(hm, aw, cfg.hca_playoff)
        return np.where(hw, hm, aw), np.where(hw, aw, hm)

    matchups = np.zeros((4, 30, 30), np.int64)
    home_pattern = np.array([1, 1, 0, 0, 1, 0, 1], bool)

    def series(hi, lo, rnd_idx):
        ph = p_home(hi, lo, cfg.hca_playoff)
        pa = p_home(hi, lo, -cfg.hca_playoff)
        p = np.where(home_pattern[None, :], ph[:, None], pa[:, None])
        hi_wins = (rng.random((S, 7)) < p).sum(1) >= 4  # majority of 7 == first to 4
        np.add.at(matchups[rnd_idx], (hi, lo), 1)
        np.add.at(matchups[rnd_idx], (lo, hi), 1)
        return np.where(hi_wins, hi, lo)

    rounds = np.zeros((S, 30), np.int8)
    playin = np.zeros((S, 30), bool)
    conf_champ = []
    for c in range(2):
        sd = seeds[:, c, :]
        if play_in:
            for k in range(6, 10):
                playin[ar, sd[:, k]] = True
            w78, l78 = single(sd[:, 6], sd[:, 7])
            w910, _ = single(sd[:, 8], sd[:, 9])
            w8, _ = single(l78, w910)
        else:
            w78, w8 = sd[:, 6], sd[:, 7]
        bracket = [sd[:, 0], w8, sd[:, 3], sd[:, 4], sd[:, 2], sd[:, 5], sd[:, 1], w78]  # 1-8,4-5,3-6,2-7
        for t in bracket:
            rounds[ar, t] = 1
        r1 = [series(bracket[i], bracket[i + 1], 0) for i in range(0, 8, 2)]
        for t in r1:
            rounds[ar, t] = 2
        # higher seed hosts: compare seed numbers
        def hi_lo(x, y):
            xs, ys = seed_of[ar, x], seed_of[ar, y]
            return np.where(xs < ys, x, y), np.where(xs < ys, y, x)
        r2 = [series(*hi_lo(r1[0], r1[1]), 1), series(*hi_lo(r1[2], r1[3]), 1)]
        for t in r2:
            rounds[ar, t] = 3
        cf = series(*hi_lo(r2[0], r2[1]), 2)
        rounds[ar, cf] = 4
        conf_champ.append(cf)
    e, w = conf_champ
    key = wins.astype(np.float64) + pdiff * 1e-5 + rnd * 1e-9
    e_hi = key[ar, e] >= key[ar, w]
    champ = series(np.where(e_hi, e, w), np.where(e_hi, w, e), 3)
    rounds[ar, champ] = 5

    return SimResult(
        wins=wins.astype(np.int16), seed=seed_of.astype(np.int8), round=rounds, playin=playin,
        matchups=matchups, tracked_ids=sch.rem_ids[:n_track], tracked_home_win=tracked,
        final_rating=final.astype(np.float32),
    )
