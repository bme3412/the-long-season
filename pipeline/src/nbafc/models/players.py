"""Player rating ("Impact", points per 100 possessions vs. average) and wins above replacement.

Impact = box component + λ · shrunk relative plus-minus.

* Box component: a linear model of per-100 box-score rates whose minute-weighted team sums
  reproduce team net rating (ridge regression on team-seasons). Five average players sum to 0.
* Plus-minus component: on-court +/- per 100 relative to the team's net rating, shrunk toward
  0 by possessions played (K). λ and K are chosen by how well last season's ratings of each
  team's players, weighted by this season's minutes, predict this season's team net rating.
* WAR = (Impact − replacement) × possessions / 100 / points-per-win.
Only regular-season games are used. No model sees the season it is evaluated on when tuning λ, K.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import numpy as np
import polars as pl

from ..normalize_players import load_player_games

from ..paths import DATA, NORMALIZED

RATE_COLS = ["pts", "fga", "fta", "fg3a", "ast", "tov", "oreb", "dreb", "stl", "blk", "pf"]
REPLACEMENT = -2.0


@dataclass
class RatingParams:
    beta: dict[str, float]          # per-100 rate coefficients (box component)
    intercept: float
    lam: float = 0.5                # weight on shrunk relative plus-minus
    k_pm: float = 3000.0            # plus-minus shrinkage, in possessions
    prior_poss: float = 1500.0      # strength of the prior from past seasons, in possessions
    pts_per_win: float = 30.0
    ridge: float = 2.0
    fit_report: dict | None = None


def load(season_types=("regular",)) -> pl.DataFrame:
    pg = load_player_games()
    return pg.filter(pl.col("season_type").is_in(season_types))


def team_games(pg: pl.DataFrame) -> pl.DataFrame:
    """Team totals per game with possessions (average of both teams' estimates) and points allowed."""
    t = pg.group_by("game_id", "season", "team", "opp", "game_date").agg(
        [pl.col(c).sum() for c in ["pts", "fga", "fta", "oreb", "tov", "min"]])
    t = t.with_columns(poss_own=pl.col("fga") + 0.44 * pl.col("fta") - pl.col("oreb") + pl.col("tov"))
    o = t.select("game_id", pl.col("team").alias("opp"), pl.col("pts").alias("opp_pts"), pl.col("poss_own").alias("poss_opp"))
    t = t.join(o, on=["game_id", "opp"], how="left")
    return t.with_columns(poss=(pl.col("poss_own") + pl.col("poss_opp")) / 2)


def player_seasons(pg: pl.DataFrame, upto=None) -> pl.DataFrame:
    """Per player-season-team totals, possessions played and per-100 rates.
    `upto` (a date) restricts to games before it, for point-in-time ratings."""
    if upto is not None:
        pg = pg.filter(pl.col("game_date") < upto)
    tg = team_games(pg)
    pg = pg.join(tg.select("game_id", "team", "poss", pl.col("min").alias("team_min")), on=["game_id", "team"], how="left")
    pg = pg.with_columns(poss_on=pl.col("poss") * pl.col("min") / (pl.col("team_min") / 5))
    played = pg.filter(pl.col("min") > 0)
    agg = played.group_by("player_id", "season", "team").agg(
        [pl.col(c).sum() for c in RATE_COLS + ["min", "pm", "reb", "fgm", "fg3m", "ftm"]]
        + [pl.col("poss_on").sum(), pl.len().alias("gp"), pl.col("starter").sum().alias("gs"),
           # 65-game rule: a game counts at 20+ minutes; up to two games of 15-20 minutes also count
           (pl.col("min") >= 20).sum().alias("n20"), pl.col("min").is_between(15, 20, closed="left").sum().alias("n15"),
           pl.col("name").last(), pl.col("game_date").max().alias("last_game")])
    team = tg.group_by("season", "team").agg(
        net=100 * (pl.col("pts").sum() - pl.col("opp_pts").sum()) / pl.col("poss").sum(),
        team_poss=pl.col("poss").sum(), team_gp=pl.len(), team_min=pl.col("min").sum())
    agg = agg.join(team, on=["season", "team"], how="left")
    agg = agg.with_columns([(100 * pl.col(c) / pl.col("poss_on")).alias(f"{c}_100") for c in RATE_COLS])
    agg = agg.with_columns(pm_rel=100 * pl.col("pm") / pl.col("poss_on") - pl.col("net"),
                           w=5 * pl.col("min") / pl.col("team_min"))
    return agg.filter(pl.col("poss_on") > 0)


def _box(df: pl.DataFrame, p: RatingParams) -> np.ndarray:
    X = df.select([f"{c}_100" for c in RATE_COLS]).to_numpy()
    b = np.array([p.beta[c] for c in RATE_COLS])
    return p.intercept + X @ b


def fit_box(ps: pl.DataFrame, ridge: float = 50.0) -> tuple[dict, float, dict]:
    """Box-score weights fit at the player level: each player-season's on-court plus-minus per 100
    is regressed on its per-100 rates (centered by league-season means), weighted by possessions.
    Plus-minus is noisy per player, but thousands of player-seasons pin down the weights; the team
    adjustment in `impact_raw` then makes every team's ratings add up to its actual net rating."""
    cols = [f"{c}_100" for c in RATE_COLS]
    d = ps.filter(pl.col("poss_on") >= 300)
    league = d.group_by("season").agg([((pl.col(c) * pl.col("poss_on")).sum() / pl.col("poss_on").sum()).alias(f"m_{c}") for c in cols])
    d = d.join(league, on="season").with_columns([(pl.col(c) - pl.col(f"m_{c}")).alias(c) for c in cols])
    X = d.select(cols).to_numpy()
    y = (100 * d["pm"] / d["poss_on"]).to_numpy()
    w = d["poss_on"].to_numpy()
    w = w / w.mean()
    k = X.shape[1]
    Xw = X * w[:, None]
    A = X.T @ Xw + ridge * np.diag(X.var(0)) * len(y) / 1000
    coef = np.linalg.solve(A, Xw.T @ (y - np.average(y, weights=w)))
    pred = X @ coef
    yc = y - np.average(y, weights=w)
    r2 = 1 - np.average((yc - pred) ** 2, weights=w) / np.average(yc ** 2, weights=w)
    means = league.select([pl.col(f"m_{c}").mean() for c in cols]).to_numpy()[0]
    return dict(zip(RATE_COLS, coef.tolist())), float(-(means @ coef)), {
        "player_seasons": int(len(y)), "r2_on_court_pm": round(float(r2), 3)}


def impact_raw(ps: pl.DataFrame, p: RatingParams) -> pl.DataFrame:
    box = _box(ps, p)
    shrink = ps["poss_on"].to_numpy() / (ps["poss_on"].to_numpy() + p.k_pm)
    imp = box + p.lam * ps["pm_rel"].to_numpy() * shrink
    out = ps.with_columns(box=pl.Series(box), impact_season=pl.Series(imp))
    # Team adjustment: shift each team's players by a constant so Σ w·impact equals team net rating
    # (w sums to 5 per team, so the shift is the residual / 5).
    adj = out.group_by("season", "team").agg(resid=pl.col("net").first() - (pl.col("w") * pl.col("impact_season")).sum(),
                                             wsum=pl.col("w").sum())
    out = out.join(adj, on=["season", "team"]).with_columns(
        impact_season=pl.col("impact_season") + pl.col("resid") / pl.col("wsum").clip(lower_bound=1.0)).drop("resid", "wsum")
    return out


def _combine_player(ps_imp: pl.DataFrame) -> pl.DataFrame:
    """Collapse multi-team seasons into one row per player-season (possession-weighted)."""
    return ps_imp.group_by("player_id", "season").agg(
        impact_season=(pl.col("impact_season") * pl.col("poss_on")).sum() / pl.col("poss_on").sum(),
        poss_on=pl.col("poss_on").sum(), min=pl.col("min").sum(), gp=pl.col("gp").sum(),
        g65=pl.col("n20").sum() + pl.min_horizontal(pl.col("n15").sum(), pl.lit(2)))


def prior_from_history(hist: pl.DataFrame, season: int) -> pl.DataFrame:
    """Weighted average of the previous three seasons (weights 6/3/1 × possessions), regressed toward
    replacement-adjacent −1.0 for thin samples."""
    h = hist.filter(pl.col("season").is_between(season - 3, season - 1))
    h = h.with_columns(wt=pl.col("poss_on") * pl.when(pl.col("season") == season - 1).then(6.0)
                       .when(pl.col("season") == season - 2).then(3.0).otherwise(1.0))
    pr = h.group_by("player_id").agg(prior=(pl.col("impact_season") * pl.col("wt")).sum() / pl.col("wt").sum(),
                                     prior_wt=pl.col("wt").sum())
    # Shrink thin histories toward −1.0 (a typical fringe rotation player).
    return pr.with_columns(prior=(pl.col("prior") * pl.col("prior_wt") + (-1.0) * 6000) / (pl.col("prior_wt") + 6000))


def fit(save: bool = True) -> RatingParams:
    pg = load()
    ps = player_seasons(pg)
    beta, intercept, rep = fit_box(ps)
    p = RatingParams(beta=beta, intercept=intercept)

    # Points per win from team seasons: wins ≈ 41 + slope × margin per game.
    tg = team_games(pg)
    ts = tg.group_by("season", "team").agg(margin=(pl.col("pts") - pl.col("opp_pts")).mean(),
                                           wins=(pl.col("pts") > pl.col("opp_pts")).sum(), gp=pl.len())
    ts = ts.filter(pl.col("gp") >= 60)
    slope = np.polyfit(ts["margin"].to_numpy(), (ts["wins"] / ts["gp"] * 82).to_numpy(), 1)[0]
    p.pts_per_win = float(82 / slope)

    # Choose λ, K: predict team net in season s from players' season s−1 ratings × season s minutes.
    seasons = sorted(ps["season"].unique().to_list())
    best = None
    grid = []
    for lam in (0.0, 0.25, 0.5, 0.75, 1.0):
        for k in (1000.0, 3000.0, 6000.0):
            p.lam, p.k_pm = lam, k
            imp = _combine_player(impact_raw(ps, p))
            errs = []
            for s in seasons[1:]:
                cur = ps.filter(pl.col("season") == s).select("player_id", "team", "w", "net")
                prev = imp.filter(pl.col("season") == s - 1).select("player_id", pl.col("impact_season").alias("prev"))
                j = cur.join(prev, on="player_id", how="left").with_columns(pl.col("prev").fill_null(REPLACEMENT))
                t = j.group_by("team").agg(pred=(pl.col("w") * pl.col("prev")).sum(), net=pl.col("net").first())
                errs.append(((t["pred"] - t["net"]) ** 2).to_numpy())
            rmse = float(np.sqrt(np.concatenate(errs).mean()))
            grid.append({"lam": lam, "k_pm": k, "rmse_next_season_net": round(rmse, 3)})
            if best is None or rmse < best[0]:
                best = (rmse, lam, k)
    p.lam, p.k_pm = best[1], best[2]
    p.fit_report = {**rep, "pts_per_win": round(p.pts_per_win, 2), "grid": grid,
                    "chosen": {"lam": p.lam, "k_pm": p.k_pm, "rmse_next_season_net": round(best[0], 3)}}
    if save:
        (DATA / "models").mkdir(parents=True, exist_ok=True)
        (DATA / "models" / "player_rating.json").write_text(json.dumps(asdict(p), indent=2))
    return p


def load_params() -> RatingParams:
    d = json.loads((DATA / "models" / "player_rating.json").read_text())
    return RatingParams(**d)


def current(pg: pl.DataFrame, season: int, p: RatingParams, upto=None) -> pl.DataFrame:
    """Point-in-time player ratings for `season`: current-season Impact blended with the prior."""
    hist_ps = player_seasons(pg.filter(pl.col("season") < season))
    hist = _combine_player(impact_raw(hist_ps, p)) if hist_ps.height else pl.DataFrame()
    cur_ps = player_seasons(pg.filter(pl.col("season") == season), upto=upto)
    cur = impact_raw(cur_ps, p)
    tot = cur.group_by("player_id").agg(
        [pl.col(c).sum() for c in RATE_COLS + ["min", "pm", "reb", "fgm", "fg3m", "ftm", "poss_on", "gp", "gs", "n20", "n15"]]
        + [(pl.col("impact_season") * pl.col("poss_on")).sum().alias("_ip"), pl.col("name").last(),
           pl.col("team").sort_by("last_game").last().alias("team"), pl.col("last_game").max()])
    tot = tot.with_columns(impact_season=pl.col("_ip") / pl.col("poss_on"),
                           g65=pl.col("n20") + pl.min_horizontal(pl.col("n15"), pl.lit(2))).drop("_ip")
    pr = prior_from_history(hist, season) if hist.height else pl.DataFrame(schema={"player_id": pl.Utf8, "prior": pl.Float64, "prior_wt": pl.Float64})
    tot = tot.join(pr, on="player_id", how="left").with_columns(pl.col("prior").fill_null(-1.5), pl.col("prior_wt").fill_null(0.0))
    tot = tot.with_columns(
        impact=(pl.col("impact_season") * pl.col("poss_on") + pl.col("prior") * p.prior_poss) / (pl.col("poss_on") + p.prior_poss))
    tot = tot.with_columns(war=(pl.col("impact") - REPLACEMENT) * pl.col("poss_on") / 100 / p.pts_per_win,
                           # rating uncertainty: wide early in the season, narrowing as possessions accrue
                           impact_sd=1.0 + 3.0 * p.prior_poss / (pl.col("poss_on") + p.prior_poss))
    return tot
