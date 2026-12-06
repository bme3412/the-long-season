"""Official NBA tiebreak procedure (NBA Rule Book, "Tie-Break Procedures"),
compiled with Numba and applied independently in every simulation.

Two-team ties:  head-to-head; division leader; division W% (same division only);
                conference W%; W% vs playoff-eligible teams in own conference;
                W% vs playoff-eligible teams in other conference; point differential;
                random draw.
Multi-team:     division leader; head-to-head among all tied; division W% (all same
                division); conference W%; vs playoff-eligible own conf; vs
                playoff-eligible other conf; point differential; random draw.
If a criterion separates a multi-team tie only partially, each remaining tied
subgroup restarts the procedure from the top (two-team or multi-team as applicable).

Documented approximation: "playoff-eligible" is defined as finishing in the top 10
of the conference by record (ties at 10th included), computed before tiebreaks.
"""
from __future__ import annotations

import numpy as np
from numba import njit

EPS = 1e-9


@njit(cache=True)
def _pct(w, g):
    return w / g if g > 0 else 0.5


@njit(cache=True)
def _criterion(c, grp, n, h2h_w, h2h_g, divleader, div_of, div_w, div_g, conf_w, conf_g,
               elig, conf_of, pdiff, rnd, out):
    """Fill out[:n] with criterion c's value for each team in grp[:n].
    Returns False if the criterion is not applicable."""
    if c == 0:  # head-to-head among the tied group
        for i in range(n):
            t = grp[i]
            w = 0.0
            g = 0.0
            for j in range(n):
                if i != j:
                    o = grp[j]
                    w += h2h_w[t, o]
                    g += h2h_g[t, o]
            out[i] = _pct(w, g)
        return True
    if c == 1:  # division leader
        for i in range(n):
            out[i] = 1.0 if divleader[grp[i]] else 0.0
        return True
    if c == 2:  # division record, only if all in same division
        d = div_of[grp[0]]
        for i in range(1, n):
            if div_of[grp[i]] != d:
                return False
        for i in range(n):
            out[i] = _pct(div_w[grp[i]], div_g[grp[i]])
        return True
    if c == 3:
        for i in range(n):
            out[i] = _pct(conf_w[grp[i]], conf_g[grp[i]])
        return True
    if c == 4 or c == 5:  # vs playoff-eligible teams, own (4) / other (5) conference
        for i in range(n):
            t = grp[i]
            w = 0.0
            g = 0.0
            for o in range(30):
                if o == t or not elig[o]:
                    continue
                same = conf_of[o] == conf_of[t]
                if (c == 4 and same) or (c == 5 and not same):
                    w += h2h_w[t, o]
                    g += h2h_g[t, o]
            out[i] = _pct(w, g)
        return True
    if c == 6:
        for i in range(n):
            out[i] = pdiff[grp[i]]
        return True
    # c == 7: random draw
    for i in range(n):
        out[i] = rnd[grp[i]]
    return True


@njit(cache=True)
def _resolve(order, n_total, wins, use_divleader, h2h_w, h2h_g, divleader, div_of, div_w, div_g,
             conf_w, conf_g, elig, conf_of, pdiff, rnd):
    """Sort order[:n_total] (team ids) by wins desc, then break ties in place."""
    # insertion sort by wins desc
    for i in range(1, n_total):
        x = order[i]
        j = i - 1
        while j >= 0 and wins[order[j]] < wins[x]:
            order[j + 1] = order[j]
            j -= 1
        order[j + 1] = x
    # segment stack
    st_s = np.empty(64, np.int64)
    st_e = np.empty(64, np.int64)
    sp = 0
    i = 0
    while i < n_total:
        j = i + 1
        while j < n_total and wins[order[j]] == wins[order[i]]:
            j += 1
        if j - i > 1:
            st_s[sp] = i
            st_e[sp] = j
            sp += 1
        i = j
    grp = np.empty(30, np.int64)
    vals = np.empty(30)
    two = np.array([0, 1, 2, 3, 4, 5, 6, 7])
    multi = np.array([1, 0, 2, 3, 4, 5, 6, 7])
    while sp > 0:
        sp -= 1
        s = st_s[sp]
        e = st_e[sp]
        n = e - s
        for k in range(n):
            grp[k] = order[s + k]
        seq = two if n == 2 else multi
        for ci in range(8):
            c = seq[ci]
            if c == 1 and not use_divleader:
                continue
            if not _criterion(c, grp, n, h2h_w, h2h_g, divleader, div_of, div_w, div_g,
                              conf_w, conf_g, elig, conf_of, pdiff, rnd, vals):
                continue
            mn = vals[0]
            mx = vals[0]
            for k in range(1, n):
                mn = min(mn, vals[k])
                mx = max(mx, vals[k])
            if mx - mn <= EPS:
                continue
            # sort grp by vals desc
            for a in range(1, n):
                xv = vals[a]
                xg = grp[a]
                b = a - 1
                while b >= 0 and vals[b] < xv:
                    vals[b + 1] = vals[b]
                    grp[b + 1] = grp[b]
                    b -= 1
                vals[b + 1] = xv
                grp[b + 1] = xg
            for k in range(n):
                order[s + k] = grp[k]
            # push remaining tied subgroups (restart from the top)
            a = 0
            while a < n:
                b = a + 1
                while b < n and abs(vals[b] - vals[a]) <= EPS:
                    b += 1
                if b - a > 1:
                    st_s[sp] = s + a
                    st_e[sp] = s + b
                    sp += 1
                a = b
            break


@njit(cache=True)
def seed_all(wins, h2h_w, h2h_g, div_w, div_g, conf_w, conf_g, pdiff, conf_of, div_of, rnd):
    """wins etc. are per-sim arrays (S, 30) / (S, 30, 30). Returns seeds (S, 2, 15) of team ids
    and divleader (S, 30)."""
    S = wins.shape[0]
    seeds = np.empty((S, 2, 15), np.int64)
    leaders = np.zeros((S, 30), np.bool_)
    conf_teams = np.empty((2, 15), np.int64)
    cc = np.zeros(2, np.int64)
    for t in range(30):
        c = conf_of[t]
        conf_teams[c, cc[c]] = t
        cc[c] += 1
    div_teams = np.empty((6, 5), np.int64)
    dc = np.zeros(6, np.int64)
    for t in range(30):
        d = div_of[t]
        div_teams[d, dc[d]] = t
        dc[d] += 1
    tmp = np.empty(30, np.int64)
    for s in range(S):
        w = wins[s]
        # playoff-eligibility proxy: top 10 by record per conference
        elig = np.zeros(30, np.bool_)
        for c in range(2):
            ws = np.sort(w[conf_teams[c]])[::-1]
            thr = ws[9]
            for k in range(15):
                t = conf_teams[c, k]
                if w[t] >= thr:
                    elig[t] = True
        divleader = np.zeros(30, np.bool_)
        for d in range(6):
            for k in range(5):
                tmp[k] = div_teams[d, k]
            _resolve(tmp, 5, w, False, h2h_w[s], h2h_g, divleader, div_of, div_w[s], div_g,
                     conf_w[s], conf_g, elig, conf_of, pdiff[s], rnd[s])
            divleader[tmp[0]] = True
        for c in range(2):
            for k in range(15):
                tmp[k] = conf_teams[c, k]
            _resolve(tmp, 15, w, True, h2h_w[s], h2h_g, divleader, div_of, div_w[s], div_g,
                     conf_w[s], conf_g, elig, conf_of, pdiff[s], rnd[s])
            for k in range(15):
                seeds[s, c, k] = tmp[k]
        leaders[s] = divleader
    return seeds, leaders
