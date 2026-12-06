# Implementation plan

Status key: ✅ done in this slice · 🟡 partial · ⬜ next

| Phase | Scope | Status |
|---|---|---|
| 1. Research and sources | Source audit, ESPN ingestion 2014–2027, 538 benchmark recovered, normalization + validation | ✅ |
| 2. Elo, backtest, simulation | Elo fit by grid search on 2016–22 and tested on 2023–26; 538 head-to-head; 50k-sim engine with official tiebreakers, play-in, bracket; season-level calibration of uncertainty | ✅ |
| 3. Live forecast | Both models on real 2026–27 data for all 30 teams; immutable snapshots; daily replay since opening night | ✅ |
| 4. Probability matrix | Editorial matrix: sorting, conference filter, model switch, date selection, deltas, hover detail, click-to-expand, sticky head/column, mobile | ✅ |
| 5. Secondary visualizations | Championship race, seed matrices, win distributions, probability movement (deltas), historical replay (date picker + scrubber), playoff pathways | ✅ |
| 6. Scenarios | Game importance (conditional on simulated outcomes) ✅; **what-if simulator** ⬜ (plan: ship `sims.npz` slices and condition in-browser by filtering sims, which is exact for the chosen outcomes and needs no re-simulation for up to ~3 games; beyond that, a Python endpoint re-runs the engine) | 🟡 |
| 7. Player model and injuries | Injury snapshots ingested and shown; Model C interface specified; needs nba_api access from a whitelisted runner | 🟡 |
| 9. Player predictions | Phase 1 ✅: box score, bio and award-history ingest; player tables with validation; Impact/WAR rating; player sims coupled to team sims; MVP and All-NBA voting models with backtest; awards hub, ~490 player pages, team "top players"; MVP stories in post drafts. Phase 2 ✅: ROY, Sixth Man, DPOY, MIP, All-Defensive, All-Rookie (all beat their simple-rule baselines; Sixth Man and MIP flagged low confidence). Phase 3 ✅: All-Star (point-in-time training at the selection date; 18.4 of 24 per season vs 16.5 for top scorers). Phase 4 ✅: Model C (player-based team strength + injury adjustment) adopted into the default model: test log loss 0.6151 → 0.6029 (0.6121 with strictly pre-game information) | 🟡 |
| 8. Automation and deploy | `nbafc update` with retries/dedup/failure fallback ✅; GitHub Actions workflow ✅ (needs repo + secrets); Vercel deploy ✅ | 🟡 |

## Decisions and tradeoffs

* **ESPN over nba_api:** it's the only feed that worked from here, and it has a full schedule. The cost is no possessions, so ratings are per game.
* **Static JSON over Postgres for v1:** reproducible, zero-infrastructure, fast. The schema is written and ready (ARCHITECTURE.md).
* **Model B as default view:** it's best on held-out games and better calibrated on win totals; Elo stays one click away
  as the transparent baseline.
* **Replays use 10k sims**, which keeps a full-season backfill at about 2 minutes. Live runs use 50k.
* **Hot Elo sims vs. static σ:** chosen by measured interval coverage, not taste.

## Next up, in order

1. What-if simulator (conditional filtering of stored sims).
2. Possession-based ratings and Model C (needs nba_api via a residential or whitelisted runner).
3. Licensed data feed for commercial deployment.
4. Postgres loader + API once multiple writers exist.
