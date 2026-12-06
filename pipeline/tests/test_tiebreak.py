import numpy as np

from nbafc.simulate.engine import CONF_OF, DIV_OF
from nbafc.simulate.tiebreak import seed_all
from nbafc.teams import INDEX


def _blank():
    S = 1
    wins = np.zeros((S, 30), np.int64)
    h2h_w = np.zeros((S, 30, 30))
    h2h_g = np.zeros((30, 30))
    div_w = np.zeros((S, 30)); div_g = np.full(30, 16.0)
    conf_w = np.zeros((S, 30)); conf_g = np.full(30, 52.0)
    pdiff = np.zeros((S, 30)); rnd = np.random.default_rng(0).random((S, 30))
    # distinct win totals so only the teams we tie are tied
    for i in range(30):
        wins[0, i] = 20 + i
    return wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd


def _seeds(*a):
    seeds, leaders = seed_all(*a[:8], CONF_OF, DIV_OF, a[8])
    return seeds[0], leaders[0]


def test_two_team_head_to_head():
    wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd = _blank()
    bos, mia = INDEX["BOS"], INDEX["MIA"]
    wins[0, bos] = wins[0, mia] = 60
    h2h_g[bos, mia] = h2h_g[mia, bos] = 3
    h2h_w[0, mia, bos] = 2; h2h_w[0, bos, mia] = 1
    conf_w[0, bos] = 45  # BOS better conf record, but h2h comes first
    seeds, _ = _seeds(wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd)
    east = list(seeds[0])
    assert east.index(mia) < east.index(bos)


def test_two_team_falls_through_to_conference_record():
    wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd = _blank()
    bos, mia = INDEX["BOS"], INDEX["MIA"]  # different divisions; neither leads (both tie at 61 below leaders? make leaders)
    wins[0, bos] = wins[0, mia] = 30
    h2h_g[bos, mia] = h2h_g[mia, bos] = 2
    h2h_w[0, mia, bos] = 1; h2h_w[0, bos, mia] = 1
    conf_w[0, bos] = 30; conf_w[0, mia] = 25
    seeds, leaders = _seeds(wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd)
    assert not leaders[bos] and not leaders[mia]
    east = list(seeds[0])
    assert east.index(bos) < east.index(mia)


def test_multi_team_division_leader_first():
    wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd = _blank()
    # Make CLE lead the Central with 55 wins; tie CLE with NYK and ORL (leaders elsewhere are higher)
    t = [INDEX["CLE"], INDEX["NYK"], INDEX["ORL"]]
    for x in t:
        wins[0, x] = 55
    for x in ("CHI", "DET", "IND", "MIL"):
        wins[0, INDEX[x]] = min(wins[0, INDEX[x]], 40)
    # NYK and ORL are not division leaders (their divisions have a better team)
    wins[0, INDEX["BOS"]] = 62; wins[0, INDEX["MIA"]] = 63
    # give NYK a dominant h2h vs both; CLE still wins via division-leader criterion
    for o in (t[0], t[2]):
        h2h_g[t[1], o] = h2h_g[o, t[1]] = 2; h2h_w[0, t[1], o] = 2
    seeds, leaders = _seeds(wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, rnd)
    assert leaders[t[0]] and not leaders[t[1]] and not leaders[t[2]]
    east = list(seeds[0])
    pos = [east.index(x) for x in t]
    assert pos[0] < pos[1] < pos[2]  # CLE (leader), then NYK (h2h restart, two-team), then ORL


def test_seeds_are_a_permutation():
    rng = np.random.default_rng(1)
    S = 200
    wins = rng.integers(20, 60, (S, 30)).astype(np.int64)
    h2h_w = rng.integers(0, 3, (S, 30, 30)).astype(float)
    h2h_g = np.full((30, 30), 3.0)
    args = (wins, h2h_w, h2h_g, rng.random((S, 30)) * 16, np.full(30, 16.0), rng.random((S, 30)) * 52,
            np.full(30, 52.0), rng.normal(0, 50, (S, 30)))
    seeds, _ = seed_all(*args, CONF_OF, DIV_OF, rng.random((S, 30)))
    for s in range(S):
        for c in range(2):
            assert sorted(seeds[s, c]) == sorted(np.flatnonzero(CONF_OF == c))
            w = wins[s, seeds[s, c]]
            assert (np.diff(w) <= 0).all()  # tiebreaks never override record
