"use client";
import { track } from "@/lib/track";
import * as d3 from "d3";
import { useMemo, useState } from "react";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { fmtDate, fmtTime, pct } from "@/lib/format";
import type { AwardHistory, AwardMeta, AwardsLatest, PlayerIndex, PlayerRow, TeamOdds } from "@/lib/playerTypes";
import type { Status } from "@/lib/types";
import { useWidth } from "@/lib/useWidth";
import PlayerBadge from "./PlayerBadge";

const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2"];
const FIELD = "#DEDAD1";
const INK = "#191817", INK2 = "#5B5853";

const GROUPS: [string, string[]][] = [["Most valuable", ["mvp", "all_nba"]], ["Defense", ["dpoy", "all_def"]],
  ["Rookies", ["roy", "all_rookie"]], ["Role and growth", ["smoy", "mip"]], ["Midseason", ["all_star"]]];

const DEK: Record<string, string> = {
  mvp: "Chance to be named Most Valuable Player. Voters reward value (WAR), team success and scoring.",
  all_nba: "Chance to make each All-NBA team (15 players, no positions).",
  dpoy: "Chance to win Defensive Player of the Year. Box scores see defense only through steals, blocks, defensive rebounds and team defense, so treat it with care.",
  all_def: "Chance to make each All-Defensive team (10 players).",
  roy: "Chance to win Rookie of the Year. No 65-game rule, but voters reward rookies who play most of the season.",
  all_rookie: "Chance to make each All-Rookie team (10 players).",
  smoy: "Chance to win Sixth Man of the Year. Only players who come off the bench in most of their games qualify.",
  mip: "Chance to win Most Improved Player, measured against last season. Voters rarely pick players who were already stars.",
  all_star: "Chance to make the All-Star roster (24 spots), selected in late January by fans, players, media and coaches. Past selections stand in for popularity. Once the rosters are announced, this shows the actual selections.",
};

type Col = { key: string; label: string; fmt: (p: PlayerRow) => string; sm?: boolean };
const sign = (v: number | undefined) => (v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}`);
const STAT: Record<string, Col> = {
  ppg: { key: "ppg", label: "PPG", fmt: (p) => p.ppg.toFixed(1) },
  rpg: { key: "rpg", label: "RPG", fmt: (p) => p.rpg.toFixed(1), sm: true },
  apg: { key: "apg", label: "APG", fmt: (p) => p.apg.toFixed(1), sm: true },
  mpg: { key: "mpg", label: "Min", fmt: (p) => p.mpg.toFixed(1), sm: true },
  impact: { key: "impact", label: "Impact", fmt: (p) => sign(p.impact), sm: true },
  war: { key: "war", label: "WAR", fmt: (p) => p.war.toFixed(1) },
  stocks: { key: "stocks100", label: "Stl+Blk /100", fmt: (p) => (p.stocks100 ?? 0).toFixed(1) },
  drtg: { key: "team_drtg", label: "Team def. rtg", fmt: (p) => (p.team_drtg ?? 0).toFixed(1), sm: true },
  bench: { key: "bench_share", label: "Off bench", fmt: (p) => `${Math.round((p.bench_share ?? 0) * 100)}%` },
  dppg: { key: "d_ppg", label: "Δ PPG", fmt: (p) => sign(p.d_ppg) },
  dimp: { key: "d_impact", label: "Δ Impact", fmt: (p) => sign(p.d_impact), sm: true },
};
const COLS: Record<string, string[]> = {
  mvp: ["ppg", "rpg", "apg", "impact", "war"], all_nba: ["ppg", "impact", "war"],
  dpoy: ["stocks", "drtg", "impact", "war"], all_def: ["stocks", "drtg", "impact"],
  roy: ["ppg", "rpg", "apg", "mpg", "war"], all_rookie: ["ppg", "mpg", "war"],
  smoy: ["ppg", "bench", "impact", "war"], mip: ["ppg", "dppg", "dimp", "war"], all_star: ["ppg", "rpg", "apg", "impact", "war"],
};

export default function AwardsHub() {
  const index = useJSON<PlayerIndex>("players/index.json");
  const latest = useJSON<AwardsLatest>("awards/latest.json");
  const history = useJSON<AwardHistory>("awards/history.json");
  const status = useJSON<Status>("status.json");
  const playerWarning = status.data?.warnings?.some((w) => w.stage.startsWith("players"));
  const [award, setAward] = useState("mvp");
  const [q, setQ] = useState("");
  const byId = useMemo(() => new Map(index.data?.players.map((p) => [p.id, p]) ?? []), [index.data]);

  if (index.error || latest.error) return <main className="page"><p className="note">Player forecasts are not available yet.</p></main>;
  if (!index.data || !latest.data) return <main className="page"><p className="note">Loading…</p></main>;
  const run = latest.data.run;
  const awards = latest.data.awards;
  const meta = awards[award];
  const rows = meta.ids.map((id) => byId.get(id)!).filter(Boolean);
  const mvp = awards.mvp.ids.map((id) => byId.get(id)!).filter(Boolean);
  const mvpPct = (p: PlayerRow) => `${Math.round((p.awards.mvp as number) * 100)} percent`;
  const [lead, ...chasers] = mvp.slice(0, 3);
  const matches = q.length >= 2 ? index.data.players.filter((p) => p.name.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];

  return (
    <main className="page">
      <h1 className="hed">2026–27 NBA award predictions</h1>
      <p className="dek">
        {lead && <>{lead.name} is the projected MVP favorite, with a <b>{mvpPct(lead)}</b> chance{chasers.length ? <>, ahead of {chasers.map((p, i) => (
          <span key={p.id}>{i ? " and " : ""}{p.name} ({mvpPct(p)})</span>))}</> : null}.</>}<span className="only-lg"> Award odds come from simulating every player&rsquo;s rest of season {run.n_sims.toLocaleString()} times,
        inside the same simulated seasons as the team forecast.</span>
      </p>
      <p className="meta">Updated <b>{fmtDate(run.forecast_ts, { month: "short", day: "numeric" })}, {fmtTime(run.forecast_ts)} ET</b></p>
      {playerWarning && (
        <p className="stale">The latest update could not refresh all player data. These predictions are from the time shown above.</p>
      )}

      <div className="award-strip only-sm-flex" role="tablist" aria-label="Award">
        {GROUPS.flatMap(([, keys]) => keys).filter((k) => awards[k]).map((k) => (
          <button key={k} role="tab" aria-selected={award === k} onClick={() => { setAward(k); track("Award tab", { award: k }); }}>{awards[k].short}</button>
        ))}
      </div>
      <div className="award-nav" role="tablist" aria-label="Award">
        {GROUPS.map(([g, keys]) => (
          <div key={g} className="award-group">
            <span className="lbl">{g}</span>
            <div className="seg">
              {keys.filter((k) => awards[k]).map((k) => (
                <button key={k} role="tab" aria-selected={award === k} onClick={() => { setAward(k); track("Award tab", { award: k }); }}>{awards[k].short}</button>
              ))}
            </div>
          </div>
        ))}
        <div className="ctl player-search">
          <span className="lbl">Find a player</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a player…" aria-label="Find a player" />
          {matches.length > 0 && (
            <ul className="search-results">
              {matches.map((p) => <li key={p.id}><a href={`/players/${p.slug}/`} onClick={() => track("Player search result", { player: p.slug })}>{p.name} <span className="muted">{p.team_name}</span></a></li>)}
            </ul>
          )}
        </div>
      </div>

      <h2 className="award-title">{meta.label}{meta.confidence === "low" && <span className="low-conf" title="Backtest edge over the simple rule is small">Low confidence</span>}</h2>
      <p className="note" style={{ margin: "0 0 10px", maxWidth: 760 }}>{DEK[award]}{meta.rules.includes("g65") ? " Players must appear in 65 games to be eligible." : ""}</p>
      <AwardTable award={award} meta={meta} rows={rows} />
      <p className="note" style={{ marginTop: 8 }}>
        Impact: points per 100 possessions better than an average player, from box scores adjusted to team results. WAR: wins above a replacement-level player.
      </p>

      {history.data && history.data.dates.length > 2 && history.data.awards[award] && (
        <section>
          <h2 className="section">How the {meta.short} race has moved</h2>
          <p className="section-dek">{meta.kind === "single"
            ? `Share of ${meta.short} chances, rebuilt day by day from the results known at the time. The bands add up to 100%.`
            : meta.kind === "select" ? `Chance to make the ${meta.label} roster, day by day, for the leading candidates.`
            : `Chance to make an ${meta.label} team, day by day, for the leading candidates.`}</p>
          {meta.kind === "single"
            ? <StackedRace dates={history.data.dates} series={history.data.awards[award]} order={meta.ids} label={meta.short} />
            : <TeamLines dates={history.data.dates} series={history.data.awards[award]} order={meta.ids} byId={byId} label={meta.label} />}
        </section>
      )}
    </main>
  );
}

function PlayerCell({ p }: { p: PlayerRow }) {
  return (
    <a className="team-cell" href={`/players/${p.slug}/`}>
      <span className="tick" style={{ background: p.team_color }} />
      <PlayerBadge jersey={p.jersey} color={p.team_color} size={24} country={p.country} countryCode={p.country_code} />
      <span><span className="nm">{p.name}</span> <span className="cf">{p.team}</span></span>
    </a>
  );
}

function Games({ p, g65 }: { p: PlayerRow; g65: boolean }) {
  if (!g65) return <span>{p.gp}</span>;
  if (p.ineligible_65) return <span className="inelig" title="Can no longer reach 65 games">Ineligible</span>;
  return <span className={p.can_miss <= 3 ? "risk" : "muted"} title={`Has played ${p.gp}; can miss ${p.can_miss} more of ${p.games_left} team games`}>
    {p.gp} <span className="sub">can miss {p.can_miss}</span></span>;
}

function AwardTable({ award, meta, rows }: { award: string; meta: AwardMeta; rows: PlayerRow[] }) {
  const g65 = meta.rules.includes("g65");
  const stats = (COLS[award] ?? ["ppg", "war"]).map((k) => STAT[k]);
  const probCols: [string, string][] = meta.kind === "single" ? [["win", "Win"]] : meta.kind === "select" ? [["any", "Selected"]]
    : [...(["1st", "2nd", "3rd"].slice(0, meta.teams).map((l, i) => [`team_${i + 1}`, `${l} team`] as [string, string])), ["any", "Any team"]];
  return (
    <div className="matrix-wrap">
      <table className="matrix awards">
        <thead><tr>
          <th className="team">Player</th><th>Games</th>
          {stats.map((c, i) => <th key={c.key} className={c.sm || i > 0 ? "hide-sm" : ""}>{c.label}</th>)}
          {probCols.map(([k, l]) => <th key={k} className={k === "win" || k === "any" ? "champ-h" : "hide-sm"}>{l}</th>)}
        </tr></thead>
        <tbody>
          {rows.map((p) => {
            const v = p.awards[award];
            const inel = g65 && p.ineligible_65;
            return (
              <tr key={p.id} className="team-row">
                <td className="team"><PlayerCell p={p} /></td>
                <td className="rec"><Games p={p} g65={g65} /></td>
                {stats.map((c, i) => <td key={c.key} className={c.sm || i > 0 ? "hide-sm" : ""}>{c.fmt(p)}</td>)}
                {probCols.map(([k]) => {
                  const x = typeof v === "number" ? v : ((v as TeamOdds)?.[k as keyof TeamOdds] ?? 0);
                  const main = k === "win" || k === "any";
                  const { bg, fg } = cellColor(x, main ? "champ" : "prob");
                  return <td key={k} className={`cell${main ? " champ" : " hide-sm"}`} style={{ background: bg, color: fg }}>{inel ? "—" : pct(x)}</td>;
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

type Series = Record<string, { name: string; team: string; values: (number | null)[] }>;

function StackedRace({ dates: ds, series, order, label }: { dates: string[]; series: Series; order: string[]; label: string }) {
  const [box, boxW] = useWidth<HTMLDivElement>(1140);
  const narrow = boxW < 640;
  const last = ds.length - 1;
  const ids = order.filter((id) => series[id]).slice(0, 6);
  const keys = [...ids, "FIELD"];
  const rows = ds.map((_, i) => {
    const r: Record<string, number> = {};
    let s = 0;
    for (const id of ids) { r[id] = series[id].values[i] ?? 0; s += r[id]; }
    r.FIELD = Math.max(0, 1 - s);
    return r;
  });
  const stack = d3.stack<Record<string, number>>().keys(keys)(rows);
  const dates = ds.map((d) => new Date(`${d}T12:00:00`));
  const W = Math.max(300, boxW), H = narrow ? 280 : 360, m = narrow ? { l: 36, r: 6, t: 8, b: 24 } : { l: 44, r: 200, t: 10, b: 28 };
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const area = d3.area<d3.SeriesPoint<Record<string, number>>>().x((_, i) => x(dates[i])).y0((d) => y(d[0])).y1((d) => y(d[1])).curve(d3.curveMonotoneX);
  const color = (k: string) => (k === "FIELD" ? FIELD : SERIES[ids.indexOf(k)]);
  const name = (k: string) => (k === "FIELD" ? "Everyone else" : series[k].name.split(" ").slice(-1)[0]);
  const labels = stack.map((s) => ({ k: s.key, y: y((s[last][0] + s[last][1]) / 2) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 16) labels[i].y = labels[i - 1].y + 16;
  const overflow = labels.length ? labels[labels.length - 1].y - (H - m.b - 4) : 0;
  if (overflow > 0) labels.forEach((l) => (l.y -= overflow));
  return (
    <div ref={box}>
      <div className="legend" style={{ marginBottom: 6 }}>
        {keys.map((k) => <span key={k}><svg width="10" height="10"><rect width="10" height="10" rx="2" fill={color(k)} /></svg>{name(k)}{narrow ? ` ${pct(rows[last][k])}` : ""}</span>)}
      </div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ maxWidth: "100%", height: "auto" }} role="img" aria-label={`Share of ${label} chances over the season`}>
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

function TeamLines({ dates: ds, series, order, byId, label }: { dates: string[]; series: Series; order: string[]; byId: Map<string, PlayerRow>; label: string }) {
  // One small chart per leading candidate, all on the same 0–100% scale.
  const ids = order.filter((id) => series[id] && byId.has(id)).slice(0, 18);
  const dates = ds.map((d) => new Date(`${d}T12:00:00`));
  const W = 170, H = 54;
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([2, W - 2]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - 3, 3]);
  return (
    <div className="mgrid six">
      {ids.map((id) => {
        const s = series[id].values.map((v) => v ?? 0);
        const p = byId.get(id)!;
        const line = d3.line<number>().x((_, i) => x(dates[i])).y((val) => y(val)).curve(d3.curveMonotoneX)(s) ?? "";
        const area = d3.area<number>().x((_, i) => x(dates[i])).y0(y(0)).y1((val) => y(val)).curve(d3.curveMonotoneX)(s) ?? "";
        return (
          <a key={id} className="mcell" href={`/players/${p.slug}/`} style={{ textDecoration: "none" }}>
            <div className="mhead"><span>{p.name.split(" ").slice(-1)[0]} <span className="mrank">{p.team}</span></span><b>{pct(s[s.length - 1])}</b></div>
            <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${p.name} ${label} chances over time`}>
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
