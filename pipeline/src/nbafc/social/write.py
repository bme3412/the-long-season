"""Wording for social posts.

Claude rewrites each story's facts into post variants tuned for reach on X. It never sees
raw data, only the pre-formatted facts, and every draft is validated: any number, team, link
or certainty claim that isn't backed by the facts gets the draft rejected. If the API is
unavailable or every variant fails validation, deterministic templates are used instead.
"""
from __future__ import annotations

import json
import os
import re

from ..teams import TEAMS
from .stories import Story

SITE_URL = os.environ.get("SITE_URL", "https://the-long-season.vercel.app")
MODEL = "claude-opus-5-5"
MAX_CHARS = 270           # X allows 280; leave headroom
STYLES = ("news", "hook", "question")

STYLE_GUIDE = """You write posts on X for The Long Season, an independent statistical NBA forecast. You turn
forecast facts into posts that NBA fans stop scrolling for, share, and reply to, without ever overstating
what the model says.

How posts get seen on X, and what follows from it:
- The first line is all most people read in the feed. Open with the team and the striking number, never with
  throat-clearing ("According to our model...", "Interesting stat:", "Big news!").
- Specific numbers beat adjectives. "18% → 7%" outperforms "plummeted". Use the arrow form for before/after.
- Fans engage with their own team. Name teams the way fans say them (Knicks, Spurs), not the full city name,
  unless the city is needed for clarity.
- One idea per post. Short wins: aim for 90-200 characters; never exceed 270.
- Replies are the strongest reach signal. The "question" style should end with a pointed, answerable question
  that invites a take ("Is this the Grizzlies' real level?"), never generic bait ("Thoughts?", "Agree?").
- Links reduce reach on X, so never include a link; the system posts the link as a self-reply.
- No hashtags, no @mentions, no emojis. The brand voice is a sharp, dry, confident stats desk: think a good
  newspaper sports page, not a hype account.

Accuracy rules (a post that breaks any of these is discarded automatically):
- Use only the numbers given in the facts, written exactly as given (you may write 67% as "67 percent" but
  never round, recompute, or add numbers). Records like 12-10 must be copied exactly.
- Only mention teams and players that appear in the facts. Do not mention injuries, coaches, trades, streaks, or
  any other context not in the facts. You do not know why a team moved; never speculate about causes.
- These are probabilities from simulations, not predictions of what will happen. Say "chance", "projected",
  "the model gives". Never say a team will win, is a lock, is done, has clinched, or is eliminated.
- "Points" in a change means percentage points ("down 11 points"); do not write "11%" for a change.

For each story, write exactly three variants:
- news: the straight version a wire service would post.
- hook: leads with the most surprising framing of the same facts (contrast, reversal, or a comparison
  between two facts given).
- question: the news, then a pointed question that invites fans of the team(s) to reply."""


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


TEAM_WORDS = {t.name.lower() for t in TEAMS} | {t.location.lower() for t in TEAMS if t.location.lower() not in ("los angeles", "new york")}
BANNED = re.compile(r"\b(will win|lock|locks|guarantee\w*|clinch\w*|eliminat\w*|done|certain(ly)?|definitely|for sure)\b", re.I)


def validate(text: str, story: Story) -> str | None:
    """Return an error string, or None if the draft is acceptable."""
    t = text.strip()
    if not t:
        return "empty"
    if len(t) > MAX_CHARS:
        return f"too long ({len(t)})"
    if re.search(r"https?://|www\.|\.com\b|\.app\b", t, re.I):
        return "contains a link"
    if "#" in t or re.search(r"(^|\s)@\w", t):
        return "hashtag or mention"
    if BANNED.search(t):
        return f"certainty language: {BANNED.search(t).group(0)!r}"
    allowed = set()
    for v in story.facts.values():
        allowed |= _numbers(v)
    allowed |= {"2026", "27", "76"}  # season label, 76ers
    bad = [n for n in _numbers(t) if n not in allowed]
    if bad:
        return f"numbers not in facts: {bad}"
    fact_text = " ".join(story.facts.values()).lower()
    low = t.lower()
    for w in TEAM_WORDS:
        if re.search(rf"\b{re.escape(w)}\b", low) and w not in fact_text:
            return f"team not in facts: {w}"
    return None


def template(story: Story) -> list[dict]:
    f = story.facts
    k = story.kind
    if k == "race":
        txt = (f"The {f['team1']} are the title favorite at {f['team1_title']}, ahead of the {f['team2']} "
               f"({f['team2_title']}) and {f['team3']} ({f['team3_title']}).")
    elif k in ("mover", "since_opening"):
        verb = "up" if f["direction"] == "up" else "down"
        before = f.get("before") or f.get("opening_night")
        window = f.get("window", "since opening night")
        metric = "title odds" if "title" in f["metric"] else "playoff odds"
        txt = f"{f['team']} {metric}: {before} → {f['now']} {window} ({verb} {f['change_pts']} points)."
    elif k == "threshold":
        txt = f"The {f['team']} are now {f['status_now']}: {f['before']} → {f['now']}."
    elif k == "upset":
        txt = (f"The {f['winner']} had a {f['winner_pregame_chance']} chance and beat the {f['loser']} {f['score']}. "
               f"Playoff odds: {f['winner_playoffs_before']} → {f['winner_playoffs_now']}.")
    elif k == "mvp":
        txt = (f"MVP chances: {f['player1']} {f['player1_mvp']}, {f['player2']} {f['player2_mvp']}, "
               f"{f['player3']} {f['player3_mvp']}.")
    elif k == "game":
        txt = (f"Tonight's biggest game for the playoff race: {f['away']} at {f['home']}, {f['tip']}. "
               f"{f['home']} playoff odds: {f['home_playoffs_if_win']} with a win, {f['home_playoffs_if_loss']} with a loss.")
    else:
        txt = story.angle
    return [{"style": "news", "text": txt, "source": "template"}]


SCHEMA = {
    "type": "object",
    "properties": {
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "story_id": {"type": "string"},
                    "variants": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"style": {"type": "string", "enum": list(STYLES)}, "text": {"type": "string"}},
                            "required": ["style", "text"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["story_id", "variants"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["posts"],
    "additionalProperties": False,
}


def _ask_claude(stories: list[Story], feedback: dict[str, list[str]] | None = None) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    payload = [{"story_id": s.id, "kind": s.kind, "angle": s.angle, "facts": s.facts} for s in stories]
    user = ("Write the posts for today's stories. Facts are the only source of truth.\n\n"
            + json.dumps(payload, indent=1, ensure_ascii=False))
    if feedback:
        user += ("\n\nYour previous drafts for these stories were rejected by the validator. Fix exactly these "
                 "problems:\n" + json.dumps(feedback, indent=1, ensure_ascii=False))
    kwargs = dict(
        model=MODEL, max_tokens=16000, system=STYLE_GUIDE,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    try:
        # Server-side fallback re-runs a refused request on another model instead of failing.
        resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except anthropic.BadRequestError:
        resp = client.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        raise RuntimeError("model declined")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("output truncated")
    text = next(b.text for b in resp.content if b.type == "text")
    return {p["story_id"]: p["variants"] for p in json.loads(text)["posts"]}


def write_posts(stories: list[Story], use_ai: bool = True) -> tuple[dict[str, list[dict]], dict]:
    """Return {story_id: [variant,...]} with validated text, plus a log of what happened."""
    log: dict = {"ai": False, "rejected": {}, "error": None}
    out: dict[str, list[dict]] = {}
    drafts: dict[str, list[dict]] = {}
    if use_ai and (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        try:
            drafts = _ask_claude(stories)
            log["ai"] = True
            # One repair round for stories whose variants all failed validation.
            feedback = {}
            for s in stories:
                errs = [f"{v['style']}: {validate(v['text'], s)}" for v in drafts.get(s.id, []) if validate(v["text"], s)]
                if drafts.get(s.id) and len(errs) == len(drafts[s.id]):
                    feedback[s.id] = errs
            if feedback:
                fixed = _ask_claude([s for s in stories if s.id in feedback], feedback)
                drafts.update({k: v for k, v in fixed.items() if k in feedback})
        except Exception as e:  # network, auth, refusal, schema: fall back to templates
            log["error"] = f"{type(e).__name__}: {e}"[:300]
    for s in stories:
        good = []
        for v in drafts.get(s.id, []):
            text = re.sub(r"\s+", " ", v["text"]).strip().strip('"')
            err = validate(text, s)
            if err:
                log["rejected"].setdefault(s.id, []).append({"style": v["style"], "text": text, "why": err})
            else:
                good.append({"style": v["style"], "text": text, "source": "claude"})
        out[s.id] = good or template(s)
    return out, log


def reply_text(story: Story) -> str:
    return f"Every team's odds, updated twice a day: {SITE_URL}"
