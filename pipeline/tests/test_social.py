from datetime import date

import pytest

from nbafc.social import write
from nbafc.social.stories import Story, detect
from nbafc.social.write import template, validate, write_posts


def mover_story():
    return Story(
        id="m", kind="mover", score=1.0, teams=["NYK"], angle="Knicks fell 11 points.",
        facts={"team": "Knicks", "team_full": "New York Knicks", "before": "18%", "now": "7%", "change_pts": "11",
               "direction": "down", "window": "in the past week", "record": "12-10", "record_in_window": "0-3",
               "metric": "chance to win the title"},
        card={}, alt="",
    )


@pytest.mark.parametrize("text", [
    "Knicks title odds: 18% → 7% in the past week.",
    "A week ago the Knicks had an 18% chance at the title. Now: 7%. They went 0-3.",
    "Knicks fans: 18 percent to 7 percent in seven days. Is 12-10 their real level?",
])
def test_valid_drafts_pass(text):
    assert validate(text, mover_story()) is None


@pytest.mark.parametrize("text,why", [
    ("Knicks title odds fell to 6%.", "numbers"),                       # number not in facts
    ("Knicks title odds: 18% → 7%. Celtics gain.", "team"),            # team not in facts
    ("The Knicks are eliminated from title contention.", "certainty"),
    ("Knicks odds 18% → 7% the-long-season.vercel.app", "link"),
    ("Knicks odds 18% → 7% #NBA", "hashtag"),
    ("x" * 300, "too long"),
])
def test_bad_drafts_rejected(text, why):
    err = validate(text, mover_story())
    assert err is not None and why.split()[0] in err


def test_templates_always_validate():
    stories, _ = detect(today=date(2026, 12, 6))
    for s in stories:
        for p in template(s):
            assert validate(p["text"], s) is None, (s.kind, p["text"])


def test_detect_ranked_and_deduped():
    stories, meta = detect(today=date(2026, 12, 6))
    assert 1 <= len(stories) <= 4
    assert any(s.kind == "race" for s in stories)
    scores = [s.score for s in stories if s.kind != "race"]
    assert scores == sorted(scores, reverse=True)
    featured = [a for s in stories if s.kind != "race" for a in s.teams]
    assert len(featured) == len(set(featured))  # no team in two stories


def test_ai_drafts_validated_and_repaired(monkeypatch):
    s = mover_story()
    calls = []

    def fake(stories, feedback=None):
        calls.append(feedback)
        if feedback is None:  # first round: every variant breaks a rule
            return {"m": [{"style": "news", "text": "Knicks drop to 5%."},
                          {"style": "hook", "text": "The Knicks are done."}]}
        return {"m": [{"style": "news", "text": "Knicks title odds: 18% → 7% in a week."},
                      {"style": "question", "text": "Knicks: 18% → 7% in a week, 0-3. Overreaction?"}]}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(write, "_ask_claude", fake)
    posts, log = write_posts([s])
    assert len(calls) == 2 and calls[1] and "m" in calls[1]   # one repair round with the errors
    assert [p["source"] for p in posts["m"]] == ["claude", "claude"]
    assert log["ai"] and log["error"] is None


def test_api_failure_falls_back_to_template(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no credit")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(write, "_ask_claude", boom)
    posts, log = write_posts([mover_story()])
    assert posts["m"][0]["source"] == "template" and "no credit" in log["error"]
