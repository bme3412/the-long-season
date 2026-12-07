import numpy as np
import polars as pl

from nbafc.models import awards as A
from nbafc.normalize_players import parse_boxscore
from nbafc.simulate.players import PlayerSims, simulate


def _sims(P=40, S=3000, seed=0, gp=None):
    rng = np.random.default_rng(seed)
    war = rng.normal(5, 3, (P, 1)) + rng.normal(0, 1, (P, S))
    return PlayerSims(
        ids=[str(i) for i in range(P)],
        gp=np.full((P, S), 70.0) if gp is None else gp,
        war=war, ppg=rng.normal(18, 6, (P, 1)) + rng.normal(0, 1, (P, S)),
        impact=war / 2, mpg=np.full((P, S), 32.0),
        team_wpct=rng.uniform(0.3, 0.7, (P, 1)) * np.ones((1, S)),
        team_games=np.full(P, 82.0), min_total=np.full((P, S), 2200.0),
    )


def _static(P=40, **over):
    st = {k: np.zeros(P) for k in ("prior_all_nba", "prior_all_def", "prior_all_star", "stocks_100", "dreb_100", "team_drtg_neg", "prior_ppg", "prior_impact")}
    fl = {"rookie": np.ones(P, bool), "bench": np.ones(P, bool), "returning": np.ones(P, bool)}
    for k, v in over.items():
        (fl if k in fl else st)[k] = v
    return st, fl


def test_single_award_sums_to_one():
    s = _sims()
    out = A.simulate_award("mvp", np.array([1.0, 1.0, 0.5]), s, 2027, *_static())
    assert abs(out["win"].sum() - 1) < 1e-9


def test_team_award_counts_and_monotone():
    s = _sims()
    out = A.simulate_award("all_nba", np.array([1.0, 0.8, 0.5, 0.5, 0.3]), s, 2027, *_static())
    assert abs(out["any"].sum() - 15) < 1e-9
    for k in (1, 2, 3):
        assert abs(out[f"team_{k}"].sum() - 5) < 1e-9
    assert (out["team_1"] <= out["any"] + 1e-12).all()


def test_players_short_of_65_games_get_zero():
    gp = np.full((40, 3000), 70.0)
    gp[0] = 60.0            # best player can't reach 65 in any world
    s = _sims(gp=gp)
    s.war[0] += 50
    out = A.simulate_award("mvp", np.array([1.0, 1.0, 0.5]), s, 2027, *_static())
    assert out["win"][0] == 0
    # before the 65-game rule, the same player is eligible (60 ≥ 0.6 × 82)
    assert A.simulate_award("mvp", np.array([1.0, 1.0, 0.5]), s, 2023, *_static())["win"][0] > 0.5


def test_rookie_and_bench_rules():
    s = _sims()
    rookie = np.zeros(40, bool); rookie[[3, 7, 9]] = True
    out = A.simulate_award("roy", np.array([1.0, 1.0, 0.5, 0.5]), s, 2027, *_static(rookie=rookie))
    assert out["win"][~rookie].sum() == 0 and abs(out["win"].sum() - 1) < 1e-9
    teams = A.simulate_award("all_rookie", np.array([1.0, 1.0, 0.5, 0.5]), s, 2027, *_static(rookie=np.arange(40) < 20))
    assert abs(teams["any"].sum() - 10) < 1e-9 and teams["any"][20:].sum() == 0
    bench = np.zeros(40, bool); bench[:6] = True
    smoy = A.simulate_award("smoy", np.array([1.0, 0.5, 0.2, 0.2]), s, 2027, *_static(bench=bench))
    assert smoy["win"][6:].sum() == 0


def test_all_star_fills_24_spots_without_games_rule():
    gp = np.full((40, 3000), 30.0)          # nobody can reach 65 games: All-Star has no minimum
    s = _sims(gp=gp)
    out = A.simulate_award("all_star", np.array([1.0, 1.0, 0.5, 0.5, 0.5, 0.2]), s, 2027, *_static(prior_all_star=np.zeros(40)))
    assert abs(out["any"].sum() - 24) < 1e-9 and out["any"].max() <= 1


def test_conditional_logit_recovers_preference():
    rng = np.random.default_rng(3)
    data = []
    for season in range(30):
        X = rng.normal(size=(60, 2))
        s = 2.0 * X[:, 0]                       # voters care only about feature 0
        winner = int(np.argmax(s + rng.gumbel(size=60)))
        data.append((X, np.ones(60, bool), [winner], season, None))
    A.AWARDS["_t"] = {"features": ["a", "b"], "picks": 1, "groups": [("x", 1)]}
    th = A.fit("_t", data, l2=0.01)
    del A.AWARDS["_t"]
    assert th[0] > 1.0 and abs(th[1]) < 0.6


def _box(points_a, points_b, score_a, score_b):
    def side(tid, pts):
        return {"team": {"id": tid}, "statistics": [{"keys": ["minutes", "points"], "athletes": [
            {"athlete": {"id": f"{tid}{i}", "displayName": f"P{i}"}, "starter": i < 5, "didNotPlay": False,
             "stats": ["24", str(p)]} for i, p in enumerate(pts)]}]}
    return {"header": {"competitions": [{"competitors": [{"team": {"id": "2"}, "score": str(score_a)},
                                                         {"team": {"id": "17"}, "score": str(score_b)}]}]},
            "boxscore": {"players": [side("2", points_a), side("17", points_b)]}}


def test_boxscore_points_must_match_score():
    rows, ok = parse_boxscore(_box([20] * 5, [18] * 5, 100, 90))
    assert ok and len(rows) == 10 and {r["team"] for r in rows} == {"BOS", "BKN"}
    _, ok = parse_boxscore(_box([20] * 5, [10] * 5, 100, 90))     # 50 vs 90: corrupt
    assert not ok
    _, ok = parse_boxscore(_box([0] * 5, [0] * 5, 100, 90))       # empty box score
    assert not ok


def test_player_sim_reproducible_and_bounded():
    cur = pl.DataFrame([{"player_id": "1", "team": "BOS", "gp": 20, "min": 700.0, "pts": 500.0, "poss_on": 1500.0,
                         "impact": 4.0, "impact_season": 4.5, "impact_sd": 2.0, "war": 3.0}])
    ts = {"BOS": {"gp": 20, "left": 62, "poss_pg": 99.0}}
    tw = np.random.default_rng(0).integers(30, 60, size=(500, 30)).astype(np.int16)
    order = ["ATL", "BOS"] + [f"T{i}" for i in range(28)]
    a = simulate(cur, {"1": 35.0}, ts, tw, order, {}, 30.0, n=400, seed=5)
    b = simulate(cur, {"1": 35.0}, ts, tw, order, {}, 30.0, n=400, seed=5)
    assert np.array_equal(a.war, b.war)
    assert a.gp.min() >= 20 and a.gp.max() <= 82
    out = simulate(cur, {"1": 35.0}, ts, tw, order, {"1": 62}, 30.0, n=400, seed=5)   # ruled out for the rest
    assert (out.gp == 20).all()


def _toy_games(n_games=6):
    """Two teams, five players each; player A1 is a star (scores a lot), B-team average."""
    from datetime import date, timedelta
    rows = []
    for g in range(n_games):
        gid, d = f"g{g}", date(2026, 11, 1) + timedelta(days=2 * g)
        for team, opp, star in (("BOS", "NYK", True), ("NYK", "BOS", False)):
            for k in range(5):
                pts = 30.0 if (star and k == 0) else 14.0
                rows.append({"game_id": gid, "season": 2027, "season_type": "regular", "game_date": d, "team": team, "opp": opp,
                             "player_id": f"{team}{k}", "name": f"{team}{k}", "starter": True, "dnp": False, "min": 48.0,
                             "pts": pts, "fga": pts / 1.2, "fta": 2.0, "fg3a": 4.0, "ast": 3.0 + 5 * (star and k == 0), "tov": 2.0,
                             "oreb": 1.0, "dreb": 4.0, "reb": 5.0, "stl": 1.0, "blk": 0.5, "pf": 2.0, "pm": 0.0,
                             "fgm": pts / 2.4, "fg3m": 1.0, "ftm": 1.5})
    return pl.DataFrame(rows)


def test_model_c_removing_a_starter_changes_rating():
    from nbafc.models.player_team import current_state
    from nbafc.models.players import RATE_COLS, RatingParams
    p = RatingParams(beta={c: (0.5 if c in ("pts", "ast") else -0.3 if c in ("fga", "tov") else 0.0) for c in RATE_COLS},
                     intercept=-5.0, lam=0.0, prior_poss=200.0)
    st = current_state(_toy_games(), p, 2027)
    full = st.c("BOS")
    assert full is not None and st.n_games("BOS") == 6
    without_star = st.c("BOS", excluded={"BOS0"})
    assert without_star < full                    # the star outrates the rest, so losing him hurts
    assert st.c("BOS", excluded={"BOS9"}) == full  # excluding someone not in the rotation changes nothing


def test_injury_athlete_id_from_links():
    from nbafc.ingest.espn import injury_athlete_id
    assert injury_athlete_id({"links": [{"href": "https://example.com/nba/player/_/id/4397020/some-name"}]}) == "4397020"
    assert injury_athlete_id({"id": 7}) == "7"
    assert injury_athlete_id({"links": []}) is None


def test_65_game_rule_counts_20_minute_games():
    import polars as pl
    from datetime import date
    from nbafc.models.awards import eligible
    from nbafc.models.players import _combine_player
    # 66 appearances: 60 at 30 min, 3 at 17 min, 3 at 5 min -> 60 + 2 = 62 qualifying games
    mins = [30.0] * 60 + [17.0] * 3 + [5.0] * 3
    rows = pl.DataFrame({"player_id": "1", "season": 2027, "impact_season": 0.0, "poss_on": 100.0,
                         "min": [sum(mins)], "gp": [len(mins)],
                         "n20": [sum(m >= 20 for m in mins)], "n15": [sum(15 <= m < 20 for m in mins)]})
    c = _combine_player(rows)
    assert c["g65"][0] == 62
    assert not eligible(np.array([66.0]), np.array([82.0]), 2027, np.array([62.0]))[0]
    assert eligible(np.array([66.0]), np.array([82.0]), 2027)[0]       # no minutes data: falls back to appearances


def test_availability_history_uses_only_earlier_seasons_and_shapes_absences():
    from datetime import date, timedelta
    from nbafc.simulate.players import availability_history
    rows = []
    d0 = date(2024, 10, 22)
    for season in (2025, 2027):          # 2027 = the season being forecast: must never be read
        start = date(season - 1, 10, 22)
        for g in range(80):
            day = start + timedelta(days=2 * g)
            for pid in range(12):
                # in 2025, player 0 gets hurt after Dec 7 and misses the rest of the season
                hurt = season == 2025 and pid == 0 and day >= date(season - 1, 12, 7)
                rows.append({"season": season, "team": "BOS", "player_id": str(pid), "game_id": f"{season}-{g}",
                             "game_date": day, "min": 0.0 if hurt else 30.0})
    pg = pl.DataFrame(rows)
    h = availability_history(pg, 2027, date(2026, 12, 7))
    pooled = np.concatenate(list(h.values()))
    assert len(pooled) == 12                 # one season of history (2025), twelve players
    assert pooled.min() == 0.0 and np.isclose(np.sort(pooled)[1:], 1.0).all()


def test_healthy_mode_plays_every_available_game():
    cur = pl.DataFrame([{"player_id": "1", "team": "BOS", "gp": 15, "min": 525.0, "pts": 400.0, "poss_on": 1100.0,
                         "impact": 4.0, "impact_season": 4.5, "impact_sd": 2.0, "war": 2.0}])
    ts = {"BOS": {"gp": 20, "left": 62, "poss_pg": 99.0}}
    tw = np.random.default_rng(0).integers(30, 60, size=(300, 30)).astype(np.int16)
    order = ["ATL", "BOS"] + [f"T{i}" for i in range(28)]
    out = simulate(cur, {"1": 35.0}, ts, tw, order, {"1": 5}, 30.0, n=300, seed=3, healthy=True)
    assert (out.gp == 15 + 62 - 5).all()    # misses only the 5 games he's already ruled out of
