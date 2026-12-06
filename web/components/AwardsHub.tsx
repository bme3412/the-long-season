"use client";
import * as d3 from "d3";
import { useMemo, useState } from "react";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { fmtDate, fmtTime, pct } from "@/lib/format";
import type { AwardHistory, AwardsLatest, PlayerIndex, PlayerRow } from "@/lib/playerTypes";
import { useWidth } from "@/lib/useWidth";
import PlayerBadge from "./PlayerBadge";

type AwardKey = "mvp" | "all_nba";
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2"];
const FIELD = "#DEDAD1";
const INK = "#191817", INK2 = "#5B5853";

export default function AwardsHub() {
  const index = useJSON<PlayerIndex>("players/index.json");
  const latest = useJSON<AwardsLatest>("awards/latest.json");
  const history = useJSON<AwardHistory>("awards/history.json");
  const [award, setAward] = useState<AwardKey>("mvp");
  const [q, setQ] = useState("");
  const byId = useMemo(() => new Map(index.data?.players.map((p) => [p.id, p]) ?? []), [index.data]);

  if (index.error || latest.error) return <main className="page"><p className="note">Player forecasts are not available yet.</p></main>;
  if (!index.data || !latest.data) return <main className="page"><p className="note">Loading…</p></main>;
  const run = latest.data.run;
  const mvp = latest.data.awards.mvp.ids.map((id) => byId.get(id)!).filter(Boolean);
  const [a, b, c] = mvp;
  const matches = q.length >= 2 ? index.data.players.filter((p) => p.name.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];

  return (
    <main className="page">
      <h1 className="hed">2026–27 NBA award predictions</h1>
      <p className="dek">
        {a.name} is the projected MVP favorite, with a <b>{Math.round(a.awards.mvp * 100)} percent</b> chance, ahead of {b.name} ({Math.round(b.awards.mvp * 100)} percent)
        and {c.name} ({Math.round(c.awards.mvp * 100)} percent). Award odds come from simulating every player&rsquo;s rest of season {run.n_sims.toLocaleString()} times,
        inside the same simulated seasons as the team forecast.
      </p>
      <p className="meta">
        Updated <b>{fmtDate(run.forecast_ts, { month: "short", day: "numeric" })}, {fmtTime(run.forecast_ts)} ET</b> · players must appear in 65 games to be
        eligible for MVP and All-NBA
      </p>

      <div className="controls">
        <div className="ctl seg">
          <span className="lbl">Award</span>
          {(["mvp", "all_nba"] as const).map((k) => (
            <button key={k} aria-pressed={award === k} onClick={() => setAward(k)}>{latest.data!.awards[k].label}</button>
          ))}
        </div>
        <div className="ctl player-search">
          <span className="lbl">Find a player</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name…" aria-label="Find a player" />
          {matches.length > 0 && (
            <ul className="search-results">
              {matches.map((p) => <li key={p.id}><a href={`/players/${p.slug}/`}>{p.name} <span className="muted">{p.team_name}</span></a></li>)}
            </ul>
          )}
        </div>
      </div>

      {award === "mvp" ? <MvpTable rows={mvp} /> : <AllNbaTable rows={latest.data.awards.all_nba.ids.map((id) => byId.get(id)!).filter(Boolean)} />}
      <p className="note" style={{ marginTop: 8 }}>
        Impact: points per 100 possessions better than an average player, from box scores adjusted to team results. WAR: wins above a replacement-level player.
        Projected WAR shows the middle 80% of season-end outcomes.
      </p>

      {history.data && history.data.dates.length > 2 && (
        <section>
          <h2 className="section">How the {award === "mvp" ? "MVP" : "All-NBA"} race has moved</h2>
          <p className="section-dek">{award === "mvp"
            ? "Share of MVP chances, rebuilt day by day from the results known at the time. The bands add up to 100%."
            : "Chance to make an All-NBA team, day by day, for the leading candidates."}</p>
          {award === "mvp" ? <MvpRace h={history.data} byId={byId} /> : <AllNbaLines h={history.data} byId={byId} />}
        </section>
      )}
    </main>
  );
}

function PlayerCell({ p }: { p: PlayerRow }) {
  return (
    <a className="team-cell" href={`/players/${p.slug}/`}>
      <span className="tick" style={{ background: p.team_color }} />
      <PlayerBadge jersey={p.jersey} color={p.team_color} size={24} />
      <span><span className="nm">{p.name}</span> <span className="cf">{p.team}</span></span>
    </a>
  );
}

function Eligibility({ p }: { p: PlayerRow }) {
  if (p.ineligible_65) return <span className="inelig" title="Can no longer reach 65 games">Ineligible</span>;
  return <span className={p.can_miss <= 3 ? "risk" : "muted"} title={`Has played ${p.gp}; can miss ${p.can_miss} more of ${p.games_left} team games`}>
    {p.gp} <span className="sub">can miss {p.can_miss}</span></span>;
}

function WarRange({ p, max }: { p: PlayerRow; max: number }) {
  const x = (v: number) => 4 + (Math.max(0, v) / max) * 112;
  const [lo, mid, hi] = p.proj_war;
  return (
    <svg width="120" height="16" aria-label={`Projected WAR ${lo} to ${hi}, median ${mid}`}>
      <rect x={x(lo)} y={4} width={Math.max(2, x(hi) - x(lo))} height={8} fill="#B8CCD9" />
      <line x1={x(p.war)} x2={x(p.war)} y1={2} y2={14} stroke="#8C887F" strokeDasharray="2 1.5" />
      <circle cx={x(mid)} cy={8} r={3} fill="#163F5E" />
    </svg>
  );
}

function MvpTable({ rows }: { rows: PlayerRow[] }) {
  const max = Math.max(...rows.map((p) => p.proj_war[2])) * 1.05;
  return (
    <div className="matrix-wrap">
      <table className="matrix awards">
        <thead><tr>
          <th className="team">Player</th><th>Games</th><th className="hide-sm">PPG</th><th className="hide-sm">RPG</th><th className="hide-sm">APG</th>
          <th className="hide-sm">Impact</th><th>WAR</th><th className="hide-sm" style={{ textAlign: "left" }}>Projected WAR</th><th className="champ-h">Win MVP</th>
        </tr></thead>
        <tbody>
          {rows.map((p) => {
            const { bg, fg } = cellColor(p.awards.mvp, "champ");
            return (
              <tr key={p.id} className="team-row">
                <td className="team"><PlayerCell p={p} /></td>
                <td className="rec"><Eligibility p={p} /></td>
                <td className="hide-sm">{p.ppg.toFixed(1)}</td><td className="hide-sm">{p.rpg.toFixed(1)}</td><td className="hide-sm">{p.apg.toFixed(1)}</td>
                <td className="hide-sm">{p.impact > 0 ? "+" : ""}{p.impact.toFixed(1)}</td>
                <td>{p.war.toFixed(1)}</td>
                <td className="hide-sm" style={{ textAlign: "left" }}><WarRange p={p} max={max} /></td>
                <td className="cell champ" style={{ background: bg, color: fg }}>{p.ineligible_65 ? "—" : pct(p.awards.mvp)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function AllNbaTable({ rows }: { rows: PlayerRow[] }) {
  const max = Math.max(...rows.map((p) => p.proj_war[2])) * 1.05;
  const cols = [["team_1", "1st team"], ["team_2", "2nd team"], ["team_3", "3rd team"], ["any", "Any team"]] as const;
  return (
    <div className="matrix-wrap">
      <table className="matrix awards">
        <thead><tr>
          <th className="team">Player</th><th>Games</th><th className="hide-sm">PPG</th><th className="hide-sm">Impact</th><th>WAR</th>
          <th className="hide-sm" style={{ textAlign: "left" }}>Projected WAR</th>
          {cols.map(([k, l]) => <th key={k} className={k === "any" ? "champ-h" : "hide-sm"}>{l}</th>)}
        </tr></thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id} className="team-row">
              <td className="team"><PlayerCell p={p} /></td>
              <td className="rec"><Eligibility p={p} /></td>
              <td className="hide-sm">{p.ppg.toFixed(1)}</td>
              <td className="hide-sm">{p.impact > 0 ? "+" : ""}{p.impact.toFixed(1)}</td>
              <td>{p.war.toFixed(1)}</td>
              <td className="hide-sm" style={{ textAlign: "left" }}><WarRange p={p} max={max} /></td>
              {cols.map(([k]) => {
                const v = p.awards.all_nba[k];
                const { bg, fg } = cellColor(v, k === "any" ? "champ" : "prob");
                return <td key={k} className={`cell${k === "any" ? " champ" : " hide-sm"}`} style={{ background: bg, color: fg }}>{p.ineligible_65 ? "—" : pct(v)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MvpRace({ h, byId }: { h: AwardHistory; byId: Map<string, PlayerRow> }) {
  const [box, boxW] = useWidth<HTMLDivElement>(1140);
  const narrow = boxW < 640;
  const last = h.dates.length - 1;
  const ids = Object.keys(h.players).filter((id) => byId.has(id)).sort((a, b) => (byId.get(b)!.awards.mvp - byId.get(a)!.awards.mvp)).slice(0, 6);
  const keys = [...ids, "FIELD"];
  const rows = h.dates.map((_, i) => {
    const r: Record<string, number> = {};
    let s = 0;
    for (const id of ids) { r[id] = h.players[id].mvp[i] ?? 0; s += r[id]; }
    r.FIELD = Math.max(0, 1 - s);
    return r;
  });
  const stack = d3.stack<Record<string, number>>().keys(keys)(rows);
  const dates = h.dates.map((d) => new Date(`${d}T12:00:00`));
  const W = Math.max(300, boxW), H = narrow ? 280 : 360, m = narrow ? { l: 36, r: 6, t: 8, b: 24 } : { l: 44, r: 190, t: 10, b: 28 };
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const area = d3.area<d3.SeriesPoint<Record<string, number>>>().x((_, i) => x(dates[i])).y0((d) => y(d[0])).y1((d) => y(d[1])).curve(d3.curveMonotoneX);
  const color = (k: string) => (k === "FIELD" ? FIELD : SERIES[ids.indexOf(k)]);
  const name = (k: string) => (k === "FIELD" ? "Everyone else" : h.players[k].name.split(" ").slice(-1)[0]);
  const labels = stack.map((s) => ({ k: s.key, y: y((s[last][0] + s[last][1]) / 2) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 16) labels[i].y = labels[i - 1].y + 16;
  return (
    <div ref={box}>
      <div className="legend" style={{ marginBottom: 6 }}>
        {keys.map((k) => <span key={k}><svg width="10" height="10"><rect width="10" height="10" rx="2" fill={color(k)} /></svg>{name(k)}{narrow ? ` ${pct(rows[last][k])}` : ""}</span>)}
      </div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ maxWidth: "100%", height: "auto" }} role="img" aria-label="Share of MVP chances over the season">
        {stack.map((s) => <path key={s.key} d={area(s) ?? ""} fill={color(s.key)} stroke="#FAF8F3" strokeWidth={1.5} />)}
        {[0, 0.25, 0.5, 0.75, 1].map((v) => <text key={v} x={m.l - 8} y={y(v) + 4} textAnchor="end">{v * 100}%</text>)}
        {x.ticks(narrow ? 3 : 6).map((d) => <text key={+d} x={x(d)} y={H - 8} textAnchor="middle">{d3.timeFormat("%b %-d")(d)}</text>)}
        {!narrow && labels.map(({ k, y: ly }) => (
          <g key={k}>
            <rect x={W - m.r + 8} y={ly - 5} width={10} height={10} rx={2} fill={color(k)} />
            <text x={W - m.r + 24} y={ly + 4} style={{ fill: INK, fontSize: 12.5, fontWeight: k === "FIELD" ? 400 : 600 }}>
              {name(k)} <tspan style={{ fontWeight: 400, fill: INK2 }}>{pct(rows[last][k])}</tspan>
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}

function AllNbaLines({ h, byId }: { h: AwardHistory; byId: Map<string, PlayerRow> }) {
  // Small multiples, one per leading candidate: the same 0–100% scale, like the team playoff-odds view.
  const ids = Object.keys(h.players).filter((id) => byId.has(id)).sort((a, b) => byId.get(b)!.awards.all_nba.any - byId.get(a)!.awards.all_nba.any).slice(0, 18);
  const dates = h.dates.map((d) => new Date(`${d}T12:00:00`));
  const W = 170, H = 54;
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([2, W - 2]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - 3, 3]);
  return (
    <div className="mgrid six">
      {ids.map((id) => {
        const s = h.players[id].all_nba.map((v) => v ?? 0);
        const p = byId.get(id)!;
        const line = d3.line<number>().x((_, i) => x(dates[i])).y((v) => y(v)).curve(d3.curveMonotoneX)(s) ?? "";
        const area = d3.area<number>().x((_, i) => x(dates[i])).y0(y(0)).y1((v) => y(v)).curve(d3.curveMonotoneX)(s) ?? "";
        return (
          <a key={id} className="mcell" href={`/players/${p.slug}/`} style={{ textDecoration: "none" }}>
            <div className="mhead"><span>{p.name.split(" ").slice(-1)[0]} <span className="mrank">{p.team}</span></span><b>{pct(p.awards.all_nba.any)}</b></div>
            <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${p.name} All-NBA chances over time`}>
              <line x1={2} x2={W - 2} y1={y(0.5)} y2={y(0.5)} stroke="#C9C3B8" strokeDasharray="2 2" />
              <line x1={2} x2={W - 2} y1={y(0)} y2={y(0)} stroke="#E4DFD5" />
              <path d={area} fill="#C35A2C" opacity={0.12} /><path d={line} fill="none" stroke="#C35A2C" strokeWidth={1.75} />
            </svg>
          </a>
        );
      })}
    </div>
  );
}
