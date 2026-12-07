"use client";
import * as d3 from "d3";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { fmtDate, pct } from "@/lib/format";
import type { PlayerDetail, PlayerRun } from "@/lib/playerTypes";
import { useWidth } from "@/lib/useWidth";
import PlayerBadge from "./PlayerBadge";

const STEEL = "#3F7397", ORANGE = "#C35A2C", MID = "#B9B4AA", INK2 = "#5B5853";
const season = (s: number) => `${s - 1}-${String(s).slice(2)}`;

export default function PlayerPage({ slug }: { slug: string }) {
  const { data, error } = useJSON<{ run: PlayerRun; player: PlayerDetail }>(`players/${slug}.json`);
  if (error) return <main className="page"><p className="note">No forecast for this player.</p></main>;
  if (!data) return <main className="page"><p className="note">Loading…</p></main>;
  const p = data.player;
  const age = p.dob ? Math.floor((Date.now() - new Date(p.dob).getTime()) / 3.15576e10) : null;
  const ht = p.height_in ? `${Math.floor(p.height_in / 12)}′${Math.round(p.height_in % 12)}″` : null;
  return (
    <main className="page player">
      <p className="meta"><a href="/players/">← Award predictions</a></p>
      <div className="player-head">
        <PlayerBadge jersey={p.jersey} color={p.team_color} size={64} country={p.country} countryCode={p.country_code} />
        <div>
          <h1 className="hed" style={{ margin: 0 }}>{p.name}</h1>
          <p className="meta" style={{ margin: "4px 0 0" }}>
            {p.team_name}{p.pos ? ` · ${p.pos}` : ""}{age ? ` · ${age} years old` : ""}{ht ? ` · ${ht}` : ""}{p.weight_lb ? `, ${p.weight_lb} lb` : ""}
            {p.draft_year ? ` · ${p.draft_pick ? `No. ${p.draft_pick} pick` : "Drafted"} in ${p.draft_year}` : ""}
            {p.country ? ` · Born in ${p.country}` : ""}
          </p>
          {p.injury && <p className="inj-flag">{p.injury.status}{p.injury.return_date ? `, expected back ${fmtDate(p.injury.return_date)}` : ""}</p>}
        </div>
      </div>

      <div className="stat-row">
        {[["Games", p.gp], ["Minutes", p.mpg.toFixed(1)], ["Points", p.ppg.toFixed(1)], ["Rebounds", p.rpg.toFixed(1)], ["Assists", p.apg.toFixed(1)],
          ["TS%", p.ts ? `${(p.ts * 100).toFixed(1)}%` : "–"], ["Impact", `${p.impact > 0 ? "+" : ""}${p.impact.toFixed(1)}`], ["WAR", p.war.toFixed(1)]]
          .map(([k, v]) => <div key={k as string}><span className="label">{k}</span><b>{v}</b></div>)}
      </div>

      <div className="player-grid">
        <section>
          <h4>Profile vs. the league</h4>
          <p className="note">Percentile among players with at least 250 minutes this season.</p>
          <Percentiles p={p} />
        </section>
        <section>
          <h4>Wins above replacement by season</h4>
          <WarChart p={p} season={data.run.season} />
          <p className="note">This season: wins so far (dot), projected season total (●) and the middle 80% of outcomes (bar).</p>
          <h4 style={{ marginTop: 22 }}>Award chances</h4>
          <AwardOdds p={p} />
          <h4 style={{ marginTop: 22 }}>Most comparable seasons</h4>
          <Comps p={p} />
        </section>
      </div>

      <section>
        <h4>Recent games</h4>
        <GameLog p={p} />
      </section>
    </main>
  );
}

function dotColor(pctl: number, better: boolean | null) {
  if (better === null) return MID;
  const good = better ? pctl : 100 - pctl;
  return good >= 60 ? STEEL : good <= 40 ? ORANGE : MID;
}

function Percentiles({ p }: { p: PlayerDetail }) {
  const groups = [...new Set(p.profile.map((r) => r.group))];
  const fmt = (k: string, v: unknown) => {
    if (typeof v !== "number") return "–";
    return ["ts", "ft_pct", "fg3a_rate", "fta_rate"].includes(k) ? `${(v * 100).toFixed(1)}%` : v.toFixed(1);
  };
  return (
    <div className="pctl">
      <div className="pctl-legend note">
        <span><i style={{ background: ORANGE }} />Below average</span><span><i style={{ background: MID }} />Average</span><span><i style={{ background: STEEL }} />Above average</span>
      </div>
      {groups.map((g) => (
        <div key={g} className="pctl-group">
          <div className="label">{g}</div>
          {p.profile.filter((r) => r.group === g).map((r) => {
            const v = p.percentiles[r.key];
            return (
              <div key={r.key} className="pctl-row" title={v !== undefined ? `${ordinal(v)} percentile` : "Not enough minutes"}>
                <span className="pctl-label">{r.label}</span>
                <span className="pctl-val">{fmt(r.key, p[r.key])}</span>
                <svg viewBox="0 0 200 18" className="pctl-track" preserveAspectRatio="none" aria-label={`${r.label}: ${v !== undefined ? `${ordinal(v)} percentile` : "not enough minutes"}`}>
                  {[0, 25, 50, 75, 100].map((t) => <line key={t} x1={t * 2} x2={t * 2} y1={t === 50 ? 1 : 5} y2={t === 50 ? 17 : 13} stroke={t === 50 ? "#C9C3B8" : "#E4DFD5"} />)}
                  <line x1={0} x2={200} y1={9} y2={9} stroke="#E4DFD5" />
                  {v !== undefined && <circle cx={Math.max(5, Math.min(195, v * 2))} cy={9} r={5.5} fill={dotColor(v, r.better)} stroke="#FAF8F3" strokeWidth={1.5} />}
                </svg>
                <span className="pctl-n">{v ?? "–"}</span>
              </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function WarChart({ p, season }: { p: PlayerDetail; season: number }) {
  const [box, w] = useWidth<HTMLDivElement>(560);
  const cur = season;
  const pts = [...p.history.map((h) => ({ s: h.season, v: h.war })), { s: cur, v: p.proj_war[1] }];
  const W = Math.max(280, w), H = 200, m = { l: 30, r: 36, t: 14, b: 24 };
  const xs = d3.scalePoint<number>().domain(pts.map((d) => d.s)).range([m.l + 10, W - m.r - 10]);
  const ymax = Math.max(4, ...pts.map((d) => d.v), p.proj_war[2]) * 1.1;
  const ymin = Math.min(0, ...pts.map((d) => d.v));
  const y = d3.scaleLinear().domain([ymin, ymax]).nice().range([H - m.b, m.t]);
  const hist = pts.slice(0, -1);
  const line = d3.line<{ s: number; v: number }>().x((d) => xs(d.s)!).y((d) => y(d.v));
  return (
    <div ref={box}>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ maxWidth: "100%", height: "auto" }} role="img" aria-label="WAR by season">
        <g className="grid">{y.ticks(4).map((t) => <line key={t} x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />)}</g>
        {y.ticks(4).map((t) => <text key={t} x={m.l - 6} y={y(t) + 4} textAnchor="end">{t}</text>)}
        {pts.map((d) => <text key={d.s} x={xs(d.s)} y={H - 6} textAnchor="middle">{`'${String(d.s).slice(2)}`}</text>)}
        <rect x={xs(cur)! - 6} y={y(p.proj_war[2])} width={12} height={Math.max(2, y(p.proj_war[0]) - y(p.proj_war[2]))} fill="#D7E3EA" />
        {hist.length > 0 && <path d={line([...hist, { s: cur, v: p.proj_war[1] }]) ?? ""} fill="none" stroke="#163F5E" strokeWidth={2} />}
        {hist.map((d) => <g key={d.s}><circle cx={xs(d.s)} cy={y(d.v)} r={3.5} fill="#163F5E" /><text x={xs(d.s)} y={y(d.v) - 8} textAnchor="middle" style={{ fontSize: 11 }}>{d.v.toFixed(1)}</text></g>)}
        <circle cx={xs(cur)} cy={y(p.war)} r={3} fill="#FAF8F3" stroke={INK2} strokeWidth={1.5} />
        <circle cx={xs(cur)} cy={y(p.proj_war[1])} r={5} fill="#163F5E" />
        <text x={xs(cur)! + 9} y={y(p.proj_war[1]) + 4} style={{ fontSize: 11.5, fill: "#163F5E", fontWeight: 600 }}>{p.proj_war[1].toFixed(1)}</text>
      </svg>
    </div>
  );
}

const AWARD_ORDER: [string, string, boolean][] = [["mvp", "MVP", true], ["all_nba", "All-NBA", true], ["dpoy", "Defensive Player of the Year", true],
  ["all_def", "All-Defensive", true], ["roy", "Rookie of the Year", false], ["all_rookie", "All-Rookie", false],
  ["smoy", "Sixth Man of the Year", true], ["mip", "Most Improved", true], ["all_star", "All-Star roster", false]];

function AwardOdds({ p }: { p: PlayerDetail }) {
  const rows = AWARD_ORDER.filter(([k]) => p.awards[k] !== undefined).map(([k, label, g65]) => {
    const v = p.awards[k];
    const team = typeof v === "object" ? v as { team_1: number; team_2: number; team_3?: number; any: number } : null;
    return { k, label, g65, any: team ? team.any : (v as number), team };
  }).filter((r) => r.any >= 0.005);
  return (
    <>
      {rows.length === 0 ? <p className="note">Under 1% for every award.</p> : (
        <table className="data award-odds">
          <thead><tr><th>Award</th><th>Chance</th><th className="hide-sm">1st</th><th className="hide-sm">2nd</th><th className="hide-sm">3rd</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const { bg, fg } = cellColor(r.any, "champ");
              return (
                <tr key={r.k}>
                  <td>{r.label}{r.team && r.k !== "all_star" ? " (any team)" : ""}</td>
                  <td className="cell" style={{ background: bg, color: fg }}>{pct(r.any)}</td>
                  {(r.k === "all_star" ? [] : [r.team?.team_1, r.team?.team_2, r.team?.team_3]).map((t, i) => <td key={i} className="hide-sm">{t === undefined ? "" : pct(t)}</td>)}
                  {r.k === "all_star" && <><td className="hide-sm" /><td className="hide-sm" /><td className="hide-sm" /></>}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="note">
        {p.ineligible_65 ? "Can no longer reach the 65 games required for most awards (Rookie of the Year and All-Rookie are exempt)."
          : `Has played ${p.gp} games and can miss ${p.can_miss} more of the team’s ${p.games_left} remaining and still reach 65 (All-Star and the rookie awards have no games minimum).`}
      </p>
    </>
  );
}

function Comps({ p }: { p: PlayerDetail }) {
  if (!p.comps.length) return <p className="note">Not enough minutes this season to find comparable players.</p>;
  const unique = p.comps[0].similarity < 15;
  return (
    <ol className="comps">
      {unique && <p className="note" style={{ marginTop: 0 }}>No season since 2015 closely resembles this one. These are the nearest profiles, but none is a close match.</p>}
      {p.comps.map((c) => {
        const s = c.seasons;
        const W = 90, H = 26;
        const x = d3.scaleLinear().domain([c.season - 1, c.season + 4]).range([2, W - 2]);
        const y = d3.scaleLinear().domain([Math.min(0, ...s.map((d) => d.war)), Math.max(8, ...s.map((d) => d.war))]).range([H - 3, 3]);
        const line = d3.line<{ season: number; war: number }>().x((d) => x(d.season)).y((d) => y(d.war))(s) ?? "";
        const at = s.find((d) => d.season === c.season);
        return (
          <li key={c.id + c.season}>
            <span className="comp-name">{c.name} <span className="muted">{season(c.season)}</span></span>
            <span className="muted comp-sim">{unique ? "" : `similarity ${c.similarity}`}</span>
            <svg width={W} height={H} aria-label={`${c.name} WAR in following seasons`}>
              <line x1={x(c.season)} x2={x(c.season)} y1={2} y2={H - 2} stroke="#E4DFD5" />
              <path d={line} fill="none" stroke={INK2} strokeWidth={1.5} />
              {at && <circle cx={x(at.season)} cy={y(at.war)} r={2.5} fill="#163F5E" />}
            </svg>
          </li>
        );
      })}
      <p className="note">Closest player-seasons since 2015 by per-possession profile and Impact. The line shows that player&rsquo;s WAR the season before and up to four seasons after.</p>
    </ol>
  );
}

function GameLog({ p }: { p: PlayerDetail }) {
  const g = p.game_log.slice(-12).reverse();
  return (
    <div className="matrix-wrap">
      <table className="data gamelog">
        <thead><tr><th>Date</th><th>Opp.</th><th>Min</th><th>Pts</th><th>Reb</th><th>Ast</th><th>+/−</th></tr></thead>
        <tbody>
          {g.map((r) => (
            <tr key={r.date}>
              <td>{fmtDate(r.date)}</td><td>{r.opp}</td>
              {r.dnp ? <td colSpan={5} className="muted">Did not play</td> : <>
                <td>{Math.round(r.min)}</td><td>{r.pts}</td><td>{r.reb}</td><td>{r.ast}</td><td>{r.pm > 0 ? "+" : ""}{r.pm}</td></>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 1st, 2nd, 3rd, 4th … 11th, 12th, 13th … 21st, 22nd … */
function ordinal(n: number): string {
  const t = n % 100;
  if (t >= 11 && t <= 13) return `${n}th`;
  return `${n}${["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
}
