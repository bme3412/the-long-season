# Data sources

## Primary: ESPN site API (unauthenticated, public)

| Endpoint | Fields used | Latency | Notes |
|---|---|---|---|
| `site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=YYYYMM&limit=500` | event id, UTC start, season year/type, competitors (ESPN team id, home/away, score), status, `neutralSite`, `notes` (NBA Cup round, play-in, reschedules), competition `type` (`CC` = Cup final) | Finals appear within minutes | One call per month; a full month is about 200–240 events (limit 500, and the pipeline errors if hit). `dates=YYYYMMDD-YYYYMMDD` ranges return HTTP 400 |
| `.../injuries` | athlete, status, structured injury details (body part, side, type, expected return), date | Same day | Snapshotted per run (history kept). The written comments are read but never published |
| `.../summary?event=<id>` | Player box scores (MIN, PTS, FG/3P/FT made-attempted, OREB, DREB, AST, TOV, STL, BLK, PF, +/-, starter, DNP reason) | Minutes after the final | One call per final game, stored once (only `boxscore`, `header`, `gameInfo` are kept; about 5.5 KB gzipped). Back to 2014-15. Player points are checked against the final score; a game off by more than 3 is excluded. The feed has empty box scores for about 13% of games in 2014-15 to 2017-18 (685 games in all, plus 15 genuine mismatches); per-100 rates are unaffected, while season totals for those years are correspondingly lower |
| `sports.core.api.espn.com/v2/.../athletes/<id>` | Date of birth, height, weight, draft year and pick, experience, position, jersey | — | Refreshed weekly per player |
| `.../summary?event=<All-Star game id>` | All-Star rosters (every player listed, including injury replacements) | After the game | Game ids are the `ALLSTAR` competitions in the February/March schedule. In 2025 the Rising Stars winner ("Team Candace") played in the mini-tournament and is excluded |
| `sports.core.api.espn.com/v2/.../seasons/<y>/awards` | Award winners and team selections (MVP, DPOY, ROY, 6MOY, MIP, Clutch, All-NBA, All-Defensive, All-Rookie) | After the awards are announced | 2014-15 → 2025-26. Winners only, no vote shares |

**Reliability:** no SLA, undocumented, and it could change without notice. Mitigations: raw payloads are stored verbatim, parsing fails loudly
on unknown statuses or team ids, and the last good forecast stays published if ingestion fails.

**Licensing:** ESPN's API is not licensed for redistribution. We store raw payloads locally and publish only **derived
statistics** (records, model outputs). Team logos are hot-linked from ESPN's CDN for identification. For a commercial
deployment, replace this with a licensed feed (Sportradar, Stats Perform, or the NBA's official partner API) behind the same
`ingest/` interface.

**Cost:** free.

## Benchmark and reference

| File | Source | Use |
|---|---|---|
| `data/reference/fivethirtyeight_nba_elo_2023.csv` | 538 `nba_elo.csv`, Internet Archive capture 2023-04-27 (CC BY 4.0) | Head-to-head benchmark of game probabilities 2015-16 to 2022-23 |

## Evaluated and rejected (for now)

* **stats.nba.com / nba_api**: timed out from this environment (the NBA blocks many non-residential IPs). This is the right
  source for possessions, lineups and player minutes, and is the first thing to add for Model C (run from a residential or
  whitelisted runner).
* **cdn.nba.com static schedule**: HTTP 403.
* **Basketball-Reference**: scraping is prohibited by its terms.
* **Official NBA injury report PDFs**: available, but parsing PDFs is brittle; ESPN's injury feed carries the same statuses.

## Normalization

* **Team ids:** ESPN ids and abbreviations map to NBA codes (`GS→GSW`, `NY→NYK`, `SA→SAS`, `NO→NOP`, `UTAH→UTA`, `WSH→WAS`) in
  `pipeline/src/nbafc/teams.py`. Unknown non-placeholder ids (All-Star, international exhibitions) are dropped; placeholder
  ids (`-1`, `-2` = TBD) are kept as unresolved schedule rows.
* **Dates:** stored as `start_utc` plus `game_date` in America/New_York (the NBA's scheduling day).
* **Season id:** ESPN season year = the year the season ends (2026–27 → `2027`).
* **Season types:** 2 regular, 5 play-in, 3 playoffs. Preseason, All-Star and the NBA Cup final are excluded.
* **Dedup:** month files overlap at UTC boundaries, so rows are deduped on `game_id`. Postponed and canceled rows are dropped; the
  rescheduled game is its own row.

## Storage layout

```
data/raw/espn/scoreboard/YYYYMM.json        verbatim payload + _fetched_at (past months immutable)
data/raw/espn/injuries/<ts>.json            snapshot per run
data/normalized/games.parquet               one row per game (16,779 rows, 2014-15..2026-27)
data/normalized/teams.parquet
data/models/*.json                          fitted parameters + evaluation reports
data/forecasts/<model>/<run_id>/            immutable forecast snapshots (+ sims.npz)
data/forecasts/runs.jsonl                   append-only run registry
data/logs/*.jsonl                           ingestion and pipeline run logs
```

## Coverage check (2026-12-05)

| Season | Teams | Games/team (final) | Notes |
|---|---|---|---|
| 2015–2019, 2022–2026 | 30 | 82 | Complete |
| 2020 | 30 | 64–75 | COVID stoppage and bubble; excluded from season backtests |
| 2021 | 30 | 72 | Shortened season |
| 2027 | 30 | 327 final, 899 scheduled, 2 TBD | Live |

## Available but not yet used

Player box scores (ESPN `summary?event=` per game), possessions (needs nba_api), betting markets (licensing), and travel distance.
