"""Rest-of-season player simulation, coupled to the team simulation.

For every player and every simulated world s:
  games played   = games so far + Binomial(available team games left, rest-of-season share), where the share
                   is drawn per world from what similar players actually played after the same date in past
                   seasons. Injuries come in spells, so this has the long absences a per-game coin flip misses.
                   (Players listed Out also miss every team game before their return date.)
  minutes        = recent minutes per game × a per-world multiplier
  Impact (rest)  = rating + talent uncertainty + sampling noise for the possessions they play
  WAR, points    = accumulated from the simulated rest of season
Team wins in world s come from the team simulation's world s, so award odds move with team record.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import polars as pl

from ..models.players import REPLACEMENT


@dataclass
class PlayerSims:
    ids: list[str]
    gp: np.ndarray        # [P, S] final games played
    war: np.ndarray       # [P, S] final WAR
    ppg: np.ndarray       # [P, S] final points per game
    impact: np.ndarray    # [P, S] final season Impact (observed + simulated rest)
    mpg: np.ndarray       # [P, S] final minutes per game
    team_wpct: np.ndarray  # [P, S] final team win %
    team_games: np.ndarray  # [P] team games in the season (82)
    min_total: np.ndarray  # [P, S]
    g65: np.ndarray | None = None  # [P, S] final games counting toward the 65-game rule


NO_HISTORY = {2020, 2021}          # bubble and shortened seasons: availability isn't comparable


def _bucket(share_so_far: float, mpg: float) -> tuple[int, int]:
    a = 0 if share_so_far < 0.5 else 1 if share_so_far < 0.8 else 2 if share_so_far < 0.95 else 3
    m = 0 if mpg < 20 else 1 if mpg < 28 else 2
    return a, m


def availability_history(pg: pl.DataFrame, season: int, today: date) -> dict[tuple[int, int], np.ndarray]:
    """Share of their team's remaining games that players went on to play, from the same calendar date
    in earlier seasons, pooled by (share of games played so far, minutes per game). Only seasons before
    `season`, so replays never see their own future. pg: regular-season player box scores."""
    out: dict[tuple[int, int], list[float]] = {}
    for s in sorted(set(pg["season"].unique().to_list())):
        if s >= season or s in NO_HISTORY:
            continue
        cut = date(s - 1 if today.month >= 9 else s, today.month, min(today.day, 28))
        sp = pg.filter(pl.col("season") == s)
        before, after = sp.filter(pl.col("game_date") < cut), sp.filter(pl.col("game_date") >= cut)
        if not before.height or not after.height:
            continue
        tg = (before.group_by("team").agg(pl.col("game_id").n_unique().alias("n_before"))
              .join(after.group_by("team").agg(pl.col("game_id").n_unique().alias("n_after")), on="team"))
        played = pl.col("min") > 0
        pb = before.filter(played).group_by("player_id").agg(
            gp=pl.len(), mins=pl.col("min").sum(), team=pl.col("team").sort_by("game_date").last())
        pa = after.filter(played).group_by("player_id").agg(gp_after=pl.len())
        d = pb.join(tg, on="team").join(pa, on="player_id", how="left").with_columns(pl.col("gp_after").fill_null(0))
        for gp, mins, nb, na, ga in d.select("gp", "mins", "n_before", "n_after", "gp_after").iter_rows():
            out.setdefault(_bucket(gp / nb, mins / gp), []).append(min(1.0, ga / na))
    return {k: np.array(v) for k, v in out.items()}


def _pool(hist: dict[tuple[int, int], np.ndarray], key: tuple[int, int]) -> np.ndarray | None:
    """The player's bucket, or every minutes band at the same availability when it's thin."""
    if len(hist.get(key, ())) >= 40:
        return hist[key]
    merged = [v for (a, _m), v in hist.items() if a == key[0]]
    return np.concatenate(merged) if merged and sum(map(len, merged)) >= 40 else None


def simulate(cur: pl.DataFrame, recent_mpg: dict[str, float], team_state: dict[str, dict],
             team_wins: np.ndarray, team_order: list[str], out_until: dict[str, int],
             pts_per_win: float, n: int = 10000, seed: int = 20262027,
             availability: dict[tuple[int, int], np.ndarray] | None = None, healthy: bool = False) -> PlayerSims:
    """
    cur          point-in-time ratings (models.players.current)
    recent_mpg   player_id -> minutes per game over recent games
    team_state   team -> {"gp": games played, "left": games left, "poss_pg": possessions per game}
    team_wins    [S_team, 30] simulated final wins (from the team model, or a simple simulation in backtests)
    out_until    player_id -> number of the team's remaining games the player is ruled out for
    """
    rng = np.random.default_rng(seed)
    S_team = team_wins.shape[0]
    pick = rng.choice(S_team, size=n, replace=S_team < n)
    tw = team_wins[pick]                                       # [S, 30]
    tidx = {t: i for i, t in enumerate(team_order)}
    rows = cur.to_dicts()
    P = len(rows)
    out = {k: np.zeros((P, n)) for k in ("gp", "g65", "war", "ppg", "impact", "mpg", "team_wpct", "min_total")}
    team_games = np.zeros(P)
    z_form = rng.standard_normal((P, n))
    for i, r in enumerate(rows):
        ts = team_state[r["team"]]
        left = ts["left"]
        team_games[i] = ts["gp"] + left
        avail_games = max(0, left - out_until.get(r["player_id"], 0))
        mpg_season = r["min"] / max(1, r["gp"])
        pool = _pool(availability, _bucket(r["gp"] / max(1, ts["gp"]), mpg_season)) if availability else None
        if healthy and mpg_season >= 20:
            # "if everyone stays healthy": rotation players play every game they aren't already ruled out of
            p_play = 1.0
        elif pool is not None:
            # rest-of-season share from similar players in past seasons, one draw per world
            p_play = rng.choice(pool, size=n)
        else:
            # no history: share of team games played so far, shrunk toward a typical 0.85
            p_play = np.clip((r["gp"] + 0.85 * 8) / (ts["gp"] + 8), 0.05, 0.98)
        gp_f = rng.binomial(avail_games, p_play, size=n)
        mpg0 = 0.6 * recent_mpg.get(r["player_id"], mpg_season) + 0.4 * mpg_season
        mpg_f = mpg0 * np.exp(rng.normal(0, 0.10, size=n))
        min_f = gp_f * mpg_f
        poss_f = min_f * ts["poss_pg"] / 48
        noise = 30.0 / np.sqrt(poss_f + 100) * rng.standard_normal(n)  # rest-of-season sampling noise, per 100
        imp_f = r["impact"] + r["impact_sd"] * z_form[i] + noise
        war = r["war"] + (imp_f - REPLACEMENT) * poss_f / 100 / pts_per_win
        pts100 = 100 * r["pts"] / max(1.0, r["poss_on"])
        prior_pts100 = pts100 if r["poss_on"] > 1500 else (pts100 * r["poss_on"] + 18.0 * 1500) / (r["poss_on"] + 1500)
        pts_f = prior_pts100 * np.exp(rng.normal(0, 0.08, size=n) + 0.02 * z_form[i]) * poss_f / 100
        gp_tot = r["gp"] + gp_f
        out["gp"][i] = gp_tot
        # Future games that count for the 65-game rule: this season's 20+ minute share, shrunk toward
        # what the projected minutes imply; up to two 15-20 minute games also count.
        q0 = float(np.clip((mpg0 - 14) / 10, 0, 1))
        n20, n15 = r.get("n20", r["gp"]), r.get("n15", 0)
        q20 = (n20 + 4 * q0) / (r["gp"] + 4)
        q20_f = rng.binomial(gp_f, q20)
        n15_f = rng.binomial(gp_f - q20_f, 0.5)
        out["g65"][i] = n20 + q20_f + np.minimum(n15 + n15_f, 2)
        out["min_total"][i] = r["min"] + min_f
        out["mpg"][i] = (r["min"] + min_f) / np.maximum(gp_tot, 1)
        out["ppg"][i] = (r["pts"] + pts_f) / np.maximum(gp_tot, 1)
        out["impact"][i] = (r["impact_season"] * r["poss_on"] + imp_f * poss_f) / np.maximum(r["poss_on"] + poss_f, 1)
        out["war"][i] = war
        out["team_wpct"][i] = tw[:, tidx[r["team"]]] / team_games[i]
    return PlayerSims(ids=[r["player_id"] for r in rows], team_games=team_games, **out)


def binomial_team_wins(records: dict[str, tuple[int, int, int]], team_order: list[str], n: int, seed: int = 7) -> np.ndarray:
    """Backtest stand-in for the team model: final wins = wins + Binomial(left, shrunk win %).
    records: team -> (wins, losses, games left)."""
    rng = np.random.default_rng(seed)
    out = np.zeros((n, len(team_order)), dtype=np.int16)
    for j, t in enumerate(team_order):
        w, l, left = records.get(t, (0, 0, 82))
        p = (w + 10) / (w + l + 20)
        p_s = np.clip(rng.normal(p, 0.06, size=n), 0.02, 0.98)
        out[:, j] = w + rng.binomial(left, p_s)
    return out


def remaining_out_games(schedule: pl.DataFrame, team: str, until: date | None, today: date) -> int:
    """Team games scheduled from today up to (not including) the return date."""
    if until is None:
        return 0
    s = schedule.filter(((pl.col("home") == team) | (pl.col("away") == team))
                        & (pl.col("game_date") >= today) & (pl.col("game_date") < until))
    return s.height
