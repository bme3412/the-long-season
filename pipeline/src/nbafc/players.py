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
from datetime import date, datetime, timezone

import numpy as np
import polars as pl

from .normalize_players import load_player_games

from .models import awards as A
from .models.players import REPLACEMENT, current, load_params
from .paths import DATA, FORECASTS, NORMALIZED, RAW
from .simulate.players import binomial_team_wins, remaining_out_games, simulate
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
            out.append({"team": tm.abbr if tm else None, "player_id": str((i.get("athlete") or {}).get("id", "")),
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
    prior_all_nba = dict(zip(tbl["player_id"], tbl["prior_all_nba"]))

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
        if i["status"] == "Out" and i["player_id"] and i["team"]:
            rd = date.fromisoformat(i["return_date"]) if i.get("return_date") else None
            out_until[i["player_id"]] = remaining_out_games(left_df, i["team"], rd, today) if rd else team_state[i["team"]]["left"] // 2

    sims = simulate(cur, recent_mpg, team_state, team_wins, ORDER, out_until, params.pts_per_win, n=n, seed=SEED)
    extra = {"prior_all_nba": np.array([prior_all_nba.get(pid, 0) for pid in sims.ids], dtype=float)[:, None] * np.ones((1, n))}
    res = {}
    for award, m in models.items():
        res[award] = A.simulate_award(award, np.array(m["theta"]), sims, season, extra)

    doc = assemble(season, cur, sims, res, team_state, bios, inj, pg, params, today, as_of)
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
    return hashlib.sha1(json.dumps([models, params.lam, params.k_pm, params.prior_poss, n, SEED, "team-sims-v1"]).encode()).hexdigest()[:10]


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


def assemble(season, cur, sims, res, team_state, bios, inj, pg, params, today, as_of) -> dict:
    idx = {pid: i for i, pid in enumerate(sims.ids)}
    bio = {r["player_id"]: r for r in bios.to_dicts()} if bios is not None else {}
    inj_by = {i["player_id"]: i for i in inj}
    players = []
    for r in cur.to_dicts():
        i = idx[r["player_id"]]
        t = team_state[r["team"]]
        max_gp = r["gp"] + t["left"]
        b = bio.get(r["player_id"], {})
        poss = max(1.0, r["poss_on"])
        tsa = 2 * (r["fga"] + 0.44 * r["fta"])
        p = {
            "id": r["player_id"], "slug": slugify(r["name"] or r["player_id"]), "name": r["name"], "team": r["team"],
            "pos": b.get("pos"), "jersey": b.get("jersey"), "dob": b.get("dob"), "height_in": b.get("height_in"),
            "weight_lb": b.get("weight_lb"), "draft_year": b.get("draft_year"), "draft_pick": b.get("draft_pick"),
            "experience": b.get("experience"),
            "gp": int(r["gp"]), "gs": int(r["gs"]), "mpg": round(r["min"] / r["gp"], 1),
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
            "injury": {k: inj_by[r["player_id"]][k] for k in ("status", "return_date")} if r["player_id"] in inj_by else None,
            "awards": {},
        }
        for award, out in res.items():
            if "win" in out:
                p["awards"][award] = round(float(out["win"][i]), 4)
            else:
                p["awards"][award] = {k: round(float(out[k][i]), 4) for k in ("team_1", "team_2", "team_3", "any")}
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
    ps = doc["players"]
    tol = 0.00005 * len(ps) + 1e-6       # published odds are rounded to 4 decimals per player
    mvp = sum(p["awards"]["mvp"] for p in ps)
    if abs(mvp - 1) > tol:
        raise ValueError(f"MVP probabilities sum to {mvp}")
    any15 = sum(p["awards"]["all_nba"]["any"] for p in ps)
    if abs(any15 - 15) > 3 * tol:
        raise ValueError(f"All-NBA selections sum to {any15}, expected 15")
    for team in (1, 2, 3):
        s = sum(p["awards"]["all_nba"][f"team_{team}"] for p in ps)
        if abs(s - 5) > tol:
            raise ValueError(f"All-NBA team {team} sums to {s}")
    for p in ps:
        a = p["awards"]["all_nba"]
        if a["team_1"] > a["any"] + 1e-9:
            raise ValueError(f"non-monotone award odds for {p['name']}")
        if p["ineligible_65"] and (p["awards"]["mvp"] > 0 or a["any"] > 0):
            raise ValueError(f"{p['name']} cannot reach 65 games but has award odds")
