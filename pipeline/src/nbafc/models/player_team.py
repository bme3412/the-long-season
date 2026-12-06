"""Model C: team strength built from players.

For every game, before tip-off, each team's rating is

    C = Σ_i (expected minutes_i / 48) · rating_i  +  team residual

* rating_i: the player's point-in-time Impact (box component from games so far this season, blended with
  his prior from earlier seasons, worth `prior_poss` possessions).
* expected minutes: each player's average over the team's last 10 games (0 when he didn't play),
  rescaled so the team's minutes add up to 240.
* team residual: what the team's net rating so far says beyond its players' box ratings (defense,
  system, lineup fit), shrunk toward last season's residual early on.

Two versions are computed for evaluation:
  c0  minutes from recent games only: strictly pre-game information
  c1  additionally zeroes players who didn't play that game: a stand-in for the injury report (optimistic,
      because late scratches are included)
The injury effect used live is c1 − c0: how much the expected lineup changes the team's strength.
"""
from __future__ import annotations

from collections import defaultdict, deque

import numpy as np
import polars as pl

from .players import RATE_COLS, RatingParams, _combine_player, impact_raw, player_seasons, team_games

PRIOR_RESID_GAMES = 8.0


def _prior_ratings(pg: pl.DataFrame, season: int, p: RatingParams) -> dict[str, float]:
    h = pg.filter(pl.col("season").is_between(season - 3, season - 1) & (pl.col("season_type") == "regular"))
    if not h.height:
        return {}
    imp = _combine_player(impact_raw(player_seasons(h), p))
    imp = imp.with_columns(wt=pl.col("poss_on") * pl.when(pl.col("season") == season - 1).then(6.0)
                           .when(pl.col("season") == season - 2).then(3.0).otherwise(1.0))
    pr = imp.group_by("player_id").agg(prior=(pl.col("impact_season") * pl.col("wt")).sum() / pl.col("wt").sum(), w=pl.col("wt").sum())
    pr = pr.with_columns(prior=(pl.col("prior") * pl.col("w") + (-1.0) * 6000) / (pl.col("w") + 6000))
    return dict(zip(pr["player_id"], pr["prior"]))


class SeasonState:
    """Replays one season game by game, tracking each player's cumulative stats and each team's recent
    minutes, so the pre-game C rating can be read at any point."""

    def __init__(self, pg: pl.DataFrame, p: RatingParams, season: int, prev_resid: dict[str, float]):
        self.p, self.season, self.prev_resid = p, season, prev_resid
        self.beta = np.array([p.beta[c] for c in RATE_COLS])
        self.prior = _prior_ratings(pg, season, p)
        self.cum = defaultdict(lambda: np.zeros(len(RATE_COLS) + 1))
        self.recent = defaultdict(lambda: deque(maxlen=10))
        self.ts = defaultdict(lambda: {"pts": 0.0, "opp": 0.0, "poss": 0.0, "g": 0, "pmin": defaultdict(float)})
        sp = pg.filter(pl.col("season") == season)
        if sp.height:
            tg = team_games(sp)
            sp = sp.join(tg.select("game_id", "team", "poss", pl.col("min").alias("team_min"), "pts", "opp_pts")
                         .rename({"pts": "team_pts"}), on=["game_id", "team"], how="left")
            sp = sp.with_columns(poss_on=pl.col("poss") * pl.col("min") / (pl.col("team_min") / 5)).sort("game_date", "game_id")
        self.games = sp

    def rating(self, pid: str) -> float:
        c = self.cum[pid]
        pr = self.prior.get(pid, -1.5)
        if c[-1] <= 0:
            return pr
        box = self.p.intercept + self.beta @ (100 * c[:-1] / c[-1])
        return (box * c[-1] + pr * self.p.prior_poss) / (c[-1] + self.p.prior_poss)

    def n_games(self, team: str) -> int:
        return self.ts[team]["g"]

    def c(self, team: str, played: set[str] | None = None, excluded: set[str] | None = None) -> float | None:
        """Pre-game rating. `played`: only these players (with newcomers given 12 minutes);
        `excluded`: drop these players (e.g. ruled out) and give their minutes to the rest."""
        hist = self.recent[team]
        ts = self.ts[team]
        if not hist:
            return None
        mins = defaultdict(float)
        for g in hist:
            for pid, m in g.items():
                mins[pid] += m / len(hist)
        if played is not None:
            mins = {k: v for k, v in mins.items() if k in played}
            for pid in played:
                mins.setdefault(pid, 12.0)
        if excluded:
            mins = {k: v for k, v in mins.items() if k not in excluded}
        tot = sum(mins.values())
        if tot <= 0:
            return None
        scale = 240.0 / tot
        players = sum(min(42.0, m * scale) / 48 * self.rating(pid) for pid, m in mins.items())
        return players + self.resid(team)

    def resid(self, team: str) -> float:
        ts = self.ts[team]
        tmin = sum(ts["pmin"].values())
        explained = sum(5 * m / tmin * self.rating(pid) for pid, m in ts["pmin"].items()) if tmin else 0.0
        net = 100 * (ts["pts"] - ts["opp"]) / ts["poss"] if ts["poss"] else 0.0
        g = ts["g"]
        return ((net - explained) * g + self.prev_resid.get(team, 0.0) * 0.5 * PRIOR_RESID_GAMES) / (g + PRIOR_RESID_GAMES)

    def update(self, game: pl.DataFrame) -> None:
        for team, tm in game.group_by("team"):
            team = team[0]
            ts = self.ts[team]
            r0 = tm.row(0, named=True)
            ts["pts"] += r0["team_pts"]; ts["opp"] += r0["opp_pts"]; ts["poss"] += r0["poss"]; ts["g"] += 1
            g = {}
            for r in tm.filter(pl.col("min") > 0).iter_rows(named=True):
                self.cum[r["player_id"]] += np.array([r[c] for c in RATE_COLS] + [r["poss_on"]], dtype=float)
                ts["pmin"][r["player_id"]] += r["min"]
                g[r["player_id"]] = r["min"]
            self.recent[team].append(g)

    def final_resid(self) -> dict[str, float]:
        out = {}
        for team, ts in self.ts.items():
            tmin = sum(ts["pmin"].values())
            if ts["poss"] and tmin:
                net = 100 * (ts["pts"] - ts["opp"]) / ts["poss"]
                out[team] = net - sum(5 * m / tmin * self.rating(pid) for pid, m in ts["pmin"].items())
        return out


def build(pg: pl.DataFrame, p: RatingParams, seasons: list[int]) -> pl.DataFrame:
    """Pre-game C ratings for every game in `seasons` (all game types): one row per (game_id, team)
    with c0 (recent minutes), c1 (only players who played) and n_games already played."""
    rows, prev = [], {}
    for season in seasons:
        st = SeasonState(pg, p, season, prev)
        if not st.games.height:
            continue
        for gid, game in st.games.group_by("game_id", maintain_order=True):
            for team, tm in game.group_by("team"):
                played = set(tm.filter(pl.col("min") > 0)["player_id"].to_list())
                rows.append({"game_id": gid[0], "season": season, "team": team[0], "n_games": st.n_games(team[0]),
                             "c0": st.c(team[0]), "c1": st.c(team[0], played=played)})
            st.update(game)
        prev = st.final_resid()
    return pl.DataFrame(rows, infer_schema_length=None)


def current_state(pg: pl.DataFrame, p: RatingParams, season: int, upto=None) -> SeasonState:
    """State after every game before `upto` (all games when None), with last season's residuals carried in."""
    prev = {}
    if pg.filter(pl.col("season") == season - 1).height:
        ps = SeasonState(pg, p, season - 1, {})
        for _gid, game in ps.games.group_by("game_id", maintain_order=True):
            ps.update(game)
        prev = ps.final_resid()
    st = SeasonState(pg, p, season, prev)
    games = st.games if upto is None else st.games.filter(pl.col("game_date") < upto)
    for _gid, game in games.group_by("game_id", maintain_order=True):
        st.update(game)
    return st
