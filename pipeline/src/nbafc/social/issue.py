"""Markdown body for the daily 'Post drafts' GitHub issue (GitHub emails the repo owner)."""
from __future__ import annotations

import json
from urllib.parse import quote

from . import OUT

KIND = {"race": "Title race", "mover": "Biggest mover", "threshold": "Crossed 50%", "upset": "Upset",
        "game": "Game that matters tonight", "since_opening": "Since opening night", "mvp": "MVP race"}


def render() -> tuple[str, str]:
    doc = json.loads((OUT / "latest.json").read_text())
    title = f"Post drafts · {doc['today']}"
    w = doc["writer"]
    lines = [f"Drafts from the forecast as of **{doc['as_of']}**. Cards, all wordings and copy buttons: "
             f"{doc['site_url']}/drafts/", ""]
    lines.append(f"_Wording: {'Claude (' + w['model'] + '), fact-checked against the data' if w['model'] else 'templates'}"
                 + (f" · AI unavailable: {w['error'][:140]}" if w["error"] else "") + "_")
    for i, s in enumerate(doc["stories"], 1):
        best = next((p for p in s["posts"] if p["style"] == "hook"), s["posts"][0])
        when = "before tip-off" if s["timing"] == "pregame" else "morning"
        lines += ["", f"### {i}. {KIND.get(s['kind'], s['kind'])} · post {when}", "", f"> {best['text']}", "",
                  f"[Open in X](https://x.com/intent/post?text={quote(best['text'])}) · "
                  f"[card and other wordings]({doc['site_url']}/drafts/#{s['id']}) · reply with: `{s['reply']}`"]
    return title, "\n".join(lines) + "\n"
