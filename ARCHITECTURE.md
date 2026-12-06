# Architecture

```
            ┌──────────────┐   raw JSON (verbatim, immutable months)
ESPN API ──▶│ ingest/espn  │──▶ data/raw/espn/...
            └──────┬───────┘
                   ▼
            ┌──────────────┐   validated, typed, deduped
            │ normalize    │──▶ data/normalized/games.parquet, teams.parquet
            └──────┬───────┘
                   ▼
            ┌──────────────┐   rest days, back-to-backs (point-in-time safe)
            │ features     │
            └──────┬───────┘
         ┌─────────┴─────────┐
         ▼                   ▼
  ┌─────────────┐     ┌──────────────┐     fitted params + evaluation
  │ models/elo  │     │ models/      │◀─── backtest.py / calibrate.py ──▶ data/models/*.json
  │ (Model A)   │     │ adjusted (B) │
  └──────┬──────┘     └──────┬───────┘
         └─────────┬─────────┘
                   ▼
            ┌──────────────┐   per-team rating vector + per-game situational adj.
            │ state.build  │   (as_of=None live, or as_of=date replay)
            └──────┬───────┘
                   ▼
            ┌──────────────┐   50k sims · hot Elo / strength draws · Numba tiebreaks
            │ simulate/    │   play-in · bracket · best-of-7
            └──────┬───────┘
                   ▼
            ┌──────────────┐   aggregate + invariants + immutable snapshot
            │ forecast     │──▶ data/forecasts/<model>/<run_id>/{forecast.json,sims.npz}
            └──────┬───────┘     data/forecasts/runs.jsonl
                   ▼
            ┌──────────────┐   static data contract
            │ cli publish  │──▶ web/public/data/{latest,history}-<model>.json,
            └──────┬───────┘     snapshots/<model>/<date>.json, evaluation.json, status.json
                   ▼
            ┌──────────────┐
            │ web/ Next.js │   static export, D3 + SVG, deployed to Vercel
            └──────────────┘
```

## Separation of concerns

| Stage | Module | Testable alone? | Swap path |
|---|---|---|---|
| Source ingestion | `ingest/espn.py` | yes (pure I/O) | add `ingest/<vendor>.py` writing to its own raw folder |
| Normalization | `normalize.py` | yes (`tests/test_normalize.py`) | per-source parser feeding one schema |
| Features | `features.py` | yes | |
| Model training | `backtest.py`, `calibrate.py` | yes | |
| Game prediction | `models/elo.py`, `models/adjusted.py` | yes | any model producing `rating[30]` + `situational[n]` |
| Season simulation | `simulate/engine.py`, `simulate/tiebreak.py` | yes (`tests/test_engine.py`, `tests/test_tiebreak.py`) | |
| Aggregation | `forecast.py` | yes (invariants run on every publish) | |
| Serving | `cli.py publish` → static JSON | yes | Postgres-backed API (schema below) |
| Visualization | `web/` | yes | |

## Storage: why files first, Postgres-ready

v1 stores everything as immutable files: Parquet for analytical tables and JSON for snapshots. That makes the whole
system reproducible from one directory, needs zero infrastructure, and lets Vercel serve forecasts as static assets
(fast, cacheable, and nothing to break at request time). The relational schema below is the target once there are several writers
(scheduled cloud jobs) or ad-hoc querying needs. Each table maps one-to-one onto an existing file, so migration is a loader, not a rewrite.

```sql
create table teams (abbr text primary key, espn_id text unique, name text, location text,
  conference char(1), division text, color text);
create table seasons (season int primary key, label text, games_per_team int, start_date date, end_date date);
create table games (game_id text primary key, season int references seasons, season_type text,
  start_utc timestamptz, game_date date, home text references teams, away text references teams,
  home_score int, away_score int, status text, neutral bool, tbd bool, note text, source text, ingested_at timestamptz);
create table team_game_stats (game_id text references games, team text references teams, fga int, fta int,
  fg3a int, reb int, rest_days int, b2b bool, primary key (game_id, team));
create table player_game_stats (game_id text, player_id text, team text, minutes numeric, pts int, plus_minus int,
  primary key (game_id, player_id));
create table player_availability (snapshot_ts timestamptz, player_id text, team text, status text, detail text,
  primary key (snapshot_ts, player_id));
create table model_versions (model_version text primary key, model text, params jsonb, fitted_at timestamptz,
  train_seasons int[], evaluation jsonb);
create table team_ratings (model_version text references model_versions, as_of date, team text,
  rating numeric, off numeric, def numeric, primary key (model_version, as_of, team));
create table game_predictions (run_id text, game_id text, p_home numeric, exp_margin numeric,
  primary key (run_id, game_id));
create table forecast_runs (run_id text primary key, model_version text references model_versions,
  forecast_ts timestamptz, data_cutoff timestamptz, as_of date, n_sims int, seed bigint, params jsonb,
  data_quality jsonb, duration_s numeric, completed_games int);       -- insert-only
create table team_forecast_snapshots (run_id text references forecast_runs, team text, w int, l int,
  proj_w numeric, win_p10 int, win_p90 int, p_top6 numeric, p_playin numeric, p_playoffs numeric,
  p_r2 numeric, p_cf numeric, p_finals numeric, p_champ numeric, primary key (run_id, team));
create table seed_probability_distributions (run_id text, team text, seed int, p numeric, primary key (run_id, team, seed));
create table win_probability_distributions (run_id text, team text, wins int, p numeric, primary key (run_id, team, wins));
create table playoff_matchup_probabilities (run_id text, team text, opponent text, round int, p numeric,
  primary key (run_id, team, opponent, round));
create table data_ingestion_runs (id bigserial primary key, source text, started_at timestamptz,
  duration_s numeric, status text, detail jsonb);
create table historical_model_evaluations (model_version text, scope text, season int, metric text, value numeric,
  primary key (model_version, scope, season, metric));
-- Immutability: revoke update/delete on forecast_runs and the snapshot tables from the app role.
```

## Where the data lives over a season

| Data | Location | Public? | Growth |
|---|---|---|---|
| Raw ESPN payloads (`data/raw/`) | Local disk + the repo's **private GitHub Actions cache** (restored and re-saved every run) | No: vendor data isn't republished | ~18 MB total; only the current month changes |
| Normalized games (`data/normalized/`) | Git | Yes: scores, dates and venues are facts | <1 MB/season |
| Forecast runs (`data/forecasts/<model>/<run_id>/forecast.json`, `runs.jsonl`) | Git, insert-only | Yes | ~75 KB per run; ≈0.3–0.6 MB/day uncompressed, ~0.1 MB/day packed |
| Per-simulation arrays (`sims.npz`) | Written during the run, **never committed** | No | ~2.5 MB per run (would be >1 GB/season in git) |
| Published site data (`web/public/data/`) | Git → Vercel static files | Yes | ≈40 MB of snapshots by the end of the season |
| Raw box scores (`data/raw/espn/summary/`) | Local disk + private Actions cache | No | ≈90 MB once, then ~15 games/day |
| Player tables (`data/normalized/player_games/<season>.parquet`, `players.parquet`, `awards.parquet`) | Git | Yes (facts) | ~0.6 MB per season; finished seasons never change, only the current season file (~0.2 MB now) is rewritten |
| Player runs (`data/forecasts/players/<run_id>/players.json`) | Git, insert-only | Yes | ~1.5 MB per run, two runs a day plus one replay |
| Player pages (`web/public/data/players/*.json`) | Git → Vercel | Yes | ~3.5 MB rewritten per update, one value per line so git stores only changed lines |
| Injuries | Structured fields only (status, body part, expected return) | Yes | Overwritten each run |

End-of-season projection: the repo stays well under 200 MB, and the Vercel output under 50 MB. If the raw cache is evicted
(after 7 days unused), `nbafc ingest` rebuilds it from ESPN on the next run. At season's end, tag the repo and attach a
tarball of `data/forecasts` to a GitHub Release, then start the next season clean. Move to object storage (R2/S3) plus the
Postgres schema below once several writers or ad-hoc querying make files awkward.

ESPN's written injury notes (`shortComment`/`longComment`) are licensed news text, so they are read but never published.

## Update pipeline

`nbafc update` = ingest → normalize (validates) → forecast (both models, 50k) → backfill (missing replay dates only) →
publish → players_ingest (new box scores, bios, award history → player tables) → players (ratings → player sims coupled to the
team sims → award odds → daily replays → publish). The two player stages are non-fatal: if they fail, the team forecast still
publishes and the last player files stay up. Retries: HTTP gets retry 4× with exponential backoff, and raw writes are atomic (tmp + rename). Dedup: `run_id` hashes
the input data and config, so identical inputs never create a second run. Failure handling: any stage failure stops the run,
leaves the previously published files untouched, and writes `last_error` to `status.json`; the site then shows a stale-data notice
with the last good timestamp. Logs: `data/logs/pipeline.jsonl` and `data/logs/ingestion_runs.jsonl`.

Scheduling: `.github/workflows/update.yml` runs `nbafc update` at 10:00 and 15:00 UTC (after West Coast games go final),
commits `web/public/data` and lets Vercel redeploy.
