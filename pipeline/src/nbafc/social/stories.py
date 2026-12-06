"""Deterministic story detection for social posts.

Reads the published forecast (history + daily snapshots) and returns ranked, newsworthy
"stories". Every number a post may use is pre-formatted here, in `facts`; the wording step
may only rephrase these facts and is validated against them. No model is involved here.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import polars as pl

from ..paths import NORMALIZED, WEB_DATA
from ..teams import BY_ABBR

ET = ZoneInfo("America/New_York")


@dataclass
class Story:
    id: str
    kind: str                       # race | mover | threshold | upset | game | since_opening
    score: float                    # newsworthiness, comparable across kinds
    teams: list[str]                # abbrs featured (used for rotation / dedupe)
    angle: str                      # one line for the writer: why this is interesting
    facts: dict[str, str]           # the ONLY numbers/claims a post may use
    card: dict                      # spec for the 16:9 image card
    timing: str = "morning"         # morning | pregame
    alt: str = ""                   # alt text for the card (deterministic)


def pct(p: float) -> str:
    v = p * 100
    if v < 1:
        return "<1%"
    if v > 99:
        return ">99%"
    return f"{v:.0f}%"


def pts(d: float) -> str:
    return f"{abs(d) * 100:.0f}"


def _name(a: str) -> str:
    return BY_ABBR[a].name


def _full(a: str) -> str:
    t = BY_ABBR[a]
    return f"{t.location} {t.name}"


def _poss(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _fmt_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def _load(model: str):
    hist = json.loads((WEB_DATA / f"history-{model}.json").read_text())
    latest = json.loads((WEB_DATA / f"latest-{model}.json").read_text())
    snapdir = WEB_DATA / "snapshots" / model
    snaps = {p.stem: p for p in snapdir.glob("*.json")}
    return hist, latest, snaps


def detect(model: str = "blend", today: date | None = None, recent_teams: set[str] | None = None) -> tuple[list[Story], dict]:
    hist, latest, snaps = _load(model)
    dates: list[str] = hist["dates"]
    H = hist["teams"]
    n = len(dates)
    i_now = n - 1
    i_day = max(0, n - 2)
    i_week = max(0, n - 8)
    today = today or datetime.now(ET).date()
    recent_teams = recent_teams or set()
    teams = {t["abbr"]: t for t in latest["teams"]}
    stories: list[Story] = []

    # ---- 1. Title race (always available) -------------------------------------------
    order = sorted(H, key=lambda a: -H[a]["p_champ"][i_now])
    top = order[:5]
    leader_week = max(H, key=lambda a: H[a]["p_champ"][i_week])
    leader_day = max(H, key=lambda a: H[a]["p_champ"][i_day])
    lead = H[top[0]]["p_champ"][i_now] - H[top[1]]["p_champ"][i_now]
    score = 0.35
    angle = f"{_name(top[0])} remain the title favorite."
    if leader_day != top[0]:
        score, angle = 1.6, f"New title favorite: {_name(top[0])} overtook {_name(leader_day)} since yesterday."
    elif leader_week != top[0]:
        score, angle = 1.0, f"{_name(top[0])} took over as title favorite this week from {_name(leader_week)}."
    elif lead < 0.02:
        score, angle = 0.8, f"The title race at the top is nearly a dead heat."
    facts = {"date": _fmt_day(dates[i_now])}
    for k, a in enumerate(top, 1):
        facts[f"team{k}"] = _name(a)
        facts[f"team{k}_title"] = pct(H[a]["p_champ"][i_now])
        facts[f"team{k}_title_week_ago"] = pct(H[a]["p_champ"][i_week])
    facts["field_title"] = pct(max(0.0, 1 - sum(H[a]["p_champ"][i_now] for a in top)))
    stories.append(Story(
        id="race", kind="race", score=score, teams=top[:1], angle=angle, facts=facts,
        card={"type": "race", "title": "Chance to win the 2026–27 title",
              "rows": [{"abbr": a, "p": H[a]["p_champ"][i_now], "p_week": H[a]["p_champ"][i_week]} for a in top],
              "date": dates[i_now]},
        alt="Bar chart of championship chances: " + ", ".join(f"{_name(a)} {pct(H[a]['p_champ'][i_now])}" for a in top) + ".",
    ))

    # ---- 2/3. Movers and threshold crossings (playoff and title odds) ---------------
    def record_over(a: str, i0: int) -> str:
        w = H[a]["w"][i_now] - H[a]["w"][i0]
        l = H[a]["l"][i_now] - H[a]["l"][i0]
        return f"{w}-{l}"

    def mover(metric: str, i0: int, window: str, scale: float, label: str):
        best = None
        for a in H:
            s = H[a][metric]
            before, now = s[i0], s[i_now]
            if max(before, now) < 0.03 or min(before, now) > 0.97:
                continue
            d = now - before
            if best is None or abs(d) > abs(best[1]):
                best = (a, d, before, now)
        if not best:
            return None
        a, d, before, now = best
        sc = abs(d) / scale
        if a in recent_teams:
            sc *= 0.6
        up = d > 0
        f = {"team": _name(a), "team_full": _full(a), "before": pct(before), "now": pct(now),
             "change_pts": pts(d), "direction": "up" if up else "down", "window": window,
             "record": f"{H[a]['w'][i_now]}-{H[a]['l'][i_now]}", "record_in_window": record_over(a, i0),
             "metric": label}
        series = H[a][metric][max(0, i0 - 7):]
        return Story(
            id=f"mover-{metric}-{window.replace(' ', '-')}", kind="mover", score=sc, teams=[a],
            angle=f"{_name(a)} {'climbed' if up else 'fell'} {pts(d)} points in {label} {window}.",
            facts=f,
            card={"type": "mover", "abbr": a, "label": label, "before": before, "now": now, "window": window,
                  "series": series, "dates": dates[max(0, i0 - 7):], "record": f["record"]},
            alt=f"{_full(a)}: chance to {label.replace('chance to ', '')} went from {pct(before)} to {pct(now)} {window}.",
        )

    for metric, label in (("p_playoffs", "chance to make the playoffs"), ("p_champ", "chance to win the title")):
        scale_day, scale_week = (0.15, 0.30) if metric == "p_playoffs" else (0.03, 0.06)
        for i0, window, scale in ((i_day, "since yesterday", scale_day), (i_week, "in the past week", scale_week)):
            s = mover(metric, i0, window, scale, label)
            if s:
                stories.append(s)

    for a in H:
        b, c = H[a]["p_playoffs"][i_day], H[a]["p_playoffs"][i_now]
        if (b < 0.5) != (c < 0.5) and abs(c - b) >= 0.04:
            up = c > b
            sc = 0.9 + abs(c - b) / 0.2 - (0.3 if a in recent_teams else 0)
            stories.append(Story(
                id=f"threshold-{a}", kind="threshold", score=sc, teams=[a],
                angle=f"{_name(a)} are now {'more likely than not to make' if up else 'more likely than not to miss'} the playoffs.",
                facts={"team": _name(a), "team_full": _full(a), "before": pct(b), "now": pct(c),
                       "record": f"{H[a]['w'][i_now]}-{H[a]['l'][i_now]}",
                       "status_now": "more likely than not to make the playoffs" if up else "more likely than not to miss the playoffs"},
                card={"type": "mover", "abbr": a, "label": "chance to make the playoffs", "before": b, "now": c,
                      "window": "since yesterday", "series": H[a]["p_playoffs"][max(0, i_day - 7):],
                      "dates": dates[max(0, i_day - 7):], "record": f"{H[a]['w'][i_now]}-{H[a]['l'][i_now]}", "mark50": True},
                alt=f"{_full(a)} playoff chances crossed 50%: {pct(b)} to {pct(c)}.",
            ))

    # ---- 4. Upsets from the last completed day --------------------------------------
    last_day = latest["run"].get("last_completed_date")
    pre = snaps.get(last_day)  # snapshot as of that morning holds the pregame odds
    if last_day and pre:
        pre_up = {u["game_id"]: u for u in json.loads(pre.read_text())["upcoming"]}
        g = pl.read_parquet(NORMALIZED / "games.parquet").filter(
            (pl.col("status") == "final") & (pl.col("game_date").cast(pl.Utf8) == last_day))
        for r in g.iter_rows(named=True):
            u = pre_up.get(r["game_id"])
            if not u:
                continue
            home_won = r["home_score"] > r["away_score"]
            p_win = u["p_home"] if home_won else 1 - u["p_home"]
            if p_win >= 0.35:
                continue
            w, l = (r["home"], r["away"]) if home_won else (r["away"], r["home"])
            ws, ls = (r["home_score"], r["away_score"]) if home_won else (r["away_score"], r["home_score"])
            dpo = H[w]["p_playoffs"][i_now] - H[w]["p_playoffs"][i_day]
            sc = (0.35 - p_win) / 0.12 + abs(dpo) / 0.1 - (0.3 if w in recent_teams else 0)
            stories.append(Story(
                id=f"upset-{r['game_id']}", kind="upset", score=sc, teams=[w, l],
                angle=f"{_name(w)} beat {_name(l)} despite being given only a {pct(p_win)} chance.",
                facts={"winner": _name(w), "loser": _name(l), "winner_pregame_chance": pct(p_win),
                       "score": f"{ws}-{ls}", "where": "at home" if (home_won) else "on the road",
                       "winner_playoffs_before": pct(H[w]["p_playoffs"][i_day]),
                       "winner_playoffs_now": pct(H[w]["p_playoffs"][i_now]), "date": _fmt_day(last_day)},
                card={"type": "upset", "winner": w, "loser": l, "score": f"{ws}–{ls}", "p_win": p_win,
                      "po_before": H[w]["p_playoffs"][i_day], "po_now": H[w]["p_playoffs"][i_now], "date": last_day},
                alt=f"{_full(w)} beat the {_full(l)} {ws}-{ls} after a {pct(p_win)} pregame chance.",
            ))

    # ---- 5. The game that matters most today ----------------------------------------
    todays = [u for u in latest["upcoming"] if u["date"] == today.isoformat()]
    if todays:
        u = max(todays, key=lambda x: x["importance"])
        h, a = u["home"], u["away"]
        tip = datetime.fromisoformat(u["start_utc"]).astimezone(ET)
        tip_s = f"{tip:%-I:%M} {'p.m.' if tip.hour >= 12 else 'a.m.'} ET"
        sc = min(2.0, 0.6 + u["importance"] / 0.12)
        if h in recent_teams or a in recent_teams:
            sc *= 0.7
        stories.append(Story(
            id=f"game-{u['game_id']}", kind="game", score=sc, teams=[a, h], timing="pregame",
            angle=f"Tonight's most consequential game for playoff odds: {_name(a)} at {_name(h)}.",
            facts={"away": _name(a), "home": _name(h), "tip": tip_s, "home_win_chance": pct(u["p_home"]),
                   "away_win_chance": pct(1 - u["p_home"]),
                   "home_playoffs_if_win": pct(u["home_po_if_win"]), "home_playoffs_if_loss": pct(u["home_po_if_loss"]),
                   "away_playoffs_if_win": pct(u["away_po_if_win"]), "away_playoffs_if_loss": pct(u["away_po_if_loss"]),
                   **({"note": u["note"]} if u.get("note") else {})},
            card={"type": "game", "away": a, "home": h, "tip": tip_s, "p_home": u["p_home"],
                  "home_if": [u["home_po_if_win"], u["home_po_if_loss"]], "away_if": [u["away_po_if_win"], u["away_po_if_loss"]],
                  "note": u.get("note")},
            alt=f"{_full(a)} at {_full(h)}, {tip_s}. Playoff chances with a win or loss: "
                f"{_name(h)} {pct(u['home_po_if_win'])} / {pct(u['home_po_if_loss'])}, {_name(a)} {pct(u['away_po_if_win'])} / {pct(u['away_po_if_loss'])}.",
        ))

    # ---- 5b. MVP race (from the player forecast's daily replays) ------------------
    ah = WEB_DATA / "awards" / "history.json"
    if ah.exists():
        aw = json.loads(ah.read_text())
        ad = aw["dates"]
        if len(ad) >= 2 and aw.get("awards", {}).get("mvp"):
            j_now, j_day, j_week = len(ad) - 1, max(0, len(ad) - 2), max(0, len(ad) - 8)
            P = aw["awards"].get("mvp", {})
            val = lambda pid, j: P[pid]["values"][j] or 0.0
            ranked = sorted(P, key=lambda pid: -val(pid, j_now))[:5]
            lead_day = max(P, key=lambda pid: val(pid, j_day))
            lead_week = max(P, key=lambda pid: val(pid, j_week))
            top1 = ranked[0]
            sc, ang = 0.3, f"{P[top1]['name']} is the MVP favorite."
            gap = val(top1, j_now) - val(ranked[1], j_now)
            if gap < 0.03:   # within simulation noise: call it even rather than announce a new leader
                sc, ang = 0.75, "The MVP race at the top is nearly even."
            elif lead_day != top1:
                sc, ang = 1.5, f"New MVP favorite: {P[top1]['name']} overtook {P[lead_day]['name']} since yesterday."
            elif lead_week != top1:
                sc, ang = 0.95, f"{P[top1]['name']} took over the MVP lead this week from {P[lead_week]['name']}."
            elif gap < 0.05:
                sc, ang = 0.75, "The MVP race at the top is nearly even."
            f = {"date": _fmt_day(ad[j_now])}
            for k, pid in enumerate(ranked[:3], 1):
                f[f"player{k}"] = P[pid]["name"]
                f[f"player{k}_team"] = _name(P[pid]["team"])
                f[f"player{k}_mvp"] = pct(val(pid, j_now))
                f[f"player{k}_mvp_week_ago"] = pct(val(pid, j_week))
            stories.append(Story(
                id="mvp-race", kind="mvp", score=sc, teams=[P[top1]["team"]], angle=ang, facts=f,
                card={"type": "award", "title": "Chance to win MVP",
                      "rows": [{"name": P[pid]["name"], "abbr": P[pid]["team"], "p": val(pid, j_now), "p_week": val(pid, j_week)} for pid in ranked]},
                alt="MVP chances: " + ", ".join(f"{P[pid]['name']} {pct(val(pid, j_now))}" for pid in ranked) + ".",
            ))

    # ---- 6. Since opening night (slow-news filler; strongest on Mondays) ------------
    for metric, label in (("p_playoffs", "chance to make the playoffs"),):
        best = max(H, key=lambda a: abs(H[a][metric][i_now] - H[a][metric][0]))
        b0, c = H[best][metric][0], H[best][metric][i_now]
        sc = (0.55 if today.weekday() == 0 else 0.3) * (abs(c - b0) / 0.5) - (0.2 if best in recent_teams else 0)
        stories.append(Story(
            id="since-opening", kind="since_opening", score=sc, teams=[best],
            angle=f"No team's outlook has changed more since opening night than the {_poss(_name(best))}.",
            facts={"team": _name(best), "team_full": _full(best), "opening_night": pct(b0), "now": pct(c),
                   "change_pts": pts(c - b0), "direction": "up" if c > b0 else "down",
                   "record": f"{H[best]['w'][i_now]}-{H[best]['l'][i_now]}", "metric": label},
            card={"type": "mover", "abbr": best, "label": label, "before": b0, "now": c, "window": "since opening night",
                  "series": H[best][metric], "dates": dates, "record": f"{H[best]['w'][i_now]}-{H[best]['l'][i_now]}"},
            alt=f"{_full(best)}: playoff chances from {pct(b0)} on opening night to {pct(c)} now.",
        ))

    # Rank, then keep each team in at most one story (the race story is exempt).
    stories.sort(key=lambda s: -s.score)
    used: set[str] = set()
    picked: list[Story] = []
    for s in stories:
        if s.kind != "race" and used & set(s.teams):
            continue
        if any(p.id == s.id for p in picked):
            continue
        picked.append(s)
        if s.kind != "race":
            used |= set(s.teams)
        if len(picked) == 4:
            break
    if not any(s.kind == "race" for s in picked):
        picked[-1] = next(s for s in stories if s.kind == "race")
    meta = {"as_of": dates[i_now], "today": today.isoformat(), "model": model,
            "forecast_ts": latest["run"]["forecast_ts"], "n_sims": latest["run"]["n_sims"]}
    return picked, meta
