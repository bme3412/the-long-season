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
    # Feature set and l2 chosen by leave-one-season-out log loss among 15 variants (see MODEL_METHODOLOGY.md).
    "mvp": {"label": "Most Valuable Player", "features": ["war", "team_wpct", "ppg"], "picks": 1, "l2": 0.5,
            "groups": [("mvp", 1)]},
    "all_nba": {"label": "All-NBA", "features": ["war", "ppg", "team_wpct", "impact", "prior_all_nba"], "picks": 15, "l2": 0.5,
                "groups": [("all_nba_1", 5), ("all_nba_2", 5), ("all_nba_3", 5)]},
}
RAW_FEATURES = {"prior_all_nba"}   # counts, not standardized


def eligible(gp: np.ndarray, team_games: np.ndarray, season: int) -> np.ndarray:
    if season >= RULE_65_FROM:
        return gp >= 65
    return gp >= 0.6 * team_games          # pre-rule: voters effectively required ~50 games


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
    """Season-end (or point-in-time) candidate features for one season."""
    from .players import current
    cur = current(pg, season, params, upto=upto)
    reg = games.filter((pl.col("season") == season) & (pl.col("season_type") == "regular") & (pl.col("status") == "final"))
    if upto is not None:
        reg = reg.filter(pl.col("game_date") < upto)
    rec = pl.concat([
        reg.select(pl.col("home").alias("team"), (pl.col("home_score") > pl.col("away_score")).alias("win")),
        reg.select(pl.col("away").alias("team"), (pl.col("away_score") > pl.col("home_score")).alias("win")),
    ]).group_by("team").agg(team_wins=pl.col("win").sum(), team_gp=pl.len())
    prior = awards.filter(pl.col("season").is_between(season - 3, season - 1) & pl.col("award").str.starts_with("all_nba"))
    prior = prior.group_by("player_id").agg(prior_all_nba=pl.len())
    t = cur.join(rec, on="team", how="left").join(prior, on="player_id", how="left")
    return t.with_columns(pl.col("prior_all_nba").fill_null(0), team_wpct=pl.col("team_wins") / pl.col("team_gp"),
                          ppg=pl.col("pts") / pl.col("gp"), season=pl.lit(season))


def _season_arrays(t: pl.DataFrame, features: list[str], season: int, team_games=82):
    gp = t["gp"].to_numpy().astype(float)
    pool = (t["min"].to_numpy() >= POOL_MIN_MINUTES)
    elig = eligible(gp, np.full(len(gp), team_games), season) & pool
    X = standardize({f: t[f].to_numpy() for f in features}, pool, features)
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


def build_training(award: str, pg, params, games, awards, seasons) -> list:
    spec = AWARDS[award]
    data = []
    for season in seasons:
        t = season_table(pg, season, params, games, awards)
        X, elig = _season_arrays(t, spec["features"], season)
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
    """Leave-one-season-out at season end, vs. a WAR-only model."""
    spec = AWARDS[award]
    rows = []
    for i, (X, elig, order, season, t) in enumerate(data):
        train = data[:i] + data[i + 1:]
        th = fit(award, train)
        wi = spec["features"].index("war")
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
    for award in AWARDS:
        data = build_training(award, pg, params, games, awards, seasons)
        theta = fit(award, data)
        bt = backtest(award, data)
        out[award] = {"features": AWARDS[award]["features"], "theta": theta.round(4).tolist(),
                      "seasons": [d[3] for d in data], "backtest": bt}
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    (DATA / "models" / "awards.json").write_text(json.dumps(out, indent=1))
    return out


def load_models() -> dict:
    return json.loads((DATA / "models" / "awards.json").read_text())


# ---------- applying to simulated worlds ----------

def simulate_award(award: str, theta: np.ndarray, sims, season: int, extra: dict[str, np.ndarray],
                   seed: int = 11) -> dict[str, np.ndarray]:
    """Probabilities from simulated season-end stats. Returns {'win' or 'team_1/2/3' + 'any': [P]}."""
    spec = AWARDS[award]
    X = {"war": sims.war, "ppg": sims.ppg, "team_wpct": sims.team_wpct, "impact": sims.impact, **extra}
    pool = sims.min_total >= POOL_MIN_MINUTES
    elig = eligible(sims.gp, sims.team_games[:, None], season) & pool
    Z = standardize(X, pool, spec["features"])                       # [P, S, k]
    score = np.where(elig, Z @ theta, -np.inf)
    rng = np.random.default_rng(seed)
    g = score + rng.gumbel(size=score.shape)
    P, S = score.shape
    if spec["picks"] == 1:
        w = np.argmax(g, 0)
        win = np.bincount(w, minlength=P) / S
        return {"win": win, "eligible_share": elig.mean(1)}
    order = np.argsort(-g, 0)[:spec["picks"]]                        # [15, S]
    out = {"eligible_share": elig.mean(1)}
    for k, (key, n) in enumerate(spec["groups"]):
        start = sum(nn for _, nn in spec["groups"][:k])
        sel = order[start:start + n].ravel()
        out[f"team_{k + 1}"] = np.bincount(sel, minlength=P) / S
    out["any"] = sum(out[f"team_{k + 1}"] for k in range(len(spec["groups"])))
    return out
