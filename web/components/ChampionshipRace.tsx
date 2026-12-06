"use client";
import { track } from "@/lib/track";
import * as d3 from "d3";
import { useMemo, useState } from "react";
import { fmtDate, pctLong } from "@/lib/format";
import type { History, Snapshot, Team } from "@/lib/types";
import { useWidth } from "@/lib/useWidth";

type View = "title" | "playoffs" | "wins";

// Categorical slots (validated on the paper surface; adjacent CVD ΔE ≥ 11.8). Contrast is
// below 3:1 for some slots, so every band is also labeled directly and listed in the hover.
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2"];
const FIELD = "#DEDAD1";
const INK = "#191817", INK2 = "#5B5853", RULE = "#E4DFD5";
const dayFmt = d3.timeFormat("%b %-d");

const VIEWS: { key: View; label: string; dek: string }[] = [
  { key: "title", label: "Title odds", dek: "Share of all championship chances. The bands always add up to 100%, so one team gaining means others losing." },
  { key: "playoffs", label: "Playoff odds", dek: "Each team’s chance to make the playoffs (including via the play-in), on the same 0–100% scale. Ordered by today’s odds; the dashed line is 50%." },
  { key: "wins", label: "Projected wins", dek: "Where each team was projected to finish on opening night versus today. The bar is today’s middle-80% range of final win totals." },
];

export default function ChampionshipRace({ history, snap, selectedDate }: { history: History; snap: Snapshot; selectedDate: string | null }) {
  const [view, setView] = useState<View>("title");
  const dek = VIEWS.find((v) => v.key === view)!.dek;
  return (
    <div>
      <div className="controls" style={{ marginTop: 0 }}>
        <div className="ctl seg">
          <span className="lbl">Show</span>
          {VIEWS.map((v) => (
            <button key={v.key} aria-pressed={view === v.key} onClick={() => { setView(v.key); track("Season chart view", { view: v.key }); }}>{v.label}</button>
          ))}
        </div>
      </div>
      <p className="note" style={{ margin: "4px 0 10px", maxWidth: 720 }}>{dek}</p>
      {view === "title" && <TitleShare history={history} snap={snap} selectedDate={selectedDate} />}
      {view === "playoffs" && <PlayoffMultiples history={history} snap={snap} />}
      {view === "wins" && <WinsDumbbell history={history} snap={snap} />}
    </div>
  );
}

/* ---------- 1. Title odds: stacked share of 100% ---------- */

function TitleShare({ history, snap, selectedDate }: { history: History; snap: Snapshot; selectedDate: string | null }) {
  const [hoverI, setHoverI] = useState<number | null>(null);
  const [box, boxW] = useWidth<HTMLDivElement>(1140);
  const meta = new Map(snap.teams.map((t) => [t.abbr, t]));
  const last = history.dates.length - 1;
  const dates = history.dates.map((d) => new Date(`${d}T12:00:00`));
  // Top six by today's odds; colour is fixed to that entity for the whole chart.
  const top = useMemo(() => Object.entries(history.teams).sort((a, b) => b[1].p_champ[last] - a[1].p_champ[last]).slice(0, 6).map(([k]) => k),
    [history, last]);
  const keys = [...top, "FIELD"];
  const rows = history.dates.map((_, i) => {
    const r: Record<string, number> = {};
    let s = 0;
    for (const k of top) { r[k] = history.teams[k].p_champ[i]; s += r[k]; }
    r.FIELD = Math.max(0, 1 - s);
    return r;
  });
  const stack = d3.stack<Record<string, number>>().keys(keys)(rows);
  const color = (k: string) => (k === "FIELD" ? FIELD : SERIES[top.indexOf(k)]);
  const name = (k: string) => (k === "FIELD" ? "Rest of league" : meta.get(k)?.name ?? k);

  const narrow = boxW < 640;
  const W = Math.max(300, boxW), H = narrow ? 290 : 400, m = narrow ? { l: 36, r: 6, t: 8, b: 24 } : { l: 44, r: 190, t: 10, b: 28 };
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const area = d3.area<d3.SeriesPoint<Record<string, number>>>()
    .x((_, i) => x(dates[i])).y0((d) => y(d[0])).y1((d) => y(d[1])).curve(d3.curveMonotoneX);

  // End labels at band midpoints, nudged apart
  const labels = stack.map((s) => ({ k: s.key, y: y((s[last][0] + s[last][1]) / 2) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 16) labels[i].y = labels[i - 1].y + 16;
  const overflow = labels.length ? labels[labels.length - 1].y - (H - m.b - 4) : 0;
  if (overflow > 0) labels.forEach((l) => (l.y -= overflow));

  const selI = selectedDate ? history.dates.indexOf(selectedDate) : -1;
  const hi = hoverI ?? last;
  const onMove = (e: React.MouseEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * (W - m.l - m.r) + m.l;
    setHoverI(d3.bisector((d: Date) => d).center(dates, x.invert(px)));
  };
  const tipX = Math.max(m.l, Math.min(W - 180, x(dates[hi]) > (W - m.r) - 200 ? x(dates[hi]) - 188 : x(dates[hi]) + 10));

  return (
    <div ref={box}>
      <Legend items={keys.map((k) => ({ color: color(k), label: narrow ? `${name(k)} ${pctLong(rows[last][k])}` : name(k) }))} />
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ maxWidth: "100%", height: "auto" }} role="img" aria-label="Share of championship probability over the season">
        {stack.map((s) => (
          <path key={s.key} d={area(s) ?? ""} fill={color(s.key)} stroke="#FAF8F3" strokeWidth={1.5}
            opacity={hoverI === null ? 1 : 0.92} />
        ))}
        <g className="grid">{[0.25, 0.5, 0.75].map((v) => <line key={v} x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} style={{ stroke: "rgba(250,248,243,.7)" }} />)}</g>
        {[0, 0.25, 0.5, 0.75, 1].map((v) => <text key={v} x={m.l - 8} y={y(v) + 4} textAnchor="end">{v * 100}%</text>)}
        {x.ticks(narrow ? 3 : 6).map((d) => <text key={+d} x={x(d)} y={H - 8} textAnchor="middle">{dayFmt(d)}</text>)}
        {selI >= 0 && selI !== last && <line x1={x(dates[selI])} x2={x(dates[selI])} y1={m.t} y2={H - m.b} stroke={INK} strokeDasharray="2 3" />}
        {!narrow && labels.map(({ k, y: ly }) => (
          <g key={k}>
            <rect x={W - m.r + 8} y={ly - 5} width={10} height={10} rx={2} fill={color(k)} />
            <text x={W - m.r + 24} y={ly + 4} style={{ fill: INK, fontSize: 12.5, fontWeight: k === "FIELD" ? 400 : 600 }}>
              {name(k)} <tspan style={{ fontWeight: 400, fill: INK2 }}>{pctLong(stack.find((s) => s.key === k)![last].data[k])}</tspan>
            </text>
          </g>
        ))}
        {hoverI !== null && (
          <g pointerEvents="none">
            <line x1={x(dates[hi])} x2={x(dates[hi])} y1={m.t} y2={H - m.b} stroke={INK} />
            <rect x={tipX} y={m.t + 4} width={178} height={24 + keys.length * 16} fill="#FAF8F3" stroke={INK} />
            <text x={tipX + 8} y={m.t + 20} style={{ fill: INK, fontWeight: 600 }}>{fmtDate(history.dates[hi], { month: "long", day: "numeric" })}</text>
            {keys.map((k, j) => (
              <g key={k}>
                <rect x={tipX + 8} y={m.t + 29 + j * 16} width={9} height={9} rx={2} fill={color(k)} />
                <text x={tipX + 22} y={m.t + 37 + j * 16} style={{ fill: INK }}>{name(k)}</text>
                <text x={tipX + 170} y={m.t + 37 + j * 16} textAnchor="end" style={{ fill: INK }}>{pctLong(rows[hi][k])}</text>
              </g>
            ))}
          </g>
        )}
        <rect x={m.l} y={m.t} width={W - m.l - m.r} height={H - m.t - m.b} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHoverI(null)} />
      </svg>
    </div>
  );
}

/* ---------- 2. Playoff odds: small multiples by conference ---------- */

function PlayoffMultiples({ history, snap }: { history: History; snap: Snapshot }) {
  const [hoverI, setHoverI] = useState<number | null>(null);
  const last = history.dates.length - 1;
  const hi = hoverI ?? last;
  const dates = history.dates.map((d) => new Date(`${d}T12:00:00`));
  const W = 170, H = 64, m = { l: 2, r: 2, t: 4, b: 4 };
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const line = d3.line<number>().x((_, i) => x(dates[i])).y((v) => y(v)).curve(d3.curveMonotoneX);
  const area = d3.area<number>().x((_, i) => x(dates[i])).y0(y(0)).y1((v) => y(v)).curve(d3.curveMonotoneX);
  const order = (conf: "E" | "W") => snap.teams.filter((t) => t.conf === conf)
    .sort((a, b) => b.p_playoffs - a.p_playoffs || b.proj_w - a.proj_w);
  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    setHoverI(d3.bisector((d: Date) => d).center(dates, x.invert(px)));
  };
  const fmt = (p: number) => (p >= 0.995 && p < 1 ? ">99%" : p > 0 && p < 0.005 ? "<1%" : `${Math.round(p * 100)}%`);

  return (
    <>
      <p className="meta" style={{ margin: "0 0 8px" }}>
        {hoverI === null ? <>Showing today. Hover any chart to read every team on one date ({dayFmt(dates[0])}–{dayFmt(dates[last])}).</>
          : <>Showing <b>{fmtDate(history.dates[hi], { month: "long", day: "numeric" })}</b></>}
      </p>
      <div className="multiples">
        {(["E", "W"] as const).map((conf) => (
          <div key={conf}>
            <h3 className="label" style={{ margin: "0 0 6px" }}>{conf === "E" ? "Eastern" : "Western"} Conference</h3>
            <div className="mgrid">
              {order(conf).map((t, rank) => {
                const s = history.teams[t.abbr].p_playoffs;
                const d = s[hi] - s[0];
                return (
                  <div key={t.abbr} className="mcell">
                    <div className="mhead">
                      <span><span className="mrank">{rank + 1}</span>{t.name}</span>
                      <b>{fmt(s[hi])}</b>
                    </div>
                    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" onMouseMove={onMove} onMouseLeave={() => setHoverI(null)}
                      aria-label={`${t.name} playoff odds: ${fmt(s[0])} on opening night, ${fmt(s[last])} today`}>
                      <line x1={m.l} x2={W - m.r} y1={y(0.5)} y2={y(0.5)} stroke="#C9C3B8" strokeDasharray="2 2" />
                      <line x1={m.l} x2={W - m.r} y1={y(0)} y2={y(0)} stroke={RULE} />
                      <line x1={m.l} x2={W - m.r} y1={y(1)} y2={y(1)} stroke={RULE} />
                      <path d={area(s) ?? ""} fill="#3F7397" opacity={0.14} />
                      <path d={line(s) ?? ""} fill="none" stroke="#3F7397" strokeWidth={1.75} />
                      {hoverI !== null && <line x1={x(dates[hi])} x2={x(dates[hi])} y1={m.t} y2={H - m.b} stroke={INK} strokeWidth={0.75} />}
                      <circle cx={x(dates[hi])} cy={y(s[hi])} r={2.75} fill="#163F5E" stroke="#FAF8F3" strokeWidth={1} />
                    </svg>
                    <div className="mfoot">
                      {Math.abs(d) < 0.005 ? <span className="muted">no change since opening night</span>
                        : <span className={d > 0 ? "up" : "down"}>{d > 0 ? "▲" : "▼"}{Math.round(Math.abs(d) * 100)} pts <span className="muted">since opening night</span></span>}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

/* ---------- 3. Projected wins: opening night → today ---------- */

function WinsDumbbell({ history, snap }: { history: History; snap: Snapshot }) {
  const [hover, setHover] = useState<{ t: Team; x: number; y: number } | null>(null);
  const last = history.dates.length - 1;
  const lo = Math.floor((d3.min(snap.teams, (t) => Math.min(t.win_p10, history.teams[t.abbr].proj_w[0])) ?? 10) / 5) * 5;
  const hiW = Math.ceil((d3.max(snap.teams, (t) => Math.max(t.win_p90, history.teams[t.abbr].proj_w[0])) ?? 70) / 5) * 5;
  const [box, boxW] = useWidth<HTMLDivElement>(560);
  const W = Math.max(300, boxW), narrow = W < 460, rowH = 26, m = { l: narrow ? 96 : 118, r: narrow ? 54 : 58, t: 26, b: 6 };
  const H = m.t + 15 * rowH + m.b;
  const x = d3.scaleLinear().domain([lo, hiW]).range([m.l, W - m.r]);

  return (
    <>
      <div className="legend" style={{ marginBottom: 8 }}>
        <span><svg width="14" height="10"><circle cx="6" cy="5" r="4" fill="#FAF8F3" stroke={INK2} strokeWidth="1.5" /></svg>Opening-night projection</span>
        <span><svg width="14" height="10"><circle cx="6" cy="5" r="4.5" fill="#163F5E" /></svg>Today&rsquo;s projection</span>
        <span><svg width="20" height="10"><rect x="0" y="2" width="20" height="6" rx="3" fill="#D7E3EA" /></svg>Today&rsquo;s middle-80% range</span>
        <span><svg width="10" height="12"><line x1="5" x2="5" y1="0" y2="12" stroke={INK2} strokeDasharray="2 2" /></svg>41 wins (.500)</span>
      </div>
      <div className="multiples">
        {(["E", "W"] as const).map((conf) => {
          const teams = snap.teams.filter((t) => t.conf === conf).sort((a, b) => b.proj_w - a.proj_w);
          return (
            <div key={conf} style={{ position: "relative" }} ref={conf === "E" ? box : undefined}>
              <h3 className="label" style={{ margin: "0 0 2px" }}>{conf === "E" ? "Eastern" : "Western"} Conference</h3>
              <svg className="chart" viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ maxWidth: "100%", height: "auto" }} role="img" aria-label={`${conf === "E" ? "Eastern" : "Western"} Conference projected wins, opening night vs today`}>
                {x.ticks(narrow ? 4 : 6).map((v) => (
                  <g key={v}>
                    <line x1={x(v)} x2={x(v)} y1={m.t - 6} y2={H - m.b} stroke={v === 41 ? "#C9C3B8" : RULE} strokeDasharray={v === 41 ? "2 2" : undefined} />
                    <text x={x(v)} y={m.t - 10} textAnchor="middle">{v}</text>
                  </g>
                ))}
                {!x.ticks(narrow ? 4 : 6).includes(41) && <line x1={x(41)} x2={x(41)} y1={m.t - 6} y2={H - m.b} stroke="#C9C3B8" strokeDasharray="2 2" />}
                {teams.map((t, i) => {
                  const cy = m.t + i * rowH + rowH / 2;
                  const open = history.teams[t.abbr].proj_w[0], now = history.teams[t.abbr].proj_w[last];
                  const d = now - open;
                  return (
                    <g key={t.abbr} onMouseMove={(e) => setHover({ t, x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY })} onMouseLeave={() => setHover(null)}>
                      <rect x={0} y={cy - rowH / 2} width={W} height={rowH} fill={hover?.t.abbr === t.abbr ? "#F1EEE6" : "transparent"} />
                      {i === 6 || i === 10 ? <line x1={0} x2={W} y1={cy - rowH / 2} y2={cy - rowH / 2} stroke={INK} strokeWidth={0.75} /> : null}
                      <text x={0} y={cy + 4} style={{ fill: INK, fontSize: 12.5 }}>{t.name}</text>
                      {!narrow && <text x={m.l - 8} y={cy + 4} textAnchor="end" style={{ fill: INK2, fontSize: 11 }}>{t.w}–{t.l}</text>}
                      <rect x={x(t.win_p10)} y={cy - 4} width={Math.max(2, x(t.win_p90) - x(t.win_p10))} height={8} rx={4} fill="#D7E3EA" />
                      <line x1={x(open)} x2={x(now)} y1={cy} y2={cy} stroke={INK2} strokeWidth={1.25} />
                      <circle cx={x(open)} cy={cy} r={4} fill="#FAF8F3" stroke={INK2} strokeWidth={1.5} />
                      <circle cx={x(now)} cy={cy} r={4.5} fill="#163F5E" stroke="#FAF8F3" strokeWidth={1} />
                      <text x={W - m.r + 8} y={cy + 4} style={{ fill: INK, fontSize: 12, fontWeight: 600 }}>{Math.round(now)}</text>
                      <text x={W - 2} y={cy + 4} textAnchor="end" style={{ fontSize: 11, fill: Math.abs(d) < 0.5 ? INK2 : d > 0 ? "#1F6E4A" : "#A63A1E" }}>
                        {Math.abs(d) < 0.5 ? "–" : `${d > 0 ? "▲" : "▼"}${Math.abs(d).toFixed(0)}`}
                      </text>
                    </g>
                  );
                })}
              </svg>
              {hover && hover.t.conf === conf && (() => {
                const h = history.teams[hover.t.abbr];
                return (
                  <div className="tip" style={{ position: "absolute", left: Math.max(0, Math.min(hover.x + 14, W - 250)), top: hover.y + 30, pointerEvents: "none" }}>
                    <b>{hover.t.location} {hover.t.name}</b> ({hover.t.w}–{hover.t.l})<br />
                    Opening night: {h.proj_w[0].toFixed(1)} wins<br />
                    Today: <b>{h.proj_w[last].toFixed(1)}</b> wins (80% range {hover.t.win_p10}–{hover.t.win_p90})
                  </div>
                );
              })()}
            </div>
          );
        })}
      </div>
      <p className="note" style={{ marginTop: 6 }}>Rules under the 6th and 10th rows mark the top-six and play-in lines by projected wins.</p>
    </>
  );
}

function Legend({ items }: { items: { color: string; label: string }[] }) {
  return (
    <div className="legend" style={{ marginBottom: 6 }}>
      {items.map((it) => (
        <span key={it.label}><svg width="10" height="10"><rect width="10" height="10" rx="2" fill={it.color} /></svg>{it.label}</span>
      ))}
    </div>
  );
}
