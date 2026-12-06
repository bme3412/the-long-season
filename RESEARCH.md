# Research summary

_Audit date: 2026-12-05 (2026–27 season, ~6 weeks in: 327 of 1,230 games final)._

## Repository audit

The repository was empty: no commits, no dependencies, no prior architecture. Toolchain available:
Python 3.13 (uv), Node 22 (npm/pnpm). Every decision below was made from scratch.

## FiveThirtyEight's NBA forecast (2016–2023)

What made it work, and what we keep:

| Element | 538 | This project |
|---|---|---|
| Core table | One row per team: logo, record, rating, projected record, then postseason probabilities as columns of shaded cells | Same skeleton. Probability cells are shaded with a continuous single-hue ramp; ≥99% and <1% get text labels |
| Shading | Sequential tints, darker = more likely; championship column hit hardest | Same idea, but the championship column uses its own warmer ramp so the eye lands there without the column shouting |
| Typography | Condensed grotesque for headers, tabular figures | Condensed sans for column heads, serif for headlines and body, tabular numerals everywhere |
| Ratings | Elo (2015–18), CARM-Elo, then RAPTOR (player-based, 2019–23) | Elo (Model A) plus an adjusted-margin model (Model B). Player model (C) is designed for but not shipped |
| Interactivity | Sort, conference toggle, model toggle, date picker; game-level "importance" | Same, plus deltas vs. a prior date, team drill-down, and a seed matrix |
| Simulation | 50k "hot" sims (ratings update inside each sim) | 50k sims; Elo sims are "hot". Model B uses a per-sim team-strength draw calibrated by backtest |

538's published files are now offline (the `nba_elo.csv` link 404s and the GitHub copy was removed). We recovered
the final 2023 version from the Internet Archive (`data/reference/fivethirtyeight_nba_elo_2023.csv`) and use it only as a
**benchmark**: our pre-game probabilities are scored head-to-head against 538's on the same 10,202 games.

## Data sources: findings

Every source below was tested from this machine on 2026-12-05. Details are in [DATA_SOURCES.md](DATA_SOURCES.md).

| Source | Result | Use |
|---|---|---|
| ESPN site API `scoreboard?dates=YYYYMM` | ✅ 200, full month per call, 2014–2027, includes future schedule, notes (NBA Cup, play-in), neutral flag | **Primary**: games, results, schedule |
| ESPN `injuries` | ✅ 200, all teams | Stored as snapshots; shown in drill-down; **not used by v1 models** |
| ESPN `standings` | ✅ 200 | Cross-check only |
| `stats.nba.com` (nba_api) | ❌ connection timeout (known datacenter/bot blocking) | Not used. Would supply possessions, player minutes |
| `cdn.nba.com` schedule JSON | ❌ 403 | Not used |
| 538 `nba-elo/nbaallelo.csv` (GitHub) | ✅ 1946–2015 | Reference only |
| 538 `nba_elo.csv` (Wayback) | ✅ through 2022–23 | Benchmark |
| 538 RAPTOR CSVs (GitHub) | ✅ through 2022 | Not used (stale for 2026–27) |
| Basketball-Reference | Not scraped: ToS prohibits automated scraping and it rate-limits hard | Manual verification only |

**Key constraint:** the public ESPN scoreboard has team box totals (FGA, FTA, 3PA, rebounds) but **no turnovers or
offensive rebounds**, so possessions (and true per-100 ratings) can't be computed for history without about 15k extra
per-game calls. Model B's offense and defense ratings are therefore opponent-adjusted **points per game**, and are labeled as such.

## Key schedule facts for 2026–27

* **NBA Cup:** group and knockout games count toward the standings; the championship game (ESPN type `CC`) does not. As of
  the audit, two semifinal slots are `TBD` and the quarterfinal losers are still owed an extra game. Teams
  with fewer than 82 known games get "unresolved slots", paired within their conference and simulated as neutral-site games
  (see MODEL_METHODOLOGY.md).
* **Play-in:** 7v8 winner takes the 7 seed, and the 7v8 loser hosts the 9v10 winner for the 8 seed.

## Plan

See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). In short: ship a real-data vertical slice (ingest, two
backtested models, the 50k-sim engine with official tiebreakers, immutable snapshots, and an editorial matrix with drill-downs,
championship race, seed matrix and methodology page) before adding player-level modeling and what-if tooling.
