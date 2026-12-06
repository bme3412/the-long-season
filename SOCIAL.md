# Social posts

The pipeline drafts posts for X from the latest forecast. Drafts are **private**: they're generated on your machine,
never committed and never deployed. You review and post them yourself. The forecast never depends on any of this, and Claude never sees anything but pre-formatted facts.

```
forecast data ──▶ stories.py ──▶ write.py (Claude) ──▶ validator ──▶ local /drafts page
                 (rules pick    (rewords facts      (rejects any     (16:9 cards, copy buttons,
                  what's news)   for reach)          unbacked claim)   "Open in X")
```

## What makes a story

`pipeline/src/nbafc/social/stories.py` scores candidates with fixed rules, so a quiet day produces fewer,
weaker stories instead of invented drama:

| Story | Trigger | Why it travels |
|---|---|---|
| Title race | Always available; boosted when the favorite changes or the top two are within 2 points | The question every fan argues about |
| Biggest mover | Largest change in playoff or title odds since yesterday or over 7 days | A before → after number is instantly readable |
| Crossed 50% | A team moves from likely out to likely in, or back | Clear narrative turn for one fan base |
| Upset | Last night's winner had under a 35% pregame chance | Ties the model to something fans just watched |
| Game that matters tonight | Today's game with the largest effect on league-wide playoff odds | Gives people a reason to watch, and to post before tip-off |
| Since opening night | Biggest change in playoff odds since day one (strongest on Mondays) | A slow-news-day filler with a big number |

At most four stories a day. No team appears in two of them, and teams featured in the last two days are
down-weighted so coverage rotates across fan bases.

## How the wording is tuned for visibility

The rules live in `STYLE_GUIDE` in `pipeline/src/nbafc/social/write.py`:

* **The first line is the post.** Most people read only that in the feed, so it opens with the team and the
  number. No "According to our model…".
* **Numbers, not adjectives.** "18% → 7%" beats "plummeted".
* **Fans engage with their own team.** Use fan names (Knicks, Spurs), and rotate teams day to day.
* **Short.** Aim for 90–200 characters, with one idea per post.
* **Replies are the strongest reach signal.** Every story gets a *question* variant ending in a pointed,
  answerable question, never "Thoughts?".
* **Links reduce reach.** No link in the post. The link goes in a self-reply, and the drafts page gives you that text.
* **No hashtags, @mentions or emojis.** The voice is a dry, confident stats desk, which also reads as more
  credible than hype.
* **One readable card per post.** The full 30-team table is unreadable in the feed on a phone. Each story gets
  a 1200×675 card (X's in-feed ratio) with one big number, plus alt text.
* **Timing.** Morning stories (recaps, movers) suit the 10am ET run. The game card says "post before tip-off".

Each story gets three variants: **straight**, **hook** (the most surprising framing of the same facts) and **question**.

## Why it can't overstate

Every draft goes through `validate()`. It is rejected if it:

* uses a number that isn't in that story's facts
* names a team that isn't in that story's facts
* contains a link, hashtag or @mention
* uses certainty language ("will win", "lock", "clinched", "eliminated")
* exceeds 270 characters

If every variant of a story fails, Claude gets one repair round with the exact errors. If that fails too, or the
API is unavailable, a deterministic template is used. Rejected drafts are logged in the JSON and counted on the
drafts page. Tests: `pipeline/tests/test_social.py`.

## Running it

```bash
cd pipeline && git pull && uv run nbafc social    # writes web/public/data/social/latest.json (gitignored)
cd ../web && npm run dev                          # then open http://localhost:3000/drafts/
```

* `uv run nbafc social --no-ai` uses templates only.
* **The drafts page only exists under `npm run dev`.** It's `app/drafts/page.dev.tsx`, and `next.config.mjs` only treats
  `.dev.tsx` files as pages in development, so production builds and the Vercel deployment never include it. The drafts
  data folder is gitignored, so it never reaches the deployed site either.
* **Claude API key:** export `ANTHROPIC_API_KEY` in your shell (or sign in with `ant auth login`). Without it, drafts use templates.
* **Model:** `claude-opus-5-5` at high effort, with server-side fallback if a request is refused. That's one call per
  run, roughly 10 cents.

## Later

* Private delivery from the daily job (for example email, or a private repo), so drafts arrive without running anything locally.
* Auto-post through the X API once the drafts are consistently good (needs X API access and keys as secrets).
* Weekly thread: a Monday roundup of the week's movers.
