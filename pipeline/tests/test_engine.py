import numpy as np
import pytest

from nbafc.simulate.engine import CONF_OF, Schedule, SimConfig, simulate


def _schedule(seed=0, n_rem=600, n_done=300):
    rng = np.random.default_rng(seed)
    def games(n, day0):
        h, a, d = [], [], []
        day = day0
        while len(h) < n:
            perm = rng.permutation(30)
            for i in range(0, 30, 2):
                h.append(perm[i]); a.append(perm[i + 1]); d.append(day)
            day += 1
        return (np.array(h[:n], dtype=np.int64), np.array(a[:n], dtype=np.int64), np.array(d[:n], dtype=np.int64))
    dh, da, _ = games(n_done, 0)
    rh, ra, rd = games(n_rem, 1000)
    margins = rng.choice([-1, 1], n_done) * rng.integers(1, 25, n_done)
    return Schedule(dh, da, margins, rh, ra, np.full(n_rem, 2.3), rd, [str(i) for i in range(n_rem)])


@pytest.fixture(scope="module")
def result():
    sch = _schedule()
    rating = np.linspace(-6, 6, 30)
    return sch, simulate(rating, sch, SimConfig(n_sims=4000, seed=7, sigma_team=1.5, dyn_k=17))


def test_one_champion_and_sixteen_playoff_teams(result):
    _, r = result
    assert ((r.round == 5).sum(1) == 1).all()
    assert ((r.round >= 1).sum(1) == 16).all()
    for c in range(2):
        assert ((r.round[:, CONF_OF == c] >= 4).sum(1) == 1).all()
        assert ((r.round[:, CONF_OF == c] >= 1).sum(1) == 8).all()
        assert (r.playin[:, CONF_OF == c].sum(1) == 4).all()


def test_round_monotonic_and_seed_distribution(result):
    _, r = result
    for k in range(1, 5):
        assert ((r.round >= k + 1).mean(0) <= (r.round >= k).mean(0) + 1e-12).all()
    for c in range(2):
        seeds = r.seed[:, CONF_OF == c]
        assert (np.sort(seeds, 1) == np.arange(1, 16)).all()


def test_completed_games_preserved(result):
    sch, r = result
    done_w = np.zeros(30)
    for h, a, m in zip(sch.done_h, sch.done_a, sch.done_margin):
        done_w[h if m > 0 else a] += 1
    games = np.bincount(np.concatenate([sch.rem_h, sch.rem_a]), minlength=30)
    assert (r.wins >= done_w).all()
    assert (r.wins <= done_w + games).all()
    # total wins per sim = total games
    assert (r.wins.sum(1) == len(sch.done_h) + len(sch.rem_h)).all()


def test_reproducible_with_seed():
    sch = _schedule(3, n_rem=200)
    rating = np.linspace(-5, 5, 30)
    a = simulate(rating, sch, SimConfig(n_sims=1000, seed=11))
    b = simulate(rating, sch, SimConfig(n_sims=1000, seed=11))
    c = simulate(rating, sch, SimConfig(n_sims=1000, seed=12))
    assert (a.wins == b.wins).all() and (a.round == b.round).all()
    assert not (a.wins == c.wins).all()


def test_no_remaining_games_is_deterministic_regular_season():
    sch = _schedule(4, n_rem=0)
    r = simulate(np.zeros(30), sch, SimConfig(n_sims=500, seed=1))
    assert (r.wins == r.wins[0]).all()


def test_better_team_wins_more():
    sch = _schedule(5, n_rem=900, n_done=0)
    rating = np.zeros(30); rating[0] = 8.0
    r = simulate(rating, sch, SimConfig(n_sims=2000, seed=2, sigma_team=0))
    assert r.wins[:, 0].mean() > np.delete(r.wins.mean(0), 0).max()


def test_pair_slots_never_self_pairs():
    import random
    from nbafc.state import pair_slots
    from nbafc.teams import ABBRS
    rng = random.Random(0)
    for _ in range(500):
        # NBA Cup shape: 8 quarterfinalists short 1 game, some other teams short 2
        qf = rng.sample(ABBRS, 8)
        rest = [t for t in ABBRS if t not in qf]
        deficit = {t: 1 for t in qf} | {t: 2 for t in rng.sample(rest, rng.randint(0, len(rest)))}
        slots = pair_slots(deficit)
        assert all(a != b for a, b in slots)
        used = {}
        for a, b in slots:
            used[a] = used.get(a, 0) + 1
            used[b] = used.get(b, 0) + 1
        assert all(used.get(t, 0) <= n for t, n in deficit.items())
        if sum(deficit.values()) % 2 == 0:
            assert used == {t: n for t, n in deficit.items() if n}


def test_pair_slots_impossible_does_not_crash():
    from nbafc.state import pair_slots
    assert pair_slots({"UTA": 3, "BOS": 1}) == [("UTA", "BOS")]


def test_no_play_in_seeds_7_and_8_go_straight_in():
    sch = _schedule(seed=3)
    r = simulate(np.linspace(-6, 6, 30), sch, SimConfig(n_sims=2000, seed=11, sigma_team=1.5), play_in=False)
    assert not r.playin.any()
    for c in range(2):
        conf = np.flatnonzero(CONF_OF == c)
        made = r.round[:, conf] >= 1
        seed = r.seed[:, conf]
        assert (made == (seed <= 8)).all()      # exactly seeds 1-8 make it; 9 and 10 never do
