"use client";
import * as d3 from "d3";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { fmtDate, pct } from "@/lib/format";
import type { History, Snapshot } from "@/lib/types";

/** Three structurally different directions, rendered from the same live forecast. */
export default function Directions() {
  const snap = useJSON<Snapshot>("latest-blend.json").data;
  const hist = useJSON<History>("history-blend.json").data;
  if (!snap || !hist) return <p className="meta">Loading…</p>;
  return (
    <>
      <h1 className="hed">Three ways to draw a forecast</h1>
      <p className="dek">
        Before committing to a design we built three structurally different prototypes, all from the live forecast. The published page uses A
        as its spine, B&rsquo;s sense of movement (the change-since toggle and the championship race), and C&rsquo;s distributions (in every team drill-down).
      </p>
      <section>
        <h2 className="section">A. Statistical newspaper</h2>
        <p className="section-dek">The matrix is the page. Probability is cell shade; you read across a row and down a column. Densest and most scannable.</p>
        <DirA snap={snap} />
      </section>
      <section>
        <h2 className="section">B. Living league table</h2>
        <p className="section-dek">Rank is position. Each Western team is a line moving through the season by projected-wins rank, and the line&rsquo;s weight is its playoff chance. Change is the story.</p>
        <DirB snap={snap} hist={hist} conf="W" />
      </section>
      <section>
        <h2 className="section">C. Forecast laboratory</h2>
        <p className="section-dek">Every number is a distribution. Each Eastern team is the shape of its 50,000 simulated seasons, so you see the honest width of the range before any single number.</p>
        <DirC snap={snap} conf="E" />
      </section>
    </>
  );
}

function DirA({ snap }: { snap: Snapshot }) {
  const cols = [["p_playoffs", "PO"], ["p_r2", "R2"], ["p_cf", "CF"], ["p_finals", "Fin"], ["p_champ", "Title"]] as const;
  const teams = [...snap.teams].sort((a, b) => b.p_champ - a.p_champ).slice(0, 12);
  return (
    <table className="seeds" style={{ maxWidth: 560 }}>
      <thead><tr><th /><th>W-L</th><th>Proj</th>{cols.map(([, l]) => <th key={l}>{l}</th>)}</tr></thead>
      <tbody>
        {teams.map((t) => (
          <tr key={t.abbr}>
            <td className="tm">{t.location} {t.name}</td><td>{t.w}-{t.l}</td><td>{Math.round(t.proj_w)}</td>
            {cols.map(([k]) => { const c = cellColor(t[k], k === "p_champ" ? "champ" : "prob"); return <td key={k} style={{ background: c.bg, color: c.fg, height: 26 }}>{pct(t[k])}</td>; })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function DirB({ snap, hist, conf }: { snap: Snapshot; hist: History; conf: "E" | "W" }) {
  const teams = snap.teams.filter((t) => t.conf === conf);
  const W = 1100, H = 440, m = { l: 20, r: 190, t: 10, b: 24 };
  const n = hist.dates.length;
  const ranks: Record<string, number[]> = {};
  for (let i = 0; i < n; i++) {
    const order = [...teams].sort((a, b) => hist.teams[b.abbr].proj_w[i] - hist.teams[a.abbr].proj_w[i]);
    order.forEach((t, r) => { (ranks[t.abbr] ??= []).push(r + 1); });
  }
  const x = d3.scaleLinear().domain([0, n - 1]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([1, 15]).range([m.t + 8, H - m.b]);
  const line = d3.line<number>().x((_, i) => x(i)).y((r) => y(r)).curve(d3.curveBumpX);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Rank by projected wins over time">
      <line x1={m.l} x2={W - m.r} y1={(y(6) + y(7)) / 2} y2={(y(6) + y(7)) / 2} stroke="#191817" strokeDasharray="3 3" />
      <line x1={m.l} x2={W - m.r} y1={(y(10) + y(11)) / 2} y2={(y(10) + y(11)) / 2} stroke="#8C887F" strokeDasharray="3 3" />
      <text x={m.l} y={(y(6) + y(7)) / 2 - 4}>Top six</text>
      <text x={m.l} y={(y(10) + y(11)) / 2 - 4}>Play-in</text>
      {teams.map((t) => {
        const h = hist.teams[t.abbr];
        const r = ranks[t.abbr];
        return (
          <g key={t.abbr}>
            <path d={line(r) ?? ""} fill="none" stroke={t.color} strokeWidth={1 + 5 * h.p_playoffs[n - 1]} strokeOpacity={0.85} />
            <text x={W - m.r + 8} y={y(r[n - 1]) + 4} style={{ fill: "#191817", fontWeight: 600 }}>
              {r[n - 1]}. {t.name} <tspan style={{ fill: "#5B5853", fontWeight: 400 }}>{Math.round(t.proj_w)} W · {pct(t.p_playoffs)}</tspan>
            </text>
          </g>
        );
      })}
      {[0, Math.floor(n / 2), n - 1].map((i, j) => <text key={i} x={x(i)} y={H - 4} textAnchor={j === 0 ? "start" : j === 2 ? "end" : "middle"}>{fmtDate(hist.dates[i])}</text>)}
    </svg>
  );
}

function DirC({ snap, conf }: { snap: Snapshot; conf: "E" | "W" }) {
  const teams = snap.teams.filter((t) => t.conf === conf).sort((a, b) => b.proj_w - a.proj_w);
  const W = 1100, rowH = 34, H = teams.length * rowH + 56, m = { l: 160, r: 120 };
  const lo = 8, hi = 74;
  const x = d3.scaleLinear().domain([lo, hi]).range([m.l, W - m.r]);
  const ymax = d3.max(teams, (t) => d3.max(t.win_hist)) ?? 0.1;
  const y = d3.scaleLinear().domain([0, ymax]).range([0, rowH * 1.25]);
  const base = (i: number) => 44 + i * rowH + rowH * 0.55;
  const wins = d3.range(lo, hi + 1);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Distribution of final wins per team">
      <defs><clipPath id="dirc"><rect x={m.l} y={0} width={W - m.l - m.r} height={H} /></clipPath></defs>
      {[20, 30, 41, 50, 60, 70].map((w) => <g key={w}><line x1={x(w)} x2={x(w)} y1={14} y2={H - 24} stroke="#E4DFD5" /><text x={x(w)} y={H - 8} textAnchor="middle">{w}</text></g>)}
      <text x={x(41)} y={10} textAnchor="middle">.500</text>
      <g clipPath="url(#dirc)">
        {teams.map((t, i) => {
          const b = base(i);
          const area = d3.area<number>().x((w) => x(w)).y0(b).y1((w) => b - y(t.win_hist[w])).curve(d3.curveBasis);
          return <path key={t.abbr} d={area(wins) ?? ""} fill="#C9D9E4" fillOpacity={0.92} stroke="#163F5E" strokeWidth={0.8} />;
        })}
      </g>
      {teams.map((t, i) => {
        const b = base(i);
        return (
          <g key={t.abbr}>
            <line x1={x(t.win_p10)} x2={x(t.win_p90)} y1={b + 4} y2={b + 4} stroke="#163F5E" strokeWidth={3} />
            <circle cx={x(t.proj_w)} cy={b + 4} r={3.5} fill="#C35A2C" />
            <text x={m.l - 10} y={b + 4} textAnchor="end" style={{ fill: "#191817", fontWeight: 600, fontSize: 13 }}>{t.location} {t.name}</text>
            <text x={W - m.r + 10} y={b + 4} style={{ fontSize: 12 }}>{t.win_p10}–{t.win_p90} wins</text>
          </g>
        );
      })}
    </svg>
  );
}
