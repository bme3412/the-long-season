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


def pair_slots(deficit: dict[str, int]) -> list[tuple[str, str]]:
    """Pair teams that are short of a full schedule into placeholder games.

    Always takes the team with the most missing games first, so a team is never left needing
    to play itself while any other team still has an open slot. Partners prefer the same
    conference, then the larger deficit. Deterministic. Slots that cannot be paired (one team
    short more games than everyone else combined) are dropped rather than crashing the run."""
    d = {t: n for t, n in deficit.items() if n > 0}
    slots = []
    while len(d) >= 2:
        t = max(d, key=lambda x: (d[x], x))
        conf = CONF_OF[INDEX[t]]
        o = max((x for x in d if x != t), key=lambda x: (d[x], CONF_OF[INDEX[x]] == conf, x))
        if any(CONF_OF[INDEX[x]] == conf for x in d if x != t) and CONF_OF[INDEX[o]] != conf:
            # same-conference partner available; only take it if that keeps the rest pairable
            same = max((x for x in d if x != t and CONF_OF[INDEX[x]] == conf), key=lambda x: (d[x], x))
            rest = sum(d.values()) - 2
            biggest = max([d[x] - (x in (t, same)) for x in d])
            if biggest <= rest - biggest:
                o = same
        slots.append((t, o))
        for x in (t, o):
            d[x] -= 1
            if d[x] == 0:
                del d[x]
    return slots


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


def model_c_terms(season: int, as_of: date | None, rem: pl.DataFrame) -> dict | None:
    """Model C terms for the blend: each team's current player-based strength (c0), and for live runs
    the injury adjustment per remaining game (strength with ruled-out players removed, minus c0).
    Players listed Out miss every game before their return date (a week when no date is given).
    Replays of past dates have no injury history, so only c0 is used there. None when not adopted."""
    path = MODELS_DIR / "model_c_eval.json"
    if not path.exists():
        return None
    rep = json.loads(path.read_text())
    if not rep.get("adopted"):
        return None
    import gzip
    from datetime import timedelta

    from .ingest.espn import injury_athlete_id
    from .models.player_team import current_state
    from .models.players import load_params
    from .normalize_players import load_player_games
    from .paths import RAW
    from .teams import BY_ESPN_ID
    pg = load_player_games()
    if not pg.filter(pl.col("season") == season).height:
        return None
    st = current_state(pg, load_params(), season, upto=as_of)
    ok = {t: st.n_games(t) >= 3 and st.c(t) is not None for t in ABBRS}
    c0 = np.array([st.c(t) if ok[t] else 0.0 for t in ABBRS])
    inj_diff = np.zeros(rem.height)
    out_list: dict[str, list[tuple[str, date]]] = {}
    if as_of is None:
        files = sorted((RAW / "espn" / "injuries").glob("*.json.gz"))
        if files:
            raw = json.loads(gzip.decompress(files[-1].read_bytes()))
            fetched = date.fromisoformat(raw.get("_fetched_at", "")[:10]) if raw.get("_fetched_at") else date.today()
            for team in raw.get("injuries", []):
                tm = BY_ESPN_ID.get(str(team.get("id")))
                for i in team.get("injuries", []):
                    pid = injury_athlete_id(i.get("athlete") or {})
                    if tm and i.get("status") in ("Out", "Suspension") and pid:
                        rd = (i.get("details") or {}).get("returnDate")
                        until = date.fromisoformat(rd) if rd else fetched + timedelta(days=7)
                        out_list.setdefault(tm.abbr, []).append((pid, until))
        cache: dict[tuple, float] = {}

        def inj(team: str, d: date) -> float:
            if not ok[team]:
                return 0.0
            ex = frozenset(pid for pid, until in out_list.get(team, []) if d < until)
            if not ex:
                return 0.0
            key = (team, ex)
            if key not in cache:
                cache[key] = (st.c(team, excluded=set(ex)) or c0[INDEX[team]]) - c0[INDEX[team]]
            return cache[key]
        inj_diff = np.array([inj(h, d) - inj(a, d) for h, a, d in rem.select("home", "away", "game_date").iter_rows()])
    # Current injury cost per team (everyone listed Out removed), in net-rating points per 100
    team_inj = {}
    for t in ABBRS:
        outs = {pid for pid, _u in out_list.get(t, [])}
        team_inj[t] = round((st.c(t, excluded=outs) or c0[INDEX[t]]) - c0[INDEX[t]], 2) if ok[t] and outs else 0.0
    return {"coef": dict(zip(rep["production"]["features"], rep["production"]["coef"])), "intercept": rep["production"]["intercept"],
            "c0": c0, "inj_diff": inj_diff, "team_injury_net": team_inj}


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
        slots = pair_slots(deficit)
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
    try:
        mc = model_c_terms(season, as_of, rem)
    except Exception as e:   # player data missing or broken: fall back to Model B rather than fail the forecast
        import sys
        print(f"Model C unavailable, using Model B: {e!r}", file=sys.stderr)
        mc = None
    if mc:   # Model C adopted: the logistic gains player strength and an injury term (coefficients refit jointly)
        coef, c0 = mc["coef"], mc["intercept"]
    else:
        coef = dict(zip(FEATURES, b_rep["production_logistic"]["coef"]))
        c0 = b_rep["production_logistic"]["intercept"]
    to_pts = sigma_game / 1.702  # logit -> probit -> points
    rating_b = to_pts * (coef["adj_margin"] * adj_r["net"] + coef["elo_diff_raw"] * (elo_arr - MEAN))
    if mc:
        rating_b = rating_b + to_pts * coef["c0_margin"] * mc["c0"]
    home_b = to_pts * (c0 + coef["home_flag"])
    sit_b = (np.where(rem_neutral, 0.0, home_b) + to_pts * (coef["h_b2b_f"] * hb + coef["a_b2b_f"] * ab
                                                           + coef["rest_diff"] * rest_diff))
    if mc:
        sit_b = sit_b + to_pts * coef["inj_delta"] * mc["inj_diff"]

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
         adj_r["off"], adj_r["def"], {**b_rep["adj_params"], "logistic": b_rep["production_logistic"],
                                      **({"players": True, "logistic_c": {"coef": mc["coef"], "intercept": mc["intercept"]}} if mc else {})}),
    ):
        H, A, SIT = add_slots(rh, ra, sit)
        sch = Schedule(fh, fa, fm, H, A, SIT, rem_day, rem_ids)
        prob = 1.0 / (1.0 + np.exp(-(rating[H] - rating[A] + SIT) / to_pts)) if key == "blend" else \
            1.0 / (1.0 + 10 ** (-((rating[H] - rating[A] + SIT) * epp) / 400))
        version = "blend-v2" if (key == "blend" and mc) else f"{key}-v1"
        views[key] = (ModelView(key, label, version, params, rating, disp, rlabel, off, deff, SIT,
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
        "injury_net": (mc or {}).get("team_injury_net", {}),
        "injury_pts": {t: round(to_pts * mc["coef"]["inj_delta"] * v, 2) for t, v in mc["team_injury_net"].items()} if mc else {},
    }
    return views, meta
