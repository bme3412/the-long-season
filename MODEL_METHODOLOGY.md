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
     Mar 15) and scored final win totals. Each season is simulated in its own playoff format: no play-in before 2020-21, so
     in 2015-16 to 2018-19 seeds 7 and 8 go straight to the playoffs.

   | Configuration | Win MAE | CRPS | 80% interval coverage | Playoff Brier |
   |---|---|---|---|---|
   | Elo, static, σ=1.5 | 3.66 | 2.61 | 73% (too narrow) | 0.098 |
   | **Elo, hot sims, σ=0** | 3.69 | 2.57 | 83% | **0.097** |
   | Model B, σ=0 | 3.56 | 2.61 | 68% (too narrow) | 0.103 |
   | **Model B, σ=2.25** | 3.57 | 2.51 | 78% | 0.099 |
   | Model B, σ=4.5 | 3.59 | 2.53 | 92% (too wide) | 0.100 |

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

* **Injuries need a report to count.** Absences enter the team forecast only when a player is listed Out; rest days and load management announced on game day are missed.
* Ratings are per game, not per possession.
* The Model B logistic used in season backtests was trained on all seasons, so its calibration table above is mildly optimistic.
  The same holds for the player-rating box-score weights (`player_rating.json`), which replays and the season calibration
  reuse rather than refit for each season.
* Replays rebuild the schedule as it stands today, so a replay dated before the NBA Cup knockouts already knows which teams
  reached them (it doesn't know who won).
* The "playoff-eligible" tiebreak criterion is approximated as top 10.
* Unresolved NBA Cup slots use approximate pairings.

## Player ratings and awards

**Impact** (points per 100 possessions vs. an average player) is built in three steps (`models/players.py`):

1. **Box component.** Per-100-possession rates (points, FGA, FTA, 3PA, assists, turnovers, offensive and defensive rebounds,
   steals, blocks, fouls) are weighted by a ridge regression of each player-season's on-court plus-minus per 100 on those rates,
   weighted by possessions (all regular seasons since 2014-15). Possessions = FGA + 0.44·FTA − OREB + TOV, averaged over both teams.
2. **Plus-minus component.** On-court +/- per 100 relative to the team's net rating, shrunk by possessions (`k_pm`), with weight λ.
   λ and `k_pm` are chosen by how well last season's player ratings, weighted by this season's minutes, predict this season's team
   net rating (out of sample by construction).
3. **Team adjustment.** Each team's players are shifted by one constant so their minute-weighted ratings add up to the team's
   actual net rating.

This season's rating starts from a possession-weighted average of the previous three seasons (weights 6/3/1) and gives way to
current results as possessions accrue (prior worth `prior_poss` possessions). **WAR** = (Impact + 2.0) × possessions / 100 /
points per win, with points per win fit from team seasons. All fitted values live in `data/models/player_rating.json`.

**Player simulation** (`simulate/players.py`), 10,000 worlds per run, each tied to a world of the team simulation:
games played = games so far + Binomial(team games left, share), where each world draws the share from what similar
players actually played after the same calendar date in earlier seasons (similar = same band of games played so far
this season and minutes per game). Injuries come in spells, and a per-game coin flip almost never produces one: before
this change the model gave healthy stars ~0% chance of missing the 65-game cut, against 27% historically (22% since
the rule began). Now it simulates 24%. Only this season's availability is used, so a player's injury history from
earlier seasons never counts against him. Players listed Out also miss every game before their return date (a week
when none is given, as in the team model); minutes per game from recent rotation share; rest-of-season Impact =
rating + talent uncertainty + sampling noise. Final team win % comes from the same world of the team forecast, so
award odds move with team records.

Live runs also simulate "everyone stays healthy from here" (rotation players play every remaining game they aren't
already ruled out of) for the awards page's injury toggle. The 65-game rule counts games of 20+ minutes, with up to
two of 15–20 minutes; *Reach 65* is the share of worlds where a player gets there.

**Award voting models** (`models/awards.py`): a conditional logit per award, fit on each season's actual winners from 2015-16 to
2025-26. Features are standardized within the season's candidate pool (players with 1,000+ minutes). Team awards (All-NBA) use the
Plackett–Luce extension, with picks made in order (1st team, then 2nd, then 3rd). In each simulated world the same scores plus Gumbel
noise produce exact draws from the fitted model. Eligibility: 65 games from 2023-24 on, and earlier seasons require ~60% of team games.
A player who cannot reach 65 games gets exactly zero. Results and backtests: `data/models/awards.json` and the methodology page.

**Backtest:** leave-one-season-out at season end, compared with a WAR-only voting model. An award ships only if it beats that baseline.

| 2015-16 → 2025-26 | Features (voters' weights, from the fit) | Log loss | Simple rule | Correct |
|---|---|---|---|---|
| MVP | WAR, team win %, points per game | 1.293 | 1.598 (WAR) | 7 of 11 winners (rule: 5) |
| All-NBA | WAR, points, team win %, Impact, prior All-NBA | 0.062 | 0.104 (WAR) | 11.9 of 15 per season (rule: 10.2) |
| DPOY | steals+blocks/100, def. rebounds/100, team defense, Impact, minutes, prior All-Defensive | 1.268 | 3.954 (stl+blk) | 8 of 11 (rule: 2) |
| All-Defensive | same as DPOY | 0.090 | 0.151 | 6.1 of 10 per season (rule: 2.5) |
| ROY | WAR, points, minutes, share of games played | 1.214 | 1.890 (points) | 6 of 11 (rule: 5) |
| All-Rookie | same as ROY | 0.169 | 0.265 | 8.4 of 10 per season (rule: 7.4) |
| Sixth Man (low confidence) | points, WAR, Impact, minutes; bench role required | 1.747 | 1.757 (points) | 5 of 11 (rule: 4) |
| MIP (low confidence) | change in scoring and Impact, points, WAR; penalizes recent All-NBA | 2.107 | 2.717 (change in scoring) | 5 of 11 (rule: 5) |
| All-Star (24 spots) | points, Impact, games played, minutes, team win %, past All-Star selections | 0.109 | 0.143 (points) | 18.4 of 24 per season (rule: 16.5) |

All-Star is trained and tested on each season's numbers as of the late-January selection date (Feb 20 in the late-starting
2020-21 season), using rates rather than totals so that the season-end simulated stats can stand in for the selection-date ones.
Past selections are the popularity proxy for the fan vote. Rosters come from the All-Star game box scores, so the count per season
(22-28) includes injury replacements. Conferences aren't modeled. Once this season's game is played, the page shows the actual roster.

Eligibility: the 65-game rule (about 60% of team games before 2023-24) for every award except ROY and All-Rookie; rookies = first
season in the data and drafted within four years (or undrafted); Sixth Man = more games off the bench than started; MIP = a prior
season of 500+ minutes. Feature choices made on this backtest: MVP (15 variants), rookie awards (adding share of games played) and MIP
(adding prior All-NBA, which stops it favoring established stars), so those margins are somewhat optimistic.

The MVP feature set and its regularization were picked among 15 variants on this same backtest, so the MVP margin is somewhat
optimistic. The rating's plus-minus weight came out at λ = 0: adding shrunk plus-minus made next-season team predictions worse at
every weight tried, so Impact is the team-adjusted box component. That component predicts next season's team net rating from
returning players with an RMSE of 4.0 points per 100.

**Invariants on every run:** MVP sums to 1, each All-NBA team sums to 5 (15 in all), P(1st team) ≤ P(any team), and ineligible = 0.

**Limitations.** Box scores and plus-minus only, with no lineup data, so defense is measured mainly through steals, blocks,
defensive rebounds and team results. Voting models see only winners, not vote shares. Narrative and voter fatigue aren't modeled.

## Model C: player-based team strength (shipped, part of the default model)

Before every game, each team's strength is rebuilt from its players (`models/player_team.py`):

    C = Σ_i (expected minutes_i / 48) · rating_i + team residual

* **rating_i:** the player's point-in-time Impact (box component from this season's games so far, blended with his prior from the
  previous three seasons).
* **expected minutes:** his average over the team's last 10 games, rescaled so the team plays 240 minutes.
* **team residual:** what the team's net rating says beyond its players' box ratings (defense, system, fit), shrunk toward
  half of last season's residual early on.

It enters the adjusted-strength logistic as two features, refit jointly with Model B's: **player strength** (C home − C away) and an
**injury adjustment** (how much the expected lineup changes each team's C). Live, players listed Out are removed until their return
date (a week when none is given), and their minutes go to the rest of the rotation. Replays of past dates use player strength only,
because there's no archive of past injury reports.

**Walk-forward test, 2022-23 → 2025-26 (5,279 games), box-score weights refit on seasons through 2021-22 only:**

| Model | Log loss | Brier | Accuracy |
|---|---|---|---|
| Model B alone | 0.6151 | 0.2135 | 66.1% |
| B + player strength (strictly pre-game information) | 0.6121 | 0.2122 | 66.2% |
| B + injury adjustment | 0.6055 | 0.2093 | 66.7% |
| **B + both (adopted)** | **0.6029** | **0.2082** | **66.9%** |

The injury adjustment is tested by treating "who actually played" as if it were the injury report, which includes late scratches
nobody knew about before the game. That makes its gain an upper bound. The fair, strictly pre-game gain is the player-strength line;
live accuracy should land between the two. The simulation's team-strength uncertainty (σ = 2.25) was calibrated for Model B and has
not been re-tuned for Model C.
