"""Award voting models.

Each award is a conditional logit over that season's eligible candidates: a candidate's score is a
linear combination of features standardized within the season's candidate pool, and the chance of
winning is softmax(score). Team awards (All-NBA) use the Plackett–Luce extension: picks are made in
order, each a softmax over those not yet chosen. Fitted on actual winners 2015-16 → 2025-26.

In each simulated world the same scores are computed from that world's season-end stats, plus Gumbel
noise; the arg-max (or top 15) is exactly a draw from the fitted voting model. Probabilities are shares
of worlds.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
import polars as pl
from scipy.optimize import minimize

from ..paths import DATA, NORMALIZED

RULE_65_FROM = 2024          # 65-game eligibility rule began in 2023-24
POOL_MIN_MINUTES = 1000      # candidates used to standardize features

AWARDS = {
    # MVP feature set and l2 chosen by leave-one-season-out log loss among 15 variants (see MODEL_METHODOLOGY.md).
    # rules: g65 = 65-game rule (≈60% of team games before 2023-24); rookie; bench = more games off the bench
    # than started; returning = had a prior season. pool_min = minutes to enter the standardization pool.
    "mvp": {"label": "Most Valuable Player", "short": "MVP", "features": ["war", "team_wpct", "ppg"], "picks": 1, "l2": 0.5,
            "rules": ["g65"], "baseline": "war", "groups": [("mvp", 1)]},
    "all_nba": {"label": "All-NBA", "short": "All-NBA", "features": ["war", "ppg", "team_wpct", "impact", "prior_all_nba"],
                "picks": 15, "l2": 0.5, "rules": ["g65"], "baseline": "war",
                "groups": [("all_nba_1", 5), ("all_nba_2", 5), ("all_nba_3", 5)]},
    "dpoy": {"label": "Defensive Player of the Year", "short": "DPOY",
             "features": ["stocks_100", "dreb_100", "team_drtg_neg", "impact", "mpg", "prior_all_def"], "picks": 1, "l2": 0.5,
             "rules": ["g65"], "baseline": "stocks_100", "groups": [("dpoy", 1)]},
    "all_def": {"label": "All-Defensive", "short": "All-Defensive",
                "features": ["stocks_100", "dreb_100", "team_drtg_neg", "impact", "mpg", "prior_all_def"], "picks": 10, "l2": 0.5,
                "rules": ["g65"], "baseline": "stocks_100", "groups": [("all_def_1", 5), ("all_def_2", 5)]},
    "roy": {"label": "Rookie of the Year", "short": "ROY", "features": ["war", "ppg", "mpg", "gp_frac"], "picks": 1, "l2": 0.5,
            "rules": ["rookie"], "pool_min": 300, "baseline": "ppg", "groups": [("roy", 1)]},
    "all_rookie": {"label": "All-Rookie", "short": "All-Rookie", "features": ["war", "ppg", "mpg", "gp_frac"], "picks": 10, "l2": 0.5,
                   "rules": ["rookie"], "pool_min": 300, "baseline": "ppg", "groups": [("all_rookie_1", 5), ("all_rookie_2", 5)]},
    "smoy": {"label": "Sixth Man of the Year", "short": "Sixth Man", "features": ["ppg", "war", "impact", "mpg"], "picks": 1,
             "l2": 0.5, "rules": ["g65", "bench"], "pool_min": 500, "baseline": "ppg", "confidence": "low", "groups": [("smoy", 1)]},
    # All-Star: selections are made in late January, so training features are as of each season's cutoff
    # date (point-in-time), and the features are rates rather than season totals. 24 spots are forecast;
    # training uses the actual rosters (22-28 players, including injury replacements).
    "all_star": {"label": "All-Star", "short": "All-Star", "features": ["ppg", "impact", "team_wpct", "mpg", "gp_frac", "prior_all_star"],
                 "picks": 24, "l2": 0.5, "rules": [], "pool_min": 500, "baseline": "ppg", "cutoff": (1, 25),
                 "groups": [("all_star", 24)]},
    "mip": {"label": "Most Improved Player", "short": "MIP", "features": ["d_ppg", "d_impact", "ppg", "war", "prior_all_nba"], "picks": 1, "l2": 0.5,
            "rules": ["g65", "returning"], "baseline": "d_ppg", "confidence": "low", "groups": [("mip", 1)]},
}
RAW_FEATURES = {"prior_all_nba", "prior_all_def", "prior_all_star"}   # counts, not standardized
DYNAMIC = {"war", "ppg", "team_wpct", "impact", "mpg", "gp_frac"}  # come from the simulated worlds; the rest are fixed per player


def eligible(gp: np.ndarray, team_games: np.ndarray, season: int, g65: np.ndarray | None = None) -> np.ndarray:
    """g65: games that count toward the 65-game rule (20+ minutes, plus at most two of 15-20).
    Falls back to all appearances when minutes aren't available."""
    if season >= RULE_65_FROM:
        return (gp if g65 is None else g65) >= 65
    return gp >= 0.6 * team_games          # pre-rule: voters effectively required ~50 games


def static_mask(rules: list[str], flags: dict[str, np.ndarray]) -> np.ndarray:
    """Eligibility that doesn't depend on games played (rookie, bench role, returning player)."""
    m = np.ones(len(next(iter(flags.values()))), bool)
    for r in rules:
        if r != "g65":
            m &= flags[r].astype(bool)
    return m


def standardize(X: dict[str, np.ndarray], pool: np.ndarray, features: list[str]) -> np.ndarray:
    """Z-score each feature within the candidate pool. Arrays are [P] or [P, S]; pool is a bool mask of the same shape."""
    cols = []
    for f in features:
        x = X[f].astype(float)
        if f in RAW_FEATURES:
            cols.append(x)
            continue
        w = pool.astype(float)
        n = np.maximum(w.sum(0), 1)
        mu = (x * w).sum(0) / n
        sd = np.sqrt((((x - mu) ** 2) * w).sum(0) / n)
        cols.append((x - mu) / np.where(sd > 0, sd, 1))
    return np.stack(cols, -1)              # [..., k]


# ---------- training data ----------

def season_table(pg: pl.DataFrame, season: int, params, games: pl.DataFrame, awards: pl.DataFrame, upto=None) -> pl.DataFrame:
    """Season-end (or point-in-time) candidate features and eligibility flags for one season."""
    from .players import _combine_player, current, impact_raw, player_seasons, team_games
    cur = current(pg, season, params, upto=upto)
    reg = games.filter((pl.col("season") == season) & (pl.col("season_type") == "regular") & (pl.col("status") == "final"))
    if upto is not None:
        reg = reg.filter(pl.col("game_date") < upto)
    rec = pl.concat([
        reg.select(pl.col("home").alias("team"), (pl.col("home_score") > pl.col("away_score")).alias("win")),
        reg.select(pl.col("away").alias("team"), (pl.col("away_score") > pl.col("home_score")).alias("win")),
    ]).group_by("team").agg(team_wins=pl.col("win").sum(), team_gp=pl.len())
    sp = pg.filter(pl.col("season") == season)
    if upto is not None:
        sp = sp.filter(pl.col("game_date") < upto)
    tg = team_games(sp)
    drtg = tg.group_by("team").agg(team_drtg=100 * pl.col("opp_pts").sum() / pl.col("poss").sum())

    def prior_count(prefix, name):
        a = awards.filter(pl.col("season").is_between(season - 3, season - 1) & pl.col("award").str.starts_with(prefix))
        return a.group_by("player_id").agg(pl.len().alias(name))

    # Previous season (for Most Improved).
    prev_ps = player_seasons(pg.filter(pl.col("season") == season - 1))
    if prev_ps.height:
        prev = _combine_player(impact_raw(prev_ps, params)).join(
            prev_ps.group_by("player_id").agg(prev_pts=pl.col("pts").sum()), on="player_id")
        prev = prev.select("player_id", pl.col("impact_season").alias("prior_impact"),
                           (pl.col("prev_pts") / pl.col("gp")).alias("prior_ppg"), pl.col("min").alias("prior_min"))
    else:
        prev = pl.DataFrame(schema={"player_id": pl.Utf8, "prior_impact": pl.Float64, "prior_ppg": pl.Float64, "prior_min": pl.Float64})

    # Rookies: first season in the data, and drafted within the last few years (or undrafted).
    first = pg.filter(pl.col("min") > 0).group_by("player_id").agg(first_season=pl.col("season").min())
    bios_path = NORMALIZED / "players.parquet"
    draft = (pl.read_parquet(bios_path).select("player_id", "draft_year") if bios_path.exists()
             else pl.DataFrame(schema={"player_id": pl.Utf8, "draft_year": pl.Int64}))

    t = (cur.join(rec, on="team", how="left").join(drtg, on="team", how="left")
         .join(prior_count("all_nba", "prior_all_nba"), on="player_id", how="left")
         .join(prior_count("all_def", "prior_all_def"), on="player_id", how="left")
         .join(prior_count("all_star", "prior_all_star"), on="player_id", how="left")
         .join(prev, on="player_id", how="left").join(first, on="player_id", how="left")
         .join(draft, on="player_id", how="left"))
    t = t.with_columns(
        pl.col("prior_all_nba").fill_null(0), pl.col("prior_all_def").fill_null(0), pl.col("prior_all_star").fill_null(0),
        team_wpct=pl.col("team_wins") / pl.col("team_gp"), ppg=pl.col("pts") / pl.col("gp"), mpg=pl.col("min") / pl.col("gp"),
        stocks_100=100 * (pl.col("stl") + pl.col("blk")) / pl.col("poss_on"), dreb_100=100 * pl.col("dreb") / pl.col("poss_on"),
        team_drtg_neg=-pl.col("team_drtg"), bench_share=1 - pl.col("gs") / pl.col("gp"),
        gp_frac=pl.col("gp") / pl.col("team_gp"),
        rookie=(pl.col("first_season") == season) & (pl.lit(season) >= 2016)
               & (pl.col("draft_year").is_null() | (pl.col("draft_year") >= season - 4)),
        returning=pl.col("prior_min").fill_null(0) >= 500, season=pl.lit(season))
    return t.with_columns(d_impact=(pl.col("impact_season") - pl.col("prior_impact")).fill_null(0.0),
                          d_ppg=(pl.col("ppg") - pl.col("prior_ppg")).fill_null(0.0))


def selection_date(season: int, cut: tuple[int, int]):
    """Point-in-time cutoff for mid-season selections; 2020-21 started late, so its All-Star vote ran a month later."""
    from datetime import date
    return date(season, 2, 20) if season == 2021 else date(season, *cut)


def flags_of(t: pl.DataFrame) -> dict[str, np.ndarray]:
    return {"rookie": t["rookie"].fill_null(False).to_numpy(), "bench": (t["bench_share"].to_numpy() > 0.5),
            "returning": t["returning"].fill_null(False).to_numpy()}


def _season_arrays(t: pl.DataFrame, spec: dict, season: int, team_games=82):
    gp = t["gp"].to_numpy().astype(float)
    pool = (t["min"].to_numpy() >= spec.get("pool_min", POOL_MIN_MINUTES)) & static_mask(spec["rules"], flags_of(t))
    elig = pool.copy()
    if "g65" in spec["rules"]:
        g65 = t["g65"].to_numpy().astype(float) if "g65" in t.columns else None
        elig &= eligible(gp, np.full(len(gp), team_games), season, g65)
    X = standardize({f: t[f].fill_null(0.0).to_numpy() for f in spec["features"]}, pool, spec["features"])
    return X, elig


def _nll(theta, data, l2):
    total = 0.0
    for X, elig, order in data:            # order: indices of picks, in pick order
        s = X @ theta
        s = np.where(elig, s, -np.inf)
        avail = elig.copy()
        for idx in order:
            m = s[avail].max()
            lse = m + np.log(np.exp(s[avail] - m).sum())
            total -= s[idx] - lse
            avail[idx] = False
    return total + l2 * (theta ** 2).sum()


def build_training(award: str, pg, params, games, awards, seasons, tables: dict | None = None) -> list:
    spec = AWARDS[award]
    data = []
    for season in seasons:
        t = tables[season] if tables else season_table(pg, season, params, games, awards)
        X, elig = _season_arrays(t, spec, season)
        ids = t["player_id"].to_list()
        order = []
        for key, _n in spec["groups"]:
            winners = awards.filter((pl.col("season") == season) & (pl.col("award") == key))["player_id"].to_list()
            idx = [ids.index(w) for w in winners if w in ids]
            idx.sort(key=lambda i: -t["war"][i])  # within-team order is not published; use WAR
            order += idx
        for i in order:  # winners always count as eligible (rule exceptions, rounding of the 65-game rule)
            elig[i] = True
        if order:
            data.append((X, elig, order, season, t))
    return data


@dataclass
class AwardModel:
    award: str
    features: list[str]
    theta: list[float]
    report: dict


def fit(award: str, data: list, l2: float | None = None) -> np.ndarray:
    k = len(AWARDS[award]["features"])
    l2 = AWARDS[award].get("l2", 0.05) if l2 is None else l2
    d = [(X, e, o) for X, e, o, *_ in data]
    res = minimize(_nll, np.zeros(k), args=(d, l2), method="L-BFGS-B")
    return res.x


def probs_exact(theta, X, elig, picks: int, n_draws: int = 4000, seed: int = 1) -> np.ndarray:
    """P(selected) for each candidate. Exact softmax for single-winner awards, sampled for team awards."""
    s = np.where(elig, X @ theta, -np.inf)
    if picks == 1:
        e = np.exp(s - s[elig].max())
        return e / e.sum()
    rng = np.random.default_rng(seed)
    g = s[:, None] + rng.gumbel(size=(len(s), n_draws))
    top = np.argsort(-g, axis=0)[:picks]
    cnt = np.zeros(len(s))
    np.add.at(cnt, top.ravel(), 1)
    return cnt / n_draws


def backtest(award: str, data: list) -> dict:
    """Leave-one-season-out at season end, vs. a one-feature model (the award's naive rule)."""
    spec = AWARDS[award]
    rows = []
    for i, (X, elig, order, season, t) in enumerate(data):
        train = data[:i] + data[i + 1:]
        th = fit(award, train)
        wi = spec["features"].index(spec["baseline"])
        th_base = fit_baseline(train, wi)
        p = probs_exact(th, X, elig, spec["picks"])
        pb = probs_exact(np.array([th_base if j == wi else 0.0 for j in range(len(th))]), X, elig, spec["picks"])
        chosen = np.zeros(len(p), bool)
        chosen[order] = True
        eps = 1e-4
        if spec["picks"] == 1:
            ll, llb = -np.log(max(p[order[0]], eps)), -np.log(max(pb[order[0]], eps))
            hit, hitb = int(np.argmax(p) == order[0]), int(np.argmax(pb) == order[0])
        else:
            m = elig
            ll = float(-(np.log(np.clip(p[m], eps, 1 - eps)) * chosen[m] + np.log(np.clip(1 - p[m], eps, 1 - eps)) * ~chosen[m]).mean())
            llb = float(-(np.log(np.clip(pb[m], eps, 1 - eps)) * chosen[m] + np.log(np.clip(1 - pb[m], eps, 1 - eps)) * ~chosen[m]).mean())
            k = spec["picks"]
            hit = int(chosen[np.argsort(-p)[:k]].sum())
            hitb = int(chosen[np.argsort(-pb)[:k]].sum())
        rows.append({"season": season, "log_loss": round(float(ll), 4), "baseline_log_loss": round(float(llb), 4),
                     "hits": hit, "baseline_hits": hitb,
                     "favorite": t["name"][int(np.argmax(p))], "favorite_p": round(float(p.max()), 3)})
    agg = {k: round(float(np.mean([r[k] for r in rows])), 4) for k in ("log_loss", "baseline_log_loss", "hits", "baseline_hits")}
    return {"by_season": rows, "mean": agg, "beats_baseline": agg["log_loss"] < agg["baseline_log_loss"]}


def fit_baseline(train, wi: int) -> float:
    d = [(X[:, [wi]], e, o) for X, e, o, *_ in train]
    res = minimize(_nll, np.zeros(1), args=(d, 0.5), method="L-BFGS-B")
    return float(res.x[0])


def fit_all(pg, params, games, awards, seasons) -> dict:
    out = {}
    tables = {s: season_table(pg, s, params, games, awards) for s in seasons}   # season-end, shared
    for award in AWARDS:
        cut = AWARDS[award].get("cutoff")
        t_aw = tables if not cut else {s: season_table(pg, s, params, games, awards, upto=selection_date(s, cut)) for s in seasons}
        data = build_training(award, pg, params, games, awards, seasons, t_aw)
        theta = fit(award, data)
        bt = backtest(award, data)
        out[award] = {"label": AWARDS[award]["label"], "short": AWARDS[award]["short"], "kind": "single" if AWARDS[award]["picks"] == 1 else "teams",
                      "confidence": AWARDS[award].get("confidence", "normal"), "features": AWARDS[award]["features"], "baseline": AWARDS[award]["baseline"],
                      "theta": theta.round(4).tolist(), "seasons": [d[3] for d in data], "backtest": bt}
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    (DATA / "models" / "awards.json").write_text(json.dumps(out, indent=1))
    return out


def load_models() -> dict:
    return json.loads((DATA / "models" / "awards.json").read_text())


# ---------- applying to simulated worlds ----------

def simulate_award(award: str, theta: np.ndarray, sims, season: int, static: dict[str, np.ndarray],
                   flags: dict[str, np.ndarray], seed: int = 11) -> dict[str, np.ndarray]:
    """Probabilities from simulated season-end stats. `static` holds per-player features that don't change
    across worlds ([P]); `flags` the non-games eligibility rules. Returns {'win'} or {'team_k', 'any'}."""
    spec = AWARDS[award]
    S = sims.war.shape[1]
    dyn = {"war": sims.war, "ppg": sims.ppg, "team_wpct": sims.team_wpct, "impact": sims.impact, "mpg": sims.mpg,
           "d_ppg": sims.ppg - static["prior_ppg"][:, None], "d_impact": sims.impact - static["prior_impact"][:, None],
           "gp_frac": sims.gp / sims.team_games[:, None]}
    X = {f: dyn[f] if f in dyn else np.repeat(static[f][:, None], S, 1) for f in spec["features"]}
    smask = static_mask(spec["rules"], flags)[:, None]
    pool = (sims.min_total >= spec.get("pool_min", POOL_MIN_MINUTES)) & smask
    elig = pool.copy()
    if "g65" in spec["rules"]:
        elig &= eligible(sims.gp, sims.team_games[:, None], season, sims.g65)
    Z = standardize(X, pool, spec["features"])                       # [P, S, k]
    score = np.where(elig, Z @ theta, -np.inf)
    rng = np.random.default_rng(seed)
    g = score + rng.gumbel(size=score.shape)
    P = score.shape[0]
    if spec["picks"] == 1:
        w = np.argmax(g, 0)
        return {"win": np.bincount(w, minlength=P) / S, "eligible_share": elig.mean(1)}
    order = np.argsort(-g, 0)[:spec["picks"]]
    out = {"eligible_share": elig.mean(1)}
    for k, (key, n) in enumerate(spec["groups"]):
        start = sum(nn for _, nn in spec["groups"][:k])
        out[f"team_{k + 1}"] = np.bincount(order[start:start + n].ravel(), minlength=P) / S
    out["any"] = sum(out[f"team_{k + 1}"] for k in range(len(spec["groups"])))
    return out
