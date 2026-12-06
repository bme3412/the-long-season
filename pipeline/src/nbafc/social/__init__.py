"""Social post drafts: deterministic story detection + Claude wording + validation."""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone

from ..paths import WEB_DATA
from .stories import ET, detect
from .write import MODEL, SITE_URL, reply_text, write_posts

OUT = WEB_DATA / "social"


def _recent_teams(today: date, days: int = 2) -> set[str]:
    """Teams featured in the top stories of the last few days, so coverage rotates across fan bases."""
    seen: set[str] = set()
    for k in range(1, days + 1):
        p = OUT / f"{today - timedelta(days=k)}.json"
        if p.exists():
            for s in json.loads(p.read_text())["stories"][:2]:
                if s["kind"] != "race":
                    seen |= set(s["teams"])
    return seen


def run(model: str = "blend", use_ai: bool = True, today: date | None = None) -> dict:
    today = today or datetime.now(ET).date()
    stories, meta = detect(model, today=today, recent_teams=_recent_teams(today))
    posts, log = write_posts(stories, use_ai=use_ai)
    doc = {
        **meta,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "site_url": SITE_URL,
        "writer": {"model": MODEL if log["ai"] else None, "error": log["error"],
                   "rejected": log["rejected"]},
        "teams": {t["abbr"]: {"name": t["name"], "location": t["location"], "color": t["color"], "logo": t["logo"]}
                  for t in json.loads((WEB_DATA / f"latest-{model}.json").read_text())["teams"]},
        "stories": [
            {**asdict(s), "posts": posts[s.id], "reply": reply_text(s)} for s in stories
        ],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc, ensure_ascii=False, indent=1)
    for name in (f"{today}.json", "latest.json"):
        tmp = OUT / (name + ".tmp")
        tmp.write_text(body)
        os.replace(tmp, OUT / name)
    return doc
