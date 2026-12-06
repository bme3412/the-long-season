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
  fte_comparison: { matched_games: number; ours_elo: Metrics; fte_elo: Metrics; fte_carmelo: Metrics; fte_raptor: Metrics;
    raptor_subset: { ours_elo: Metrics; fte_raptor: Metrics; fte_elo: Metrics } };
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
  const ep = ev.elo_params, mb = ev.model_b, sc = ev.season_calibration, fte = ev.fte_comparison;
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

      <h3>Against FiveThirtyEight</h3>
      <p>
        On the {fte.matched_games.toLocaleString()} games from 2015-16 through 2022-23 that both forecasts covered, our Elo beat FiveThirtyEight&rsquo;s
        published Elo. Its player-based models were better, which is the case for adding player data. (Our Elo was tuned on part of this window, so its edge over 538&rsquo;s Elo is partly in-sample.)
      </p>
      <table className="data">
        <thead><tr><th>Forecast</th><th>Games</th><th>Log loss</th><th>Brier</th></tr></thead>
        <tbody>
          <tr><td>Our Elo</td><td>{fte.ours_elo.games.toLocaleString()}</td><td>{f4(fte.ours_elo.log_loss)}</td><td>{f4(fte.ours_elo.brier)}</td></tr>
          <tr><td>538 Elo</td><td>{fte.fte_elo.games.toLocaleString()}</td><td>{f4(fte.fte_elo.log_loss)}</td><td>{f4(fte.fte_elo.brier)}</td></tr>
          <tr><td>538 RAPTOR (2019-20 on)</td><td>{fte.fte_raptor.games.toLocaleString()}</td><td>{f4(fte.fte_raptor.log_loss)}</td><td>{f4(fte.fte_raptor.brier)}</td></tr>
          <tr><td>Our Elo, same games</td><td>{fte.raptor_subset.ours_elo.games.toLocaleString()}</td><td>{f4(fte.raptor_subset.ours_elo.log_loss)}</td><td>{f4(fte.raptor_subset.ours_elo.brier)}</td></tr>
          <tr><td>538 CARM-Elo</td><td>{fte.fte_carmelo.games.toLocaleString()}</td><td>{f4(fte.fte_carmelo.log_loss)}</td><td>{f4(fte.fte_carmelo.brier)}</td></tr>
        </tbody>
      </table>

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

      <h2>Known limitations</h2>
      <ul>
        <li>No player data yet. Injuries and trades affect the ratings only after they show up in results. The injury list on each team page is informational.</li>
        <li>Unscheduled NBA Cup games (semifinal pairings and make-up games still marked TBD) are simulated as neutral-site games between teams in the same conference.</li>
        <li>The tiebreaker &ldquo;record against playoff-eligible teams&rdquo; treats the top ten in each conference as playoff-eligible.</li>
        <li>Game data comes from ESPN&rsquo;s public scoreboard, which is unofficial and could change without notice.</li>
      </ul>
      <p className="note">Code, parameters and every forecast snapshot are versioned. Each run records its data cutoff, model version, parameters, random seed and simulation count.</p>
    </article>
  );
}
