"""Player forecast run: ratings → rest-of-season player sims (coupled to team sims) → award odds.

Writes an immutable run under data/forecasts/players/<run_id>/players.json (run_id = date + data
hash + config hash, as for team forecasts) and validates award invariants before anything is published.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

import numpy as np
import polars as pl

from .normalize_players import load_player_games

from .models import awards as A
from .models.players import REPLACEMENT, current, load_params
from .paths import DATA, FORECASTS, NORMALIZED, RAW
from .simulate.players import binomial_team_wins, remaining_out_games, simulate
from .countries import code as country_code
from .teams import BY_ABBR, TEAMS

N_SIMS = 10000
SEED = 20262027
ORDER = [t.abbr for t in TEAMS]


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _latest_team_sims(model: str = "blend"):
    runs = sorted((FORECASTS / model).glob("*/sims.npz"))
    if not runs:
        return None, None
    return np.load(runs[-1])["wins"], runs[-1].parent.name


def _injuries() -> list[dict]:
    files = sorted((RAW / "espn" / "injuries").glob("*.json.gz"))
    if not files:
        return []
    raw = json.loads(gzip.decompress(files[-1].read_bytes()))
    from .teams import BY_ESPN_ID
    out = []
    for team in raw.get("injuries", []):
        tm = BY_ESPN_ID.get(str(team.get("id")))
        for i in team.get("injuries", []):
            d = i.get("details") or {}
            from .ingest.espn import injury_athlete_id
            out.append({"team": tm.abbr if tm else None, "player_id": injury_athlete_id(i.get("athlete") or {}) or "",
                        "name": (i.get("athlete") or {}).get("displayName"), "status": i.get("status"),
                        "return_date": d.get("returnDate")})
    return out


def run(season: int, as_of: date | None = None, team_wins: np.ndarray | None = None, team_run: str | None = None,
        n: int = N_SIMS, save: bool = True) -> dict:
    params = load_params()
    models = A.load_models()
    games = pl.read_parquet(NORMALIZED / "games.parquet")
    pg = load_player_games().filter(pl.col("season_type") == "regular")
    awards = pl.read_parquet(NORMALIZED / "awards.parquet")
    bios = pl.read_parquet(NORMALIZED / "players.parquet") if (NORMALIZED / "players.parquet").exists() else None
    today = as_of or datetime.now(timezone.utc).date()

    cur = current(pg, season, params, upto=as_of)
    cur = cur.filter(pl.col("gp") > 0)
    tbl = A.season_table(pg, season, params, games, awards, upto=as_of)

    # Team state: games played/left (regular season) and pace.
    reg = games.filter((pl.col("season") == season) & (pl.col("season_type") == "regular"))
    done = reg.filter((pl.col("status") == "final") & ((pl.col("game_date") < today) if as_of else pl.lit(True)))
    left_df = reg.filter(~pl.col("game_id").is_in(done["game_id"].implode()))
    from .models.players import team_games
    tg = team_games(pg.filter((pl.col("season") == season) & ((pl.col("game_date") < today) if as_of else pl.lit(True))))
    pace = dict(tg.group_by("team").agg(pl.col("poss").mean()).iter_rows())
    team_state, records = {}, {}
    for t in ORDER:
        gp_t = done.filter((pl.col("home") == t) | (pl.col("away") == t)).height
        w = done.filter(((pl.col("home") == t) & (pl.col("home_score") > pl.col("away_score")))
                        | ((pl.col("away") == t) & (pl.col("away_score") > pl.col("home_score")))).height
        left = max(0, 82 - gp_t)
        team_state[t] = {"gp": gp_t, "left": left, "poss_pg": pace.get(t, 99.0)}
        records[t] = (w, gp_t - w, left)
    if team_wins is None:
        team_wins = binomial_team_wins(records, ORDER, n)

    # Recent minutes: last 10 games each player appeared in.
    cur_games = pg.filter((pl.col("season") == season) & ((pl.col("game_date") < today) if as_of else pl.lit(True)))
    recent = cur_games.filter(pl.col("min") > 0).sort("game_date").group_by("player_id").tail(10)
    recent_mpg = dict(recent.group_by("player_id").agg(pl.col("min").mean()).iter_rows())

    # Injuries (live runs only): players ruled Out with a return date miss team games until then.
    inj = _injuries() if as_of is None else []
    out_until = {}
    for i in inj:
        if i["status"] in ("Out", "Suspension") and i["player_id"] and i["team"]:
            # No return date: assume a week, the same as the team model (state.py).
            rd = date.fromisoformat(i["return_date"]) if i.get("return_date") else today + timedelta(days=7)
            out_until[i["player_id"]] = remaining_out_games(left_df, i["team"], rd, today)

    from .simulate.players import availability_history
    avail = availability_history(pg, season, today)
    sims = simulate(cur, recent_mpg, team_state, team_wins, ORDER, out_until, params.pts_per_win, n=n, seed=SEED,
                    availability=avail)
    # Live runs also answer "what if everyone stays healthy from here" for the injury toggle. It ignores future
    # injury risk only; players already ruled out still miss those games, and nobody's past seasons count against them.
    sims_h = (simulate(cur, recent_mpg, team_state, team_wins, ORDER, out_until, params.pts_per_win, n=n, seed=SEED,
                       healthy=True) if as_of is None else None)
    # Per-player features that don't vary across worlds, and non-games eligibility (rookie, bench, returning).
    t = tbl.join(pl.DataFrame({"player_id": sims.ids}).with_row_index("_i"), on="player_id", how="right").sort("_i")
    static = {c: t[c].fill_null(0.0).to_numpy().astype(float)
              for c in ("prior_all_nba", "prior_all_def", "prior_all_star", "stocks_100", "dreb_100", "team_drtg_neg",
                        "prior_ppg", "prior_impact")}
    flags = A.flags_of(t)
    named = set(awards.filter((pl.col("season") == season) & (pl.col("award") == "all_star"))["player_id"].to_list())

    def award_odds(s):
        out = {award: A.simulate_award(award, np.array(m["theta"]), s, season, static, flags) for award, m in models.items()}
        # Once this season's All-Star rosters are known, the forecast becomes the record: named players 100%, others 0%.
        if named and "all_star" in out:
            sel = np.array([1.0 if pid in named else 0.0 for pid in s.ids])
            out["all_star"] = {"team_1": sel, "any": sel, "eligible_share": np.ones(len(sel))}
            A.AWARDS["all_star"]["groups"] = [("all_star", len(named))]
            A.AWARDS["all_star"]["picks"] = len(named)
        return out

    res = award_odds(sims)
    res_h = award_odds(sims_h) if sims_h is not None else None
    extra_cols = {pid: {"stocks100": round(float(t["stocks_100"][i] or 0), 1), "team_drtg": round(float(-(t["team_drtg_neg"][i] or 0)), 1),
                        "d_ppg": round(float(t["d_ppg"][i] or 0), 1), "d_impact": round(float(t["d_impact"][i] or 0), 1),
                        "bench_share": round(float(t["bench_share"][i] or 0), 2), "rookie": bool(flags["rookie"][i]),
                        "returning": bool(flags["returning"][i])}
                  for i, pid in enumerate(sims.ids)}

    doc = assemble(season, cur, sims, res, team_state, bios, inj, pg, params, today, as_of)
    if res_h is not None:
        doc["healthy"] = _healthy(doc, sims_h, res_h)
    for p in doc["players"]:
        p.update(extra_cols.get(p["id"], {}))
    validate(doc)
    if save:
        h = hashlib.sha1(json.dumps([season, str(as_of), cur["poss_on"].sum(), team_run], default=str).encode()).hexdigest()[:10]
        c = config_hash(models, params, n)
        run_id = f"{(as_of or today).isoformat()}__{h}__{c}"
        doc["run"].update(run_id=run_id, team_run=team_run)
        d = FORECASTS / "players" / run_id
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "players.json.tmp"
        tmp.write_text(json.dumps(doc, separators=(",", ":")))
        os.replace(tmp, d / "players.json")
        with open(FORECASTS / "players" / "runs.jsonl", "a") as f:
            f.write(json.dumps({"run_id": run_id, "as_of": str(as_of) if as_of else None, "config": c,
                                "at": datetime.now(timezone.utc).isoformat()}) + "\n")
    return doc


def config_hash(models: dict, params, n: int) -> str:
    """Identifies the model configuration; a replay is reused only if it was made with the same one."""
    return hashlib.sha1(json.dumps([models, params.lam, params.k_pm, params.prior_poss, n, SEED, "team-sims-v1", "availability-v2"]).encode()).hexdigest()[:10]


def team_sims_for(season: int, as_of: date, n: int = 4000) -> np.ndarray:
    """Team-model simulation for a past date (same engine and seed as the live forecast), wins only."""
    from .features import load_games
    from .forecast import SIGMA_GAME, SIGMA_TEAM
    from .simulate.engine import SimConfig, simulate as team_simulate
    from .state import build
    views, _meta = build(load_games(), season, as_of, SIGMA_GAME)
    view, sch = views["blend"]
    cfg = SimConfig(n_sims=n, seed=SEED, sigma_game=SIGMA_GAME, sigma_team=SIGMA_TEAM["blend"], dyn_k=view.dyn_k,
                    elo_per_point=view.elo_per_point, hca_playoff=view.hca_playoff)
    return team_simulate(view.rating, sch, cfg).wins


def _q(a, q):
    return float(np.quantile(a, q))


def _odds(res: dict, i: int) -> dict:
    """One player's award odds: a number for single awards, {team_k, any} for team honors."""
    out = {}
    for award, o in res.items():
        out[award] = (round(float(o["win"][i]), 4) if "win" in o
                      else {k: round(float(v[i]), 4) for k, v in o.items() if k.startswith("team_") or k == "any"})
    return out


def _healthy(doc: dict, sims_h, res_h) -> dict:
    """Odds and 65-game chance if every player stays healthy from here, keyed by player id."""
    idx = {pid: i for i, pid in enumerate(sims_h.ids)}
    return {p["id"]: {"awards": _odds(res_h, idx[p["id"]]), "p65": round(float((sims_h.g65[idx[p["id"]]] >= 65).mean()), 4)}
            for p in doc["players"]}


def assemble(season, cur, sims, res, team_state, bios, inj, pg, params, today, as_of) -> dict:
    idx = {pid: i for i, pid in enumerate(sims.ids)}
    bio = {r["player_id"]: r for r in bios.to_dicts()} if bios is not None else {}
    inj_by = {i["player_id"]: i for i in inj}
    players = []
    for r in cur.to_dicts():
        i = idx[r["player_id"]]
        t = team_state[r["team"]]
        g65 = int(r.get("g65", r["gp"]))
        max_gp = g65 + t["left"]
        b = bio.get(r["player_id"], {})
        poss = max(1.0, r["poss_on"])
        tsa = 2 * (r["fga"] + 0.44 * r["fta"])
        p = {
            "id": r["player_id"], "slug": slugify(r["name"] or r["player_id"]), "name": r["name"], "team": r["team"],
            "pos": b.get("pos"), "jersey": b.get("jersey"), "dob": b.get("dob"), "height_in": b.get("height_in"),
            "weight_lb": b.get("weight_lb"), "draft_year": b.get("draft_year"), "draft_pick": b.get("draft_pick"),
            "experience": b.get("experience"),
            "country": b.get("birth_country"), "country_code": country_code(b.get("birth_country")),
            "gp": int(r["gp"]), "gp65": g65, "gs": int(r["gs"]), "mpg": round(r["min"] / r["gp"], 1),
            "ppg": round(r["pts"] / r["gp"], 1), "rpg": round(r["reb"] / r["gp"], 1), "apg": round(r["ast"] / r["gp"], 1),
            "spg": round(r["stl"] / r["gp"], 1), "bpg": round(r["blk"] / r["gp"], 1),
            "ts": round(r["pts"] / tsa, 3) if tsa else None, "fg3_pct": round(r["fg3m"] / r["fg3a"], 3) if r["fg3a"] else None,
            "ft_pct": round(r["ftm"] / r["fta"], 3) if r["fta"] else None,
            "usage100": round(100 * (r["fga"] + 0.44 * r["fta"] + r["tov"]) / poss, 1),
            **{f"{c}100": round(100 * r[c] / poss, 1) for c in ("ast", "tov", "stl", "blk", "oreb", "dreb", "fg3a", "fta")},
            "fg3a_rate": round(r["fg3a"] / r["fga"], 3) if r["fga"] else None,
            "fta_rate": round(r["fta"] / r["fga"], 3) if r["fga"] else None,
            "impact": round(r["impact"], 1), "impact_season": round(r["impact_season"], 1), "war": round(r["war"], 1),
            "proj_war": [round(_q(sims.war[i], q), 1) for q in (0.1, 0.5, 0.9)],
            "proj_gp": [int(_q(sims.gp[i], q)) for q in (0.1, 0.5, 0.9)],
            "proj_ppg": round(float(sims.ppg[i].mean()), 1),
            "min": round(r["min"]),
            "games_left": t["left"], "max_gp": int(max_gp),
            "can_miss": int(max_gp - 65), "ineligible_65": bool(max_gp < 65) if season >= A.RULE_65_FROM else False,
            # chance of finishing with 65 qualifying games (20+ minutes, two 15-20 minute games allowed)
            "p65": round(float((sims.g65[i] >= 65).mean()), 4) if season >= A.RULE_65_FROM and sims.g65 is not None else None,
            "injury": {k: inj_by[r["player_id"]][k] for k in ("status", "return_date")} if r["player_id"] in inj_by else None,
            "awards": {},
        }
        p["awards"] = _odds(res, i)
        players.append(p)
    # Unique slugs (two players can share a name).
    seen = {}
    for p in players:
        if p["slug"] in seen:
            p["slug"] = f"{p['slug']}-{p['id']}"
        seen[p["slug"]] = 1
    run = {"season": season, "as_of": str(as_of) if as_of else None, "forecast_ts": datetime.now(timezone.utc).isoformat(),
           "n_sims": int(sims.gp.shape[1]), "seed": SEED, "replay": as_of is not None,
           "rating": {"lam": params.lam, "k_pm": params.k_pm, "prior_poss": params.prior_poss, "replacement": REPLACEMENT,
                      "pts_per_win": round(params.pts_per_win, 2)}}
    return {"run": run, "players": players}


def validate(doc: dict) -> None:
    """Every award: single-winner odds sum to 1; team awards fill exactly their slots (5 per team);
    P(1st team) ≤ P(any team); players who can't reach 65 games get zero for 65-game awards."""
    ps = doc["players"]
    tol = 0.00005 * len(ps) + 1e-6       # published odds are rounded to 4 decimals per player
    for award, spec in A.AWARDS.items():
        if award not in ps[0]["awards"]:
            continue
        if spec["picks"] == 1:
            tot = sum(p["awards"][award] for p in ps)
            if abs(tot - 1) > tol:
                raise ValueError(f"{award} probabilities sum to {tot}")
        else:
            tot = sum(p["awards"][award]["any"] for p in ps)
            if abs(tot - spec["picks"]) > len(spec["groups"]) * tol:
                raise ValueError(f"{award} selections sum to {tot}, expected {spec['picks']}")
            for k, (_key, n) in enumerate(spec["groups"], 1):
                st = sum(p["awards"][award][f"team_{k}"] for p in ps)
                if abs(st - n) > tol:
                    raise ValueError(f"{award} team {k} sums to {st}")
            for p in ps:
                if p["awards"][award]["team_1"] > p["awards"][award]["any"] + 1e-9:
                    raise ValueError(f"non-monotone {award} odds for {p['name']}")
        if "g65" in spec["rules"]:
            for p in ps:
                v = p["awards"][award]
                if p["ineligible_65"] and (v if spec["picks"] == 1 else v["any"]) > 0:
                    raise ValueError(f"{p['name']} cannot reach 65 games but has {award} odds")
