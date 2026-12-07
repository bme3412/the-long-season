"use client";
import * as d3 from "d3";
import { useJSON } from "@/lib/data";

type Metrics = { games: number; log_loss: number; brier: number; accuracy: number };
type Cal = { bin_lo: number; bin_hi: number; n: number; predicted: number; observed: number };
type Eval = {
  elo_params: { params: Record<string, number>; margin_model: { elo_per_point: number; sigma: number }; train: Metrics; test: Metrics; grid_size: number };
  model_b: { adj_params: { halflife_days: number; prior_games: number }; test_2023_2026: Record<string, Metrics>;
    by_season: { season: number; elo: number; logistic: number; gbm: number }[]; calibration_test: { elo: Cal[]; logistic: Cal[] } };
  season_calibration: { summary: { model: string; sigma_team: number; dyn: boolean; win_mae: number; win_crps: number; cover80: number; po_brier: number; champ_brier: number }[];
    playoff_reliability: Record<string, { lo: number; hi: number; n: number; predicted: number; observed: number }[]> };
  model_c?: { test_2023_2026: Record<string, Metrics>; adopted: boolean };
  player_rating?: { lam: number; k_pm: number; prior_poss: number; pts_per_win: number; beta: Record<string, number>;
    fit_report: { player_seasons: number; r2_on_court_pm: number; chosen: { lam: number; k_pm: number; rmse_next_season_net: number } } };
  awards?: Record<string, { label?: string; kind?: "single" | "teams"; confidence?: string; baseline?: string; features: string[]; theta: number[]; seasons: number[];
    backtest: null | { mean: { log_loss: number; baseline_log_loss: number; hits: number; baseline_hits: number }; beats_baseline: boolean;
      by_season: { season: number; favorite: string; favorite_p: number; hits: number }[] } }>;
};

function Reliability({ series, title }: { series: { name: string; color: string; pts: { predicted: number; observed: number; n: number }[] }[]; title: string }) {
  const W = 340, H = 300, m = { l: 40, r: 12, t: 12, b: 36 };
  const x = d3.scaleLinear().domain([0, 1]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  return (
    <figure style={{ margin: 0 }}>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={title}>
        <g className="grid">{[0, .25, .5, .75, 1].map((v) => <line key={v} x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} />)}</g>
        {[0, .5, 1].map((v) => <text key={v} x={m.l - 6} y={y(v) + 4} textAnchor="end">{v * 100}%</text>)}
        {[0, .5, 1].map((v) => <text key={v} x={x(v)} y={H - m.b + 16} textAnchor="middle">{v * 100}%</text>)}
        <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle">Forecast probability</text>
        <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="#8C887F" strokeDasharray="3 3" />
        {series.map((s) => (
          <g key={s.name}>
            <path d={d3.line<{ predicted: number; observed: number }>().x((p) => x(p.predicted)).y((p) => y(p.observed))(s.pts) ?? ""} fill="none" stroke={s.color} strokeWidth={1.5} />
            {s.pts.map((p, i) => <circle key={i} cx={x(p.predicted)} cy={y(p.observed)} r={Math.max(2.5, Math.sqrt(p.n) / 6)} fill={s.color} fillOpacity={0.75} />)}
          </g>
        ))}
        {series.map((s, i) => <text key={s.name} x={m.l + 8} y={m.t + 14 + i * 15} style={{ fill: s.color, fontWeight: 600 }}>{s.name}</text>)}
      </svg>
      <figcaption className="note">{title}. Points on the dashed line mean events happened as often as forecast. Dot size reflects sample size.</figcaption>
    </figure>
  );
}

export default function Methodology() {
  const { data: ev, error } = useJSON<Eval>("evaluation.json");
  if (error) return <p className="stale">Evaluation data unavailable: {error}</p>;
  if (!ev) return <p className="meta">Loading evaluation…</p>;
  const ep = ev.elo_params, mb = ev.model_b, sc = ev.season_calibration;
  const f3 = (v: number) => v.toFixed(3), f4 = (v: number) => v.toFixed(4);
  const rel = (k: string) => sc.playoff_reliability[k] ?? [];
  return (
    <article className="prose" style={{ maxWidth: 820 }}>
      <h1 className="hed">How our NBA forecast works</h1>
      <p className="dek">Two transparent team-rating models, a season simulator that applies the NBA&rsquo;s actual rules, and eleven seasons of out-of-sample testing to check that a 30 percent forecast means 30 percent.</p>

      <h2>The ratings</h2>
      <h3>Elo</h3>
      <p>
        Every team carries a rating that rises when it wins and falls when it loses, by more when the result is a surprise and when the margin is
        large. Home court is worth <b>{ep.params.hca} Elo points</b> (about {(ep.params.hca / ep.margin_model.elo_per_point).toFixed(1)} points on the
        scoreboard), the second night of a back-to-back costs <b>{ep.params.b2b}</b>, and between seasons each rating is pulled <b>{Math.round(ep.params.regress * 100)}%</b> of
        the way back to average. None of these numbers were picked by hand: we tried {ep.grid_size} combinations on the 2015-16 through 2021-22
        seasons and kept the one with the best log loss. We then tested it on four seasons it had never seen.
      </p>
      <h3>Adjusted strength</h3>
      <p>
        The second model rates each team&rsquo;s offense and defense, adjusting for the quality of the opponents it has played. Recent games count
        more (a {mb.adj_params.halflife_days}-day half-life). Early in the season each team is anchored to a preseason prior worth {mb.adj_params.prior_games} games. Those
        ratings, the Elo gap and rest are combined by a logistic regression that is retrained each season on prior seasons only. Gradient boosting was tested
        and lost in every season, so we don&rsquo;t use it.
      </p>
      <p className="note">Ratings are points per game, not per 100 possessions: our public data feed lacks turnovers and offensive rebounds, so possessions can&rsquo;t be estimated.</p>

      <h2>Do the probabilities hold up?</h2>
      <p>Single-game forecasts on the held-out 2022-23 to 2025-26 seasons ({mb.test_2023_2026.elo.games.toLocaleString()} games). Lower log loss and Brier scores are better.</p>
      <table className="data">
        <thead><tr><th>Model</th><th>Log loss</th><th>Brier</th><th>Picked winner</th></tr></thead>
        <tbody>
          {([["Adjusted strength (logistic)", "logistic"], ["Elo", "elo"], ["Gradient boosting (rejected)", "gbm"]] as const).map(([n, k], i) => (
            <tr key={k} className={i === 0 ? "best" : ""}><td>{n}</td><td>{f4(mb.test_2023_2026[k].log_loss)}</td><td>{f4(mb.test_2023_2026[k].brier)}</td><td>{(mb.test_2023_2026[k].accuracy * 100).toFixed(1)}%</td></tr>
          ))}
        </tbody>
      </table>
      <div className="two-col" style={{ gap: 28 }}>
        <Reliability title="Single games, 2022-23 to 2025-26" series={[
          { name: "Adjusted", color: "#3F7397", pts: mb.calibration_test.logistic },
          { name: "Elo", color: "#C35A2C", pts: mb.calibration_test.elo },
        ]} />
        <Reliability title="Making the playoffs, forecast mid-season (9 seasons × 5 dates)" series={[
          { name: "Adjusted", color: "#3F7397", pts: rel("blend|2.25|false").concat(rel("blend|2.25|False")) },
          { name: "Elo", color: "#C35A2C", pts: rel("elo|0.0|true").concat(rel("elo|0.0|True")) },
        ]} />
      </div>

      <h2>Simulating the season</h2>
      <p>
        For each forecast we play out every remaining game 50,000 times. A game&rsquo;s margin is drawn from a normal distribution centered on the
        ratings gap plus home court and rest, with a standard deviation of {ep.margin_model.sigma.toFixed(1)} points. Every simulation then applies the
        NBA&rsquo;s official tiebreakers (head-to-head, division leader, division and conference record, record against playoff teams, point
        differential), runs the play-in tournament, and plays out a best-of-seven bracket with real home-court order.
      </p>
      <h3>Uncertainty about the teams themselves</h3>
      <p>
        Simulating only game-to-game luck makes a forecast too confident, because it assumes we know exactly how good every team is. We
        add that uncertainty explicitly. In the Elo model, ratings keep updating inside each simulation, so a team that gets hot in a simulated season stays hot. In the
        adjusted model, each team gets one random strength shock per simulation. We sized both by replaying nine past seasons from five dates each and checking how often
        the final win total landed inside our 80% range:
      </p>
      <table className="data">
        <thead><tr><th>Configuration</th><th>Win error</th><th>CRPS</th><th>In 80% range</th><th>Playoff Brier</th></tr></thead>
        <tbody>
          {sc.summary.map((s) => {
            const chosen = (s.model === "elo" && s.dyn && s.sigma_team === 0) || (s.model === "blend" && s.sigma_team === 2.25);
            return (
              <tr key={`${s.model}${s.sigma_team}${s.dyn}`} className={chosen ? "best" : ""}>
                <td>{s.model === "elo" ? "Elo" : "Adjusted"}{s.dyn ? ", ratings update in-sim" : ""}, strength σ = {s.sigma_team}{chosen ? "  ← used" : ""}</td>
                <td>{s.win_mae.toFixed(2)}</td><td>{s.win_crps.toFixed(2)}</td><td>{Math.round(s.cover80 * 100)}%</td><td>{f3(s.po_brier)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        <b>Precision isn&rsquo;t certainty.</b> With 50,000 simulations, the sampling error on any probability is at most about 0.2 percentage points.
        That only tells you the simulation has converged. How much to trust the forecast comes from the backtests above.
      </p>

      {ev.model_c && <ModelCMethod ev={ev} />}
      {ev.player_rating && ev.awards && <PlayerMethod ev={ev} />}

      <h2>Known limitations</h2>
      <ul>
        <li>Injuries count only once a player is listed Out; game-day rest and late scratches are missed. Replays of past dates can't use injuries, because there's no archive of past injury reports.</li>
        <li>Unscheduled NBA Cup games (semifinal pairings and make-up games still marked TBD) are simulated as neutral-site games between teams in the same conference.</li>
        <li>The tiebreaker &ldquo;record against playoff-eligible teams&rdquo; treats the top ten in each conference as playoff-eligible.</li>
        <li>Game data comes from an unofficial public feed, which could change without notice.</li>
      </ul>
      <p className="note">Code, parameters and every forecast snapshot are versioned. Each run records its data cutoff, model version, parameters, random seed and simulation count.</p>
    </article>
  );
}

const FEATURE_LABEL: Record<string, string> = { war: "WAR", team_wpct: "Team win %", ppg: "Points per game", impact: "Impact",
  prior_all_nba: "recent All-NBA selections", prior_all_def: "recent All-Defensive selections", stocks_100: "steals + blocks per 100",
  dreb_100: "defensive rebounds per 100", team_drtg_neg: "team defense", mpg: "minutes per game", gp_frac: "share of games played",
  d_ppg: "change in scoring", d_impact: "change in Impact", prior_all_star: "past All-Star selections" };
const PICKS: Record<string, number> = { all_nba: 15, all_def: 10, all_rookie: 10, all_star: 24 };

function PlayerMethod({ ev }: { ev: Eval }) {
  const pr = ev.player_rating!, aw = ev.awards!;

  return (
    <>
      <h2>Player ratings and award predictions</h2>
      <p>
        Every player gets an <b>Impact</b> rating: points per 100 possessions better than an average player. It combines a box-score estimate,
        weighted by how each stat relates to on-court plus-minus across {pr.fit_report.player_seasons.toLocaleString()} player-seasons, with the
        player&rsquo;s own plus-minus{pr.lam > 0 ? `, shrunk toward zero (weight ${pr.lam})` : ""}. Each team&rsquo;s ratings are then shifted so
        that they add up to the team&rsquo;s actual net rating. This season&rsquo;s rating starts from the previous three seasons and gives way to
        current results as possessions accumulate (the prior is worth {pr.prior_poss.toLocaleString()} possessions). <b>Wins above replacement</b>{" "}
        converts Impact into wins over a replacement-level player, at {pr.pts_per_win.toFixed(1)} points of margin per win.
      </p>
      <p>
        For the awards, we simulate every player&rsquo;s rest of season, covering games played, minutes and performance, inside the same simulated
        seasons as the team forecast, so a player&rsquo;s MVP chances rise and fall with his team&rsquo;s record. In each simulation a voting model
        picks the winners. It was fit on the actual winners from the past decade and weighs the season-end numbers voters reward. The 65-game
        rule applies to every award except Rookie of the Year and All-Rookie; players who can no longer reach it get exactly zero.
      </p>
      <table className="data">
        <thead><tr><th>Award</th><th style={{ textAlign: "left" }}>What voters weigh, most first</th><th>Log loss</th><th>Simple rule</th><th>Correct picks</th></tr></thead>
        <tbody>
          {Object.entries(aw).map(([k, m]) => {
            const order = m.features.map((f, i) => [f, m.theta[i]] as const).filter(([, t]) => t > 0).sort((a, b) => b[1] - a[1]);
            const neg = m.features.map((f, i) => [f, m.theta[i]] as const).filter(([, t]) => t < -0.3);
            return (
              <tr key={k}>
                <td>{m.label ?? k}{m.confidence === "low" ? " (low confidence)" : ""}</td>
                <td style={{ textAlign: "left" }}>{order.map(([f]) => FEATURE_LABEL[f] ?? f).join(", ")}{neg.length ? `; penalizes ${neg.map(([f]) => FEATURE_LABEL[f] ?? f).join(", ")}` : ""}</td>
                <td>{m.backtest ? m.backtest.mean.log_loss.toFixed(3) : "–"}</td>
                <td>{m.backtest ? m.backtest.mean.baseline_log_loss.toFixed(3) : "–"}</td>
                <td>{m.backtest ? (!PICKS[k] ? `${Math.round(m.backtest.mean.hits * m.backtest.by_season.length)} of ${m.backtest.by_season.length} winners`
                  : `${m.backtest.mean.hits.toFixed(1)} of ${PICKS[k]} per season`) : "–"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="note">Backtest: each season from {Math.min(...aw.mvp.seasons)} to {Math.max(...aw.mvp.seasons)} is predicted from its final numbers by a model fit on
        the other seasons, and compared with a one-number rule (WAR for MVP and All-NBA, steals plus blocks for the defensive awards,
        scoring for the rookie awards, Sixth Man and All-Star, change in scoring for Most Improved). All-Star is tested on the numbers as of
        each season&rsquo;s late-January selection date. Lower log loss is better. A few feature choices
        (MVP, the rookie awards, Most Improved) were made on this same backtest, so those margins are somewhat optimistic.</p>
    </>
  );
}

function ModelCMethod({ ev }: { ev: Eval }) {
  const t = ev.model_c!.test_2023_2026;
  return (
    <>
      <h3>Players and injuries in the team forecast</h3>
      <p>
        Before every game, each team&rsquo;s strength is also rebuilt from its players: every player&rsquo;s rating (see below), weighted by the
        minutes he has been playing lately, plus whatever the team&rsquo;s results say beyond its players&rsquo; box scores. That adds two inputs to
        the adjusted-strength model: how strong the players are, and how much the expected lineup changes when someone is ruled out. Players
        listed Out are removed until their return date (for a week when none is given), and their minutes go to the rest of the rotation.
      </p>
      <table className="data">
        <thead><tr><th>Season-by-season test, 2022-23 to 2025-26</th><th>Log loss</th><th>Brier</th><th>Accuracy</th></tr></thead>
        <tbody>
          {Object.entries(t).filter(([k]) => k.startsWith("B")).map(([k, m]) => (
            <tr key={k}><td>{k.replace("(current)", "alone").replace("c1−c0", "lineup changes").replace("(c0)", "")}</td><td>{m.log_loss.toFixed(4)}</td><td>{m.brier.toFixed(4)}</td><td>{(m.accuracy * 100).toFixed(1)}%</td></tr>
          ))}
        </tbody>
      </table>
      <p className="note">The injury test treats who actually played as if it were the injury report, which includes late scratches, so its gain is an
        upper bound. Player strength alone uses only information available before the game.</p>
    </>
  );
}
