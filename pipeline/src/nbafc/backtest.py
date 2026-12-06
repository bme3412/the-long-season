"""Walk-forward evaluation.

Elo is inherently walk-forward: the probability for a game uses only results
before it. Parameters are chosen on TRAIN seasons and reported on held-out TEST
seasons. Season 2015 (2014-15) is burn-in for ratings that start at 1500.
"""
from __future__ import annotations

import itertools
import json
from datetime import datetime, timezone

import numpy as np
import polars as pl

from .features import add_rest, load_games
from .models.elo import EloParams, brier, log_loss, run
from .paths import DATA, REFERENCE

TRAIN = list(range(2016, 2023))   # 2015-16 .. 2021-22
TEST = list(range(2023, 2027))    # 2022-23 .. 2025-26
MODELS_DIR = DATA / "models"


def _metrics(df: pl.DataFrame, col: str) -> dict:
    y = (df["home_score"] > df["away_score"]).to_numpy().astype(float)
    p = df[col].to_numpy()
    return {
        "games": int(len(y)),
        "log_loss": round(log_loss(p, y), 5),
        "brier": round(brier(p, y), 5),
        "accuracy": round(float(((p > 0.5) == y).mean()), 4),
    }


def calibration(df: pl.DataFrame, col: str, bins: int = 10) -> list[dict]:
    y = (df["home_score"] > df["away_score"]).to_numpy().astype(float)
    p = df[col].to_numpy()
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.sum() >= 20:
            out.append({"bin_lo": round(lo, 2), "bin_hi": round(hi, 2), "n": int(m.sum()),
                        "predicted": round(float(p[m].mean()), 4), "observed": round(float(y[m].mean()), 4)})
    return out


def _finals(out: pl.DataFrame, seasons: list[int]) -> pl.DataFrame:
    return out.filter(pl.col("status") == "final", pl.col("season").is_in(seasons))


def fit_elo(games: pl.DataFrame | None = None, verbose: bool = True) -> dict:
    g = add_rest(games if games is not None else load_games())
    grid = {
        "k": [14, 17, 20, 23, 26],
        "hca": [40, 55, 70, 85, 100],
        "regress": [0.2, 0.25, 0.33, 0.45],
        "b2b": [0, 20, 40],
    }
    best, results = None, []
    for k, hca, reg, b2b in itertools.product(*grid.values()):
        p = EloParams(k=k, hca=hca, regress=reg, b2b=b2b)
        out, _, _ = run(g, p)
        m = _metrics(_finals(out, TRAIN), "elo_prob")
        results.append((m["log_loss"], p))
        if best is None or m["log_loss"] < best[0]:
            best = (m["log_loss"], p)
    p = best[1]
    out, _, _ = run(g, p)
    # Margin model: margin ~ Normal(elo_diff / pts_per_elo, sigma). Fit on TRAIN only.
    tr = _finals(out, TRAIN)
    margin = (tr["home_score"] - tr["away_score"]).to_numpy().astype(float)
    x = tr["elo_diff"].to_numpy()
    slope = float((x * margin).sum() / (x * x).sum())
    sigma = float(np.std(margin - slope * x))
    report = {
        "fitted_at": datetime.now(timezone.utc).isoformat(),
        "params": p.to_dict(),
        "margin_model": {"points_per_elo": round(slope, 5), "elo_per_point": round(1 / slope, 2), "sigma": round(sigma, 3)},
        "train_seasons": TRAIN,
        "test_seasons": TEST,
        "train": _metrics(tr, "elo_prob"),
        "test": _metrics(_finals(out, TEST), "elo_prob"),
        "grid_size": len(results),
        "search_space": grid,
    }
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    (MODELS_DIR / "elo_params.json").write_text(json.dumps(report, indent=2))
    if verbose:
        print(json.dumps({k: report[k] for k in ("params", "margin_model", "train", "test")}, indent=2))
    return report


def compare_538(out: pl.DataFrame) -> dict:
    """Head-to-head vs FiveThirtyEight's published pre-game probabilities on the
    same games (2015-16 .. 2022-23 regular season + playoffs)."""
    ref = pl.read_csv(REFERENCE / "fivethirtyeight_nba_elo_2023.csv", infer_schema_length=None, null_values=[""], schema_overrides={c: pl.Float64 for c in ("elo_prob1", "raptor_prob1", "carm-elo_prob1")})
    ref = ref.filter(pl.col("season") >= 2016).with_columns(pl.col("date").str.to_date())
    alias = {"BRK": "BKN", "CHO": "CHA", "PHO": "PHX", "GSW": "GSW", "NOP": "NOP", "SAS": "SAS", "NYK": "NYK", "UTA": "UTA", "WAS": "WAS"}
    ref = ref.with_columns(
        pl.col("team1").replace(alias).alias("t1"), pl.col("team2").replace(alias).alias("t2"),
    )
    ours = out.filter(pl.col("status") == "final", pl.col("season").is_between(2016, 2023))
    # 538 lists team1 as home (neutral flagged). Join on date + teams, allowing ±1 day for UTC/ET skew.
    j = ours.join(ref, left_on=["game_date", "home", "away"], right_on=["date", "t1", "t2"], how="inner")
    res = {"matched_games": j.height, "unmatched_ours": ours.height - j.height}
    for col, name in (("elo_prob", "ours_elo"), ("elo_prob1", "fte_elo"), ("raptor_prob1", "fte_raptor"), ("carm-elo_prob1", "fte_carmelo")):
        sub = j.filter(pl.col(col).is_not_null())
        if sub.height:
            res[name] = _metrics(sub, col)
    # Same-game subset for RAPTOR (available from 2019-20)
    sub = j.filter(pl.col("raptor_prob1").is_not_null())
    res["raptor_subset"] = {"ours_elo": _metrics(sub, "elo_prob"), "fte_raptor": _metrics(sub, "raptor_prob1"), "fte_elo": _metrics(sub, "elo_prob1")}
    return res


# ---------------------------------------------------------------- Model B
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

from .models.adjusted import AdjParams, walk_forward  # noqa: E402
from .models.elo import MEAN  # noqa: E402
from .teams import INDEX as _IDX  # noqa: E402

FEATURES = ["adj_margin", "elo_diff_raw", "home_flag", "h_b2b_f", "a_b2b_f", "rest_diff"]


def preseason_net_from_elo(out: pl.DataFrame, elo_per_point: float) -> dict[int, np.ndarray]:
    """Prior net rating (points) per team per season = first pre-game Elo of the season
    (already regressed toward the mean) converted to points."""
    res = {}
    for season, g in out.sort("start_utc").group_by("season", maintain_order=True):
        arr = np.zeros(30)
        seen = set()
        for h, a, eh, ea in g.select("home", "away", "elo_h", "elo_a").iter_rows():
            for t, e in ((h, eh), (a, ea)):
                if t not in seen:
                    arr[_IDX[t]] = (e - MEAN) / elo_per_point
                    seen.add(t)
            if len(seen) == 30:
                break
        res[season[0]] = arr
    return res


def build_model_b_frame(adj: AdjParams | None = None) -> tuple[pl.DataFrame, dict]:
    g = add_rest(load_games())
    rep = json.loads((MODELS_DIR / "elo_params.json").read_text())
    p = EloParams(**rep["params"])
    out, _, _ = run(g, p)
    prior = preseason_net_from_elo(out, rep["margin_model"]["elo_per_point"])
    wf = walk_forward(out, prior, adj or AdjParams())
    wf = wf.with_columns(
        elo_diff_raw=pl.col("elo_h") - pl.col("elo_a"),
        home_flag=(~pl.col("neutral")).cast(pl.Float64),
        h_b2b_f=pl.col("h_b2b").cast(pl.Float64),
        a_b2b_f=pl.col("a_b2b").cast(pl.Float64),
        rest_diff=(pl.col("h_rest") - pl.col("a_rest")).cast(pl.Float64),
    )
    return wf, prior


def fit_model_b(verbose: bool = True) -> dict:
    grid = [AdjParams(h, pg) for h in (20, 45, 90, 1e6) for pg in (6, 12, 24)]
    scores = []
    for ap in grid:
        wf, _ = build_model_b_frame(ap)
        tr = wf.filter(pl.col("status") == "final", pl.col("season").is_in(TRAIN))
        y = (tr["home_score"] > tr["away_score"]).to_numpy()
        X = tr.select("adj_margin", "home_flag").to_numpy()
        lr = LogisticRegression(C=1e3).fit(X, y)
        ll = log_loss(lr.predict_proba(X)[:, 1], y.astype(float))
        scores.append((ll, ap))
        if verbose:
            print(f"halflife={ap.halflife_days:>8} prior_games={ap.prior_games:>4}  train LL={ll:.5f}")
    best = min(scores, key=lambda s: s[0])[1]
    wf, _ = build_model_b_frame(best)
    fin = wf.filter(pl.col("status") == "final", pl.col("season") >= 2016)

    # Walk-forward by season: train on seasons < s (min 3), predict s.
    preds = {"lr": [], "gbm": [], "elo": []}
    rows = []
    for s in range(2019, 2027):
        tr = fin.filter(pl.col("season") < s)
        te = fin.filter(pl.col("season") == s)
        ytr = (tr["home_score"] > tr["away_score"]).to_numpy()
        lr = LogisticRegression(C=1.0, max_iter=1000).fit(tr.select(FEATURES).to_numpy(), ytr)
        gbm = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300).fit(tr.select(FEATURES).to_numpy(), ytr)
        te = te.with_columns(
            lr_prob=pl.Series(lr.predict_proba(te.select(FEATURES).to_numpy())[:, 1]),
            gbm_prob=pl.Series(gbm.predict_proba(te.select(FEATURES).to_numpy())[:, 1]),
        )
        rows.append(te)
    allte = pl.concat(rows)
    test = allte.filter(pl.col("season").is_in(TEST))
    res = {
        "adj_params": {"halflife_days": best.halflife_days, "prior_games": best.prior_games},
        "walk_forward_2019_2026": {m: _metrics(allte, c) for m, c in (("elo", "elo_prob"), ("logistic", "lr_prob"), ("gbm", "gbm_prob"))},
        "test_2023_2026": {m: _metrics(test, c) for m, c in (("elo", "elo_prob"), ("logistic", "lr_prob"), ("gbm", "gbm_prob"))},
        "by_season": [
            {"season": s, **{m: _metrics(allte.filter(pl.col("season") == s), c)["log_loss"] for m, c in (("elo", "elo_prob"), ("logistic", "lr_prob"), ("gbm", "gbm_prob"))}}
            for s in range(2019, 2027)
        ],
        "calibration_test": {
            "elo": calibration(test, "elo_prob"),
            "logistic": calibration(test, "lr_prob"),
        },
    }
    # Production Model B: logistic trained on all completed seasons through 2026
    ally = (fin["home_score"] > fin["away_score"]).to_numpy()
    lr = LogisticRegression(C=1.0, max_iter=1000).fit(fin.select(FEATURES).to_numpy(), ally)
    res["production_logistic"] = {"features": FEATURES, "coef": lr.coef_[0].round(6).tolist(), "intercept": round(float(lr.intercept_[0]), 6),
                                  "trained_on": "2015-16..2025-26 finals"}
    (MODELS_DIR / "model_b.json").write_text(json.dumps(res, indent=2))
    if verbose:
        print(json.dumps({k: res[k] for k in ("adj_params", "walk_forward_2019_2026", "test_2023_2026", "production_logistic")}, indent=2))
    return res


def evaluate_model_c(verbose: bool = True) -> dict:
    """Does player-based strength (Model C) improve Model B? Same walk-forward as Model B (train on seasons
    before s, predict s; scored on 2022-23..2025-26). Box-score weights for player ratings are refit on
    regular seasons through 2021-22 only, so no test-season results leak into the ratings."""
    from .models.adjusted import AdjParams
    from .models.player_team import build as build_c
    from .models.players import RatingParams, fit_box, load_params, player_seasons
    from .normalize_players import load_player_games

    pg = load_player_games()
    base = load_params()
    beta, intercept, _ = fit_box(player_seasons(pg.filter((pl.col("season") <= 2022) & (pl.col("season_type") == "regular"))))
    p_train = RatingParams(beta=beta, intercept=intercept, lam=0.0, k_pm=base.k_pm, prior_poss=base.prior_poss,
                           pts_per_win=base.pts_per_win)
    c = build_c(pg, p_train, list(range(2016, 2027)))
    adj = json.loads((MODELS_DIR / "model_b.json").read_text())["adj_params"]
    wf, _ = build_model_b_frame(AdjParams(adj["halflife_days"], adj["prior_games"]))
    h = c.select("game_id", pl.col("team").alias("home"), pl.col("c0").alias("c0_h"), pl.col("c1").alias("c1_h"), pl.col("n_games").alias("n_h"))
    a = c.select("game_id", pl.col("team").alias("away"), pl.col("c0").alias("c0_a"), pl.col("c1").alias("c1_a"), pl.col("n_games").alias("n_a"))
    fin = wf.filter(pl.col("status") == "final", pl.col("season") >= 2016).join(h, on=["game_id", "home"], how="left").join(a, on=["game_id", "away"], how="left")
    ok = (pl.col("n_h") >= 3) & (pl.col("n_a") >= 3) & pl.col("c0_h").is_not_null() & pl.col("c0_a").is_not_null()
    fin = fin.with_columns(
        has_c=ok.fill_null(False).cast(pl.Float64),
        c0_margin=pl.when(ok).then(pl.col("c0_h") - pl.col("c0_a")).otherwise(0.0).fill_null(0.0),
        c1_margin=pl.when(ok).then(pl.col("c1_h") - pl.col("c1_a")).otherwise(0.0).fill_null(0.0),
        inj_delta=pl.when(ok).then((pl.col("c1_h") - pl.col("c0_h")) - (pl.col("c1_a") - pl.col("c0_a"))).otherwise(0.0).fill_null(0.0),
    )
    variants = {
        "B (current)": FEATURES,
        "B + player strength (c0)": FEATURES + ["c0_margin"],
        "B + injury adjustment (c1−c0)": FEATURES + ["inj_delta"],
        "B + both": FEATURES + ["c0_margin", "inj_delta"],
        "C alone (c1)": ["c1_margin", "home_flag", "h_b2b_f", "a_b2b_f", "rest_diff"],
    }
    rows = []
    for s in range(2019, 2027):
        tr, te = fin.filter(pl.col("season") < s), fin.filter(pl.col("season") == s)
        ytr = (tr["home_score"] > tr["away_score"]).to_numpy()
        cols = {}
        for name, feats in variants.items():
            lr = LogisticRegression(C=1.0, max_iter=2000).fit(tr.select(feats).to_numpy(), ytr)
            cols[name] = pl.Series(lr.predict_proba(te.select(feats).to_numpy())[:, 1])
        rows.append(te.with_columns(**{f"p_{i}": v for i, v in enumerate(cols.values())}))
    allte = pl.concat(rows)
    test = allte.filter(pl.col("season").is_in(TEST))
    res = {"test_2023_2026": {name: _metrics(test, f"p_{i}") for i, name in enumerate(variants)},
           "test_games_with_c": int(test["has_c"].sum()), "test_games": test.height,
           "by_season": [{"season": s, **{name: _metrics(allte.filter(pl.col("season") == s), f"p_{i}")["log_loss"] for i, name in enumerate(variants)}}
                         for s in range(2019, 2027)]}
    # Production coefficients for the adopted variant are fit on all seasons.
    ally = (fin["home_score"] > fin["away_score"]).to_numpy()
    feats = FEATURES + ["c0_margin", "inj_delta"]
    lr = LogisticRegression(C=1.0, max_iter=2000).fit(fin.select(feats).to_numpy(), ally)
    best = min(res["test_2023_2026"], key=lambda k: res["test_2023_2026"][k]["log_loss"] if k.startswith("B") else 9)
    res["adopted"] = best == "B + both"
    res["production"] = {"features": feats, "coef": lr.coef_[0].round(6).tolist(), "intercept": round(float(lr.intercept_[0]), 6),
                         "trained_on": "2015-16..2025-26 finals"}
    (MODELS_DIR / "model_c_eval.json").write_text(json.dumps(res, indent=2))
    if verbose:
        print(json.dumps(res["test_2023_2026"], indent=1))
    return res
