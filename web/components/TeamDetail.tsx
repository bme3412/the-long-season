"use client";
import * as d3 from "d3";
import { cellColor } from "@/lib/color";
import { fmtDate, pctLong } from "@/lib/format";
import type { History, Injuries, Snapshot, Team } from "@/lib/types";
import { useJSON } from "@/lib/data";
import type { PlayerIndex } from "@/lib/playerTypes";
import PlayerBadge from "./PlayerBadge";

export default function TeamDetail({ team: t, snap, history, injuries }: { team: Team; snap: Snapshot; history: History | null; injuries: Injuries | null }) {
  const byAbbr = new Map(snap.teams.map((x) => [x.abbr, x]));
  const inj = injuries?.teams[t.abbr] ?? [];
  const isElo = snap.run.model === "elo";
  const missProb = 1 - t.p_playoffs;
  return (
    <div className="detail">
      <div>
        <h4>Final regular-season wins, {snap.run.n_sims.toLocaleString()} simulations</h4>
        <WinHistogram t={t} />
        <p className="note" style={{ marginTop: 6 }}>
          Shaded: middle 80% ({t.win_p10}–{t.win_p90} wins). Dashed line: wins already banked ({t.w}). Median {t.win_p50}.
        </p>
        <h4 style={{ marginTop: 18 }}>Conference seed</h4>
        <SeedStrip t={t} />
        <p className="note" style={{ marginTop: 6 }}>
          Top six {pctLong(t.p_top6)} · play-in {pctLong(t.p_playin)} · miss postseason {pctLong(missProb)}
        </p>
      </div>
      <div>
        <h4>How the forecast has moved</h4>
        {history ? <TeamHistory abbr={t.abbr} history={history} color={t.color} /> : <p className="note">Loading…</p>}
        <h4 style={{ marginTop: 18 }}>Most likely opponents</h4>
        <div className="paths">
          {t.pathways.map((r) => (
            <div className="rd" key={r.round}>
              <span style={{ color: "var(--ink-2)" }}>{r.round}</span>
              <span className="ops">
                {r.opponents.length === 0 ? <span className="note">—</span> : r.opponents.slice(0, 3).map((o) => (
                  <span className="o" key={o.abbr}>{byAbbr.get(o.abbr)?.name ?? o.abbr} <b>{pctLong(o.p)}</b></span>
                ))}
              </span>
            </div>
          ))}
          <p className="note" style={{ marginTop: 6 }}>Chance the matchup happens at all (both teams get there).</p>
        </div>
      </div>
      <div>
        <h4>Team sheet</h4>
        <dl className="facts">
          <dt>Record</dt><dd>{t.w}–{t.l} (home {t.home}, away {t.away})</dd>
          <dt>Last 10</dt><dd>{t.last10}</dd>
          <dt>Point diff.</dt><dd>{t.pts_diff_pg > 0 ? "+" : ""}{t.pts_diff_pg.toFixed(1)} per game</dd>
          <dt>{isElo ? "Elo" : "Rating"}</dt><dd>{isElo ? Math.round(t.rating) : `${t.rating > 0 ? "+" : ""}${t.rating.toFixed(1)} pts vs. average`}</dd>
          {t.off !== null && t.def !== null && (<>
            <dt>Adj. offense</dt><dd>{t.off > 0 ? "+" : ""}{t.off.toFixed(1)} pts/game</dd>
            <dt>Adj. defense</dt><dd>{t.def > 0 ? "+" : ""}{t.def.toFixed(1)} pts/game <span className="note">(+ = allows fewer)</span></dd>
          </>)}
          <dt>Games left</dt><dd>{t.games_remaining}</dd>
          {t.sos_remaining !== null && <><dt>Remaining SOS</dt><dd>{t.sos_remaining > 0 ? "+" : ""}{t.sos_remaining.toFixed(1)} pts <span className="note">(avg. opponent rating)</span></dd></>}
        </dl>
        <TopPlayers abbr={t.abbr} />
        <h4 style={{ marginTop: 18 }}>Injury report</h4>
        {t.injury_pts !== undefined && t.injury_pts !== null && t.injury_pts < -0.05 && (
          <p className="inj-cost">Current absences cost an estimated <b>{Math.abs(t.injury_pts).toFixed(1)} points per game</b> until players return. The forecast accounts for this.</p>
        )}
        {inj.length === 0 ? <p className="note">No players listed.</p> : (
          <ul className="inj">
            {inj.slice(0, 6).map((i) => (
              <li key={i.player}>
                {i.player}<span className="st">{i.status}</span>
                {(i.injury || i.return_date) && <div className="note" style={{ margin: 0 }}>
                  {i.injury}{i.injury && i.return_date ? " · " : ""}{i.return_date ? `expected back ${fmtDate(i.return_date)}` : ""}
                </div>}
              </li>
            ))}
          </ul>
        )}
        <p className="note" style={{ marginTop: 6 }}>
          {injuries ? `As of ${fmtDate(injuries.fetched_at)}.` : ""} Players listed Out are removed from the team&rsquo;s
          expected lineup until their return date.
        </p>
      </div>
    </div>
  );
}

function WinHistogram({ t }: { t: Team }) {
  const W = 420, H = 130, m = { l: 4, r: 4, t: 8, b: 20 };
  const lo = Math.max(0, Math.min(t.win_p025 - 4, t.w)), hi = Math.min(82, t.win_p975 + 4);
  const x = d3.scaleBand<number>().domain(d3.range(lo, hi + 1)).range([m.l, W - m.r]).paddingInner(0.12);
  const ymax = d3.max(t.win_hist.slice(lo, hi + 1)) ?? 1;
  const y = d3.scaleLinear().domain([0, ymax]).range([H - m.b, m.t]);
  const ticks = x.domain().filter((w) => w % 5 === 0);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img"
      aria-label={`Distribution of ${t.name} final wins; 80% between ${t.win_p10} and ${t.win_p90}`}>
      {x.domain().map((w) => (
        <rect key={w} x={x(w)} width={x.bandwidth()} y={y(t.win_hist[w])} height={H - m.b - y(t.win_hist[w])}
          fill={w >= t.win_p10 && w <= t.win_p90 ? "#3F7397" : "#B8CCD9"} />
      ))}
      <line x1={(x(t.w) ?? 0) + x.bandwidth() / 2} x2={(x(t.w) ?? 0) + x.bandwidth() / 2} y1={m.t} y2={H - m.b} stroke="#191817" strokeDasharray="3 2" />
      <text x={(x(t.w) ?? 0) + x.bandwidth() / 2 + 4} y={m.t + 9}>banked {t.w}</text>
      <line x1={m.l} x2={W - m.r} y1={H - m.b} y2={H - m.b} stroke="#191817" />
      {ticks.map((w) => <text key={w} x={(x(w) ?? 0) + x.bandwidth() / 2} y={H - 5} textAnchor="middle">{w}</text>)}
    </svg>
  );
}

function SeedStrip({ t }: { t: Team }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(15, 1fr)", gap: 2, fontFamily: "var(--cond)" }}>
      {t.seed_probs.map((p, i) => {
        const { bg, fg } = cellColor(p);
        return (
          <div key={i} style={{ textAlign: "center", borderLeft: i === 6 || i === 10 ? "2px solid #191817" : undefined }}>
            <div style={{ fontSize: 10, color: "var(--ink-3)" }}>{i + 1}</div>
            <div title={`Seed ${i + 1}: ${pctLong(p)}`} style={{ background: bg, color: fg, fontSize: 11, height: 22, lineHeight: "22px", fontVariantNumeric: "tabular-nums" }}>
              {p >= 0.005 ? Math.round(p * 100) : ""}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function TeamHistory({ abbr, history }: { abbr: string; history: History; color?: string }) {
  const h = history.teams[abbr];
  const dates = history.dates.map((d) => new Date(`${d}T12:00:00`));
  const champMax = Math.max(0.01, d3.max(h.p_champ) ?? 0);
  // Title axis fits the team's own peak, rounded up to a clean step
  const step = champMax > 0.4 ? 0.2 : champMax > 0.2 ? 0.1 : champMax > 0.08 ? 0.05 : champMax > 0.04 ? 0.02 : 0.01;
  const champTop = Math.min(1, Math.ceil((champMax * 1.08) / step) * step);
  return (
    <>
      <ProbPanel label="Make playoffs" dates={dates} vals={h.p_playoffs} top={1} ticks={[0, 0.5, 1]} color="#3F7397" showX={false} />
      <ProbPanel label="Win title" dates={dates} vals={h.p_champ} top={champTop}
        ticks={[0, champTop / 2, champTop]} color="#C35A2C" showX />
      <p className="note" style={{ marginTop: 4 }}>Each panel has its own scale; the title axis tops out at {Math.round(champTop * 100)}%.</p>
    </>
  );
}

function ProbPanel({ label, dates, vals, top, ticks, color, showX }: {
  label: string; dates: Date[]; vals: number[]; top: number; ticks: number[]; color: string; showX: boolean;
}) {
  const W = 380, H = showX ? 104 : 86, m = { l: 38, r: 44, t: 18, b: showX ? 20 : 4 };
  const x = d3.scaleTime().domain(d3.extent(dates) as [Date, Date]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, top]).range([H - m.b, m.t]);
  const line = d3.line<number>().x((_, i) => x(dates[i])).y((v) => y(v)).curve(d3.curveMonotoneX);
  const area = d3.area<number>().x((_, i) => x(dates[i])).y0(y(0)).y1((v) => y(v)).curve(d3.curveMonotoneX);
  const last = vals.length - 1;
  const fmt = (v: number) => { const p = v * 100; return p === 0 ? "0%" : p < 1 ? "<1%" : p > 99 && p < 100 ? ">99%" : `${Math.round(p)}%`; };
  const tick = (v: number) => `${+(v * 100).toFixed(top < 0.05 ? 1 : 0)}%`;
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${label} probability over time, now ${fmt(vals[last])}`}>
      <text x={m.l} y={11} style={{ fill: color, fontWeight: 600 }}>{label.toUpperCase()}</text>
      <g className="grid">{ticks.map((v) => <line key={v} x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} />)}</g>
      {ticks.map((v) => <text key={v} x={m.l - 6} y={y(v) + 4} textAnchor="end">{tick(v)}</text>)}
      <path d={area(vals) ?? ""} fill={color} opacity={0.1} />
      <path d={line(vals) ?? ""} fill="none" stroke={color} strokeWidth={2} />
      <circle cx={x(dates[last])} cy={y(vals[last])} r={3} fill={color} />
      <text x={x(dates[last]) + 6} y={y(vals[last]) + 4} style={{ fill: color, fontWeight: 600 }}>{fmt(vals[last])}</text>
      {showX && x.ticks(4).map((d) => <text key={+d} x={x(d)} y={H - 4} textAnchor="middle">{d3.timeFormat("%b %-d")(d)}</text>)}
    </svg>
  );
}

function TopPlayers({ abbr }: { abbr: string }) {
  const idx = useJSON<PlayerIndex>("players/index.json").data;
  if (!idx) return null;
  const top = idx.players.filter((p) => p.team === abbr).sort((a, b) => b.war - a.war).slice(0, 5);
  if (!top.length) return null;
  return (
    <>
      <h4 style={{ marginTop: 18 }}>Top players</h4>
      <ul className="top-players">
        {top.map((p) => (
          <li key={p.id}>
            <a href={`/players/${p.slug}/`}>
              <PlayerBadge jersey={p.jersey} color={p.team_color} size={20} country={p.country} countryCode={p.country_code} />
              <span className="nm">{p.name}</span>
            </a>
            <span className="tnum">{p.ppg.toFixed(1)} pts · {p.impact > 0 ? "+" : ""}{p.impact.toFixed(1)} impact · {p.war.toFixed(1)} WAR</span>
          </li>
        ))}
      </ul>
    </>
  );
}
