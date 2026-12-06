# Model methodology

No LLM is involved anywhere in the statistical process. All numbers below come from `data/models/*.json`, produced by
`nbafc fit`.

## Model A: Elo

Classic Elo, processed chronologically over every final game (regular season, play-in and playoffs) since 2014-15:

```
diff     = elo_home − elo_away + HCA·(not neutral) − B2B·home_b2b + B2B·away_b2b
P(home)  = 1 / (1 + 10^(−diff/400))
shift    = K · (|margin|+3)^0.8 / (7.5 + 0.006·winner_diff) · (result − P(home))
between seasons: elo ← 1500 + (1 − R)·(elo − 1500)
```

The margin-of-victory multiplier and autocorrelation correction follow 538's published formula. **Parameters were fit by grid
search (300 combinations), minimizing log loss on 2015-16 to 2021-22, and are reported on held-out 2022-23 to 2025-26:**

| K | HCA | Season regression | Back-to-back penalty |
|---|---|---|---|
| 17 | 55 Elo (≈2.3 pts) | 33% | 40 Elo (≈1.6 pts) |

Elo maps to points through a regression fit on the training seasons: 24.3 Elo per point. Game margin residual SD is 13.2 points.

Recency weighting comes from K (each game moves the rating) plus between-season regression. Ratings start at 1500 in
2014-15, so that season is burn-in and is never evaluated.

## Model B: adjusted team strength

1. **Opponent-adjusted offense and defense.** Before every game date we refit, using only earlier games from the same season:
   `points(team vs opp) = μ + off[team] − def[opp] + hca·home`, by weighted ridge regression. Observations decay with a
   **90-day half-life**, and every team is shrunk toward a preseason prior (its regressed Elo, converted to points) worth **12
   games**. Both were chosen by grid search on training seasons. The units are points per game (see DATA_SOURCES.md for why not per 100).
2. **Logistic blend.** P(home win) = logistic(adjusted margin, Elo difference, home flag, back-to-back flags, rest difference).
   Logistic regression was compared with gradient boosting (sklearn `HistGradientBoostingClassifier`). Boosting was worse every
   season, so it was dropped.
3. For simulation, the logistic's linear predictor converts to points (probit approximation, ×σ/1.702). Each team gets
   an additive rating, which is the "Net pts" column.

## Game-level evaluation (walk-forward)

The season-by-season walk-forward test fits the logistic on seasons < s and predicts season s. The Elo parameters were fit on
2016–22, so the 2023–26 numbers are fully out of sample.

| 2022-23 to 2025-26 (5,279 games) | Log loss | Brier | Accuracy |
|---|---|---|---|
| Model A, Elo | 0.6165 | 0.2141 | 66.1% |
| **Model B, logistic** | **0.6151** | **0.2135** | 66.1% |
| Gradient boosting | 0.6192 | 0.2151 | 65.9% |

**Against FiveThirtyEight, on the same 10,202 games (2015-16 to 2022-23):** our Elo has log loss 0.622 vs 538 Elo's 0.631.
538's player-based RAPTOR (0.629 vs our 0.633 on its 6,265-game subset) and CARM-Elo (0.611 on 5,249 games) are
better, which is the case for Model C. _Caveat: 2016–22 overlaps our training window, so the margin over 538 Elo is
partly in-sample._

## Monte Carlo season simulation

Run per forecast: **50,000 simulations** for live runs, 10,000 for historical replays, with a fixed seed (`20262027`).

1. Completed games are fixed inputs.
2. Each remaining game: `margin ~ Normal(r_home − r_away + situational, 13.19)`; the sign decides the winner, and the margin feeds the
   point-differential tiebreaker.
3. **Uncertainty in team strength (not just game noise):**
   * Elo: ratings update inside each simulation after every simulated game ("hot" sims), so a team that starts
     hot in a sim stays hot and uncertainty compounds over a long schedule.
   * Model B: one N(0, σ_team) shock per team per sim, held all season.
   * Both σ choices were **calibrated by season-level backtest**. We replayed 9 seasons from 5 checkpoints each (Nov 15 to
     Mar 15) and scored final win totals:

   | Configuration | Win MAE | CRPS | 80% interval coverage | Playoff Brier |
   |---|---|---|---|---|
   | Elo, static, σ=1.5 | 3.66 | 2.61 | 73% (too narrow) | 0.098 |
   | **Elo, hot sims, σ=0** | 3.69 | 2.57 | 83% | **0.098** |
   | Model B, σ=0 | 3.58 | 2.62 | 69% (too narrow) | 0.102 |
   | **Model B, σ=2.25** | 3.59 | 2.53 | 78% | 0.099 |
   | Model B, σ=4.5 | 3.62 | 2.55 | 92% (too wide) | 0.101 |

   Without a strength-uncertainty term, both models' intervals are too narrow, which shows exactly the overconfidence the brief warns
   about.
4. **Official NBA tiebreakers**, applied per simulation (Numba). Two-team: head-to-head, division leader, division record (same
   division), conference record, record vs. playoff-eligible teams in own conference, then in the other conference, point
   differential, random draw. Multi-team ties put division leader first, and partially broken ties restart the procedure.
   _Approximation:_ "playoff-eligible" means the top 10 in the conference by record.
5. **Play-in:** 7v8 (winner is the 7 seed), 9v10, then the 7v8 loser hosts the 9v10 winner for the 8 seed. All are single games.
6. **Playoffs:** 1–8, 4–5, 3–6, 2–7 bracket; best-of-seven with the higher seed hosting games 1, 2, 5, 7. The Finals' home court
   goes to the better record. Playoff home court is 2.3 points (Elo) or ≈2.1 points (Model B).
7. **Unresolved schedule slots:** when a team has fewer than 82 known games (NBA Cup knockout games still TBD), the shortfall is
   paired within the conference and simulated as neutral-site games. This is listed in every snapshot's `unresolved_slots`.

**Monte Carlo precision vs. forecast certainty.** With 50,000 sims the sampling standard error of any probability is at
most 0.22 points. That is precision of the simulation, **not** confidence in the forecast. The real uncertainty is in
the model, and the season backtest is what measures it. Reliability of playoff probabilities, pooled over 1,350 team-checkpoints:

| Predicted (Model B) | 0.8% | 12% | 30% | 50% | 70% | 88% | 99% |
|---|---|---|---|---|---|---|---|
| Observed | 1.0% | 8% | 31% | 59% | 69% | 86% | 98% |

## Validation invariants (enforced on every published run)

Exactly one champion and one finalist per conference in every simulation, 16 playoff teams and 4 play-in teams per conference,
championship probabilities summing to 1, seed probabilities summing to 1 per team, round probabilities monotone, win ranges within
what's still mathematically possible. Completed results are never re-simulated, and the same seed reproduces identical output.
See `pipeline/tests/`.

## Limitations

* **No player information.** Injuries, trades and load management reach the ratings only after they show up in results.
* Ratings are per game, not per possession.
* The Model B logistic used in season backtests was trained on all seasons, so its calibration table above is mildly optimistic.
* The "playoff-eligible" tiebreak criterion is approximated as top 10.
* Unresolved NBA Cup slots use approximate pairings.

## Model C: player-adjusted (designed, not shipped)

Interface: `rating_t = team_rating_t + Σ_players (impact_p × (expected_minutes_p − baseline_minutes_p)) / 48`, where impact
comes from a ridge-regularized plus-minus prior, minutes come from recent rotation share, and availability comes from injury
snapshots (`out` = 0 minutes, `doubtful` = 25%, `questionable` = 60%). The engine already accepts any per-team rating vector, so Model C
only has to produce that vector. Blockers: possession and lineup data (nba_api access) and a historical injury archive to backtest
against.
