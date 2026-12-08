"use client";
import { track } from "@/lib/track";
import * as d3 from "d3";
import { useEffect, useMemo, useState } from "react";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { renderAwardCard } from "@/lib/awardShareImage";
import { addDays, delta, fmtDate, fmtTime, pct } from "@/lib/format";
import type { AwardHistory, AwardMeta, AwardOdds, AwardsHealthy, AwardsLatest, AwardsSnapshot, PlayerIndex, PlayerRow, PlayerRun, SnapshotRow, TeamOdds } from "@/lib/playerTypes";
import type { Status } from "@/lib/types";
import { useWidth } from "@/lib/useWidth";
import DateControls, { compareDate, type Compare } from "./DateControls";
import PlayerBadge from "./PlayerBadge";
import { ShareButton } from "./ShareButton";

const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2"];
const FIELD = "#DEDAD1";
const INK = "#191817", INK2 = "#5B5853";

/** One table per view: an individual award and its team honors side by side, like the team forecast's rounds. */
type View = { key: string; tab: string; title: string; single?: string; team?: string; stats: string[] };
const VIEWS: View[] = [
  { key: "mvp", tab: "MVP · All-NBA", title: "MVP and All-NBA", single: "mvp", team: "all_nba", stats: ["ppg", "rpg", "apg", "impact", "war"] },
  { key: "defense", tab: "DPOY · All-Defense", title: "Defensive Player of the Year and All-Defensive", single: "dpoy", team: "all_def", stats: ["stocks", "drtg", "impact", "war"] },
  { key: "rookies", tab: "ROY · All-Rookie", title: "Rookie of the Year and All-Rookie", single: "roy", team: "all_rookie", stats: ["ppg", "rpg", "apg", "mpg", "war"] },
  { key: "smoy", tab: "Sixth Man", title: "Sixth Man of the Year", single: "smoy", stats: ["ppg", "bench", "impact", "war"] },
  { key: "mip", tab: "Most Improved", title: "Most Improved Player", single: "mip", stats: ["ppg", "dppg", "dimp", "war"] },
  { key: "all_star", tab: "All-Star", title: "All-Star", team: "all_star", stats: ["ppg", "rpg", "apg", "impact", "war"] },
];

const DEK: Record<string, string> = {
  mvp: "Voters weigh WAR, team success and scoring.",
  all_nba: "All-NBA: 15 players, no positions.",
  dpoy: "Box scores only see steals, blocks, rebounds and team defense, so treat with care.",
  all_def: "All-Defense: 10 players.",
  roy: "Voters favor rookies who play most of the season.",
  all_rookie: "All-Rookie: 10 players.",
  smoy: "Only players who mostly come off the bench qualify.",
  mip: "Measured against last season; established stars rarely win.",
  all_star: "24 spots, picked in late January. Past selections stand in for popularity; actual rosters replace odds once announced.",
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

export default function AwardsHub() {
  const index = useJSON<PlayerIndex>("players/index.json");
  const latest = useJSON<AwardsLatest>("awards/latest.json");
  const history = useJSON<AwardHistory>("awards/history.json");
  const status = useJSON<Status>("status.json");
  const healthyData = useJSON<AwardsHealthy>("awards/healthy.json");
  const [injuries, setInjuries] = useState(true);
  const [date, setDate] = useState<string | null>(null); // null = latest
  const [compare, setCompare] = useState<Compare>("none");
  const dates = latest.data?.snapshots ?? [];
  const liveDate = latest.data?.date ?? null;
  const selDate = date && date !== liveDate ? date : null;
  const replay = useJSON<AwardsSnapshot>(selDate ? `awards/snapshots/${selDate}.json` : null);
  // As on the team forecast: the requested morning once loaded, else the one already on screen.
  const shownDate = selDate && replay.data ? replay.data.run.as_of : null;
  const replayPending = selDate !== null && shownDate !== selDate;
  const refDate = useMemo(() => compareDate(compare, shownDate ?? liveDate, dates), [compare, shownDate, liveDate, dates]);
  const cmp = useJSON<AwardsSnapshot>(refDate ? `awards/snapshots/${refDate}.json` : null);
  const cmpSnap = compare !== "none" && cmp.data?.run.as_of === refDate ? cmp.data : null;
  const prev = useMemo<Prev | null>(() => (cmpSnap ? { rows: new Map(cmpSnap.players.map((p) => [p.id, p])), odds: cmpSnap.odds ?? {}, nSims: cmpSnap.run.n_sims } : null), [cmpSnap]);
  // Only offer the toggle when the healthy odds belong to the same run as the table (replays have none).
  const healthy = !shownDate && healthyData.data && latest.data && healthyData.data.run.forecast_ts === latest.data.run.forecast_ts
    ? healthyData.data.players : null;
  const playerWarning = status.data?.warnings?.some((w) => w.stage.startsWith("players"));
  const [viewKey, setViewKey] = useState("mvp");
  const [q, setQ] = useState("");
  const liveById = useMemo(() => new Map(index.data?.players.map((p) => [p.id, p]) ?? []), [index.data]);
  // Snapshot rows carry every field the award tables read.
  const replayById = useMemo(() => new Map(replay.data?.players.map((p) => [p.id, p as PlayerRow]) ?? []), [replay.data]);
  const byId = shownDate ? replayById : liveById;

  if (index.error || latest.error) return <main className="page"><p className="note">Player forecasts are not available yet.</p></main>;
  if (!index.data || !latest.data) return <main className="page"><p className="note">Loading…</p></main>;
  const run = shownDate ? replay.data!.run : latest.data.run;
  const awards = shownDate ? replay.data!.awards : latest.data.awards;
  const view = VIEWS.find((v) => v.key === viewKey) ?? VIEWS[0];
  const views = VIEWS.filter((v) => (v.single && awards[v.single]) || (v.team && awards[v.team]));
  const metas = [view.single, view.team].filter((k): k is string => !!k && !!awards[k]).map((k) => ({ key: k, meta: awards[k] }));
  const pickView = (k: string) => { setViewKey(k); track("Award tab", { award: k }); };
  const mvp = awards.mvp.ids.map((id) => byId.get(id)!).filter(Boolean);
  const mvpPct = (p: PlayerRow) => `${Math.round((p.awards.mvp as number) * 100)} percent`;
  const [lead, ...chasers] = mvp.slice(0, 3);
  const ignoring = !!healthy && !injuries;
  const compareLabel = refDate ? `Forecast on ${fmtDate(refDate, { month: "long", day: "numeric" })}` : "";
  const matches = q.length >= 2 ? index.data.players.filter((p) => p.name.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];

  return (
    <main className="page">
      <h1 className="hed">2026–27 NBA award predictions</h1>
      <p className="dek">
        {shownDate ? <>As of the morning of {fmtDate(shownDate, { month: "long", day: "numeric" })}, </> : null}
        {lead && <>{lead.name} {shownDate ? "was" : "is"} the projected MVP favorite, with a <b>{mvpPct(lead)}</b> chance{chasers.length ? <>, ahead of {chasers.map((p, i) => (
          <span key={p.id}>{i ? " and " : ""}{p.name} ({mvpPct(p)})</span>))}</> : null}.</>}<span className="only-lg"> Award odds come from simulating every player&rsquo;s rest of season {run.n_sims.toLocaleString()} times,
        inside the same simulated seasons as the team forecast.</span>
      </p>
      <p className="meta">
        {shownDate
          ? <><span className="replay-flag">Replay</span>Forecast reconstructed with results through <b>{fmtDate(addDays(shownDate, -1), { month: "long", day: "numeric" })}</b> only</>
          : <>Updated <b>{fmtDate(run.forecast_ts, { month: "short", day: "numeric" })}, {fmtTime(run.forecast_ts)} ET</b></>}
      </p>
      {replayPending && selDate && (
        <p className={replay.error ? "stale" : "meta"} role="status">
          {replay.error
            ? <>The award forecast for {fmtDate(selDate, { month: "long", day: "numeric" })} could not be loaded. Showing {shownDate ? fmtDate(shownDate, { month: "long", day: "numeric" }) : "the latest forecast"} instead.</>
            : <>Loading the award forecast for {fmtDate(selDate, { month: "long", day: "numeric" })}…</>}
        </p>
      )}
      {playerWarning && !shownDate && (
        <p className="stale">The latest update could not refresh all player data. These predictions are from the time shown above.</p>
      )}

      <div className="award-strip only-sm-flex" role="tablist" aria-label="Award">
        {views.map((v) => <button key={v.key} role="tab" aria-selected={view.key === v.key} onClick={() => pickView(v.key)}>{v.tab}</button>)}
      </div>
      <div className="award-nav" role="tablist" aria-label="Award">
        {healthy && (
          <div className="award-group injury-group">
            <span className="lbl">Injury risk</span>
            <div className="seg" role="group" aria-label="Injury risk">
              {([[true, "Included"], [false, "Ignored"]] as const).map(([v, l]) => (
                <button key={l} type="button" aria-pressed={injuries === v} onClick={() => { setInjuries(v); track("Injury risk toggled", { included: v }); }}>{l}</button>
              ))}
            </div>
          </div>
        )}
        <div className="award-group">
          <span className="lbl">Award</span>
          <div className="seg">
            {views.map((v) => <button key={v.key} role="tab" aria-selected={view.key === v.key} onClick={() => pickView(v.key)}>{v.tab}</button>)}
          </div>
        </div>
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

      {dates.length > 0 && (
        <div className="controls award-dates" role="toolbar" aria-label="Forecast date controls">
          <DateControls dates={dates} liveDate={liveDate} selDate={selDate} onDate={setDate} compare={compare} onCompare={setCompare} />
        </div>
      )}

      <h2 className="award-title">{view.title}{metas.some(({ meta }) => meta.confidence === "low") && <span className="low-conf" title="Backtest edge over the simple rule is small">Low confidence</span>}</h2>
      <p className="note" style={{ margin: "0 0 10px", maxWidth: 760 }}>
        {metas.map(({ key }) => DEK[key]).join(" ")}
        {metas.some(({ meta }) => meta.rules.includes("g65")) && <> <span className="only-lg" title="65 games of 20+ minutes; two games of 15–20 minutes also count.">Reach 65 = chance of playing the 65 games needed to be eligible.</span></>}
        {healthy && (injuries
          ? <> <span title="Drawn from how much similar players went on to play after this date in past seasons. Injury history from earlier years is never held against a player.">Includes future injury risk, judged on this season only.</span></>
          : <> <b>Injury risk ignored:</b> everyone plays out the season, minus games already ruled out.</>)}
      </p>
      <AwardMatrix view={view} awards={awards} byId={byId} healthy={ignoring ? healthy : null} run={run} replayDate={shownDate}
        prev={ignoring ? null : prev} compareLabel={compareLabel} />
      <p className="note" style={{ marginTop: 8 }}>
        Shading = probability, as on the team forecast.
        {cmpSnap && (ignoring
          ? <> Change arrows are off while injury risk is ignored.</>
          : <> ▲▼ = change in percentage points since {fmtDate(refDate!, { month: "long", day: "numeric" })} (shade still shows the current chance; changes within simulation noise are left out).</>)} Impact: points per 100 possessions better than an average player, from box scores adjusted to team results. WAR: wins above a replacement-level player.
      </p>

      {history.data && history.data.dates.length > 2 && metas.filter(({ key }) => history.data!.awards[key]).map(({ key, meta }) => (
        <section key={key}>
          <h2 className="section">How the {meta.short} race has moved</h2>
          <p className="section-dek">{meta.kind === "single"
            ? `Share of ${meta.short} chances, rebuilt day by day from the results known at the time. The bands add up to 100%.`
            : meta.kind === "select" ? `Chance to make the ${meta.label} roster, day by day, for the leading candidates.`
            : `Chance to make an ${meta.label} team, day by day, for the leading candidates.`}</p>
          {meta.kind === "single"
            ? <StackedRace dates={history.data!.dates} series={history.data!.awards[key]} order={meta.ids} label={meta.short} />
            : <TeamLines dates={history.data!.dates} series={history.data!.awards[key]} order={meta.ids} byId={byId} label={meta.label} />}
        </section>
      ))}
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

/** The table to compare against: its rows, everyone else's odds, and how many simulations it ran. */
type Prev = { rows: Map<string, SnapshotRow>; odds: Record<string, Partial<AwardOdds>>; nSims: number };

type ProbCol = { key: string; label: string; group?: string; get: (p: PlayerRow) => number; kind: "prob" | "champ"; sm?: boolean; tip: string };

const odds = (src: AwardOdds, award: string, k: string): number => {
  const v = src[award];
  return typeof v === "number" ? v : ((v as TeamOdds | undefined)?.[k as keyof TeamOdds] ?? 0);
};

function AwardMatrix({ view, awards, byId, healthy, run, replayDate, prev, compareLabel }: {
  view: View; awards: Record<string, AwardMeta>; byId: Map<string, PlayerRow>; healthy: AwardsHealthy["players"] | null;
  run: PlayerRun; replayDate: string | null; prev: Prev | null; compareLabel: string;
}) {
  // With injury risk ignored, every number comes from the stays-healthy simulation.
  const src = (p: PlayerRow): AwardOdds => healthy?.[p.id]?.awards ?? p.awards;
  const single = view.single ? awards[view.single] : undefined;
  const team = view.team ? awards[view.team] : undefined;
  const g65 = !!(single?.rules.includes("g65") || team?.rules.includes("g65"));
  const stats = view.stats.map((k) => STAT[k]);

  // Probability columns, widest honor first and the headline award last (like Make playoffs … Win title).
  const cols: ProbCol[] = [];
  if (g65) cols.push({ key: "p65", label: "Reach 65", get: (p) => (healthy?.[p.id]?.p65 ?? p.p65) ?? (p.ineligible_65 ? 0 : 1), kind: "prob", sm: true,
    tip: "Chance to finish with the 65 qualifying games needed to be eligible" });
  if (team && view.team) {
    const t = view.team;
    const grp = team.kind === "teams" ? team.label : undefined;
    cols.push({ key: `${t}:any`, label: team.kind === "select" ? "Selected" : "Any team", group: grp, get: (p) => odds(src(p), t, "any"),
      kind: single ? "prob" : "champ", tip: team.kind === "select" ? `Chance to make the ${team.label} roster` : `Chance to make any ${team.label} team` });
    if (team.kind === "teams") {
      ["1st", "2nd", "3rd"].slice(0, team.teams).forEach((l, i) => cols.push({
        key: `${t}:team_${i + 1}`, label: l, group: grp, get: (p) => odds(src(p), t, `team_${i + 1}`), kind: "prob", sm: i > 0,
        tip: `Chance to make the ${team.label} ${l} team` }));
    }
  }
  if (single && view.single) {
    const s = view.single;
    cols.push({ key: s, label: single.short, get: (p) => odds(src(p), s, "win"), kind: "champ", tip: `Chance to win ${single.label}` });
  }
  const headline = cols[cols.length - 1];

  const rows = useMemo(() => {
    const ids = [...new Set([...(single?.ids ?? []), ...(team?.ids ?? [])])];
    return ids.map((id) => byId.get(id)).filter((p): p is PlayerRow => !!p);
  }, [single, team, byId]);

  type Sort = { key: string; dir: 1 | -1 };
  const [sort, setSort] = useState<Sort>({ key: headline.key, dir: -1 });
  useEffect(() => setSort({ key: headline.key, dir: -1 }), [view.key, headline.key]);
  const valueOf = (p: PlayerRow, key: string): number => {
    const c = cols.find((x) => x.key === key);
    if (c) return c.get(p);
    if (key === "games") return p.can_miss;
    const st = stats.find((x) => x.key === key);
    return st ? Number((p as unknown as Record<string, number>)[st.key] ?? 0) : 0;
  };
  // Ties (e.g. many players at 0%) fall back to the widest honor, then WAR.
  const sorted = [...rows].sort((a, b) => sort.dir * (valueOf(a, sort.key) - valueOf(b, sort.key))
    || headline.get(b) - headline.get(a) || (cols[g65 ? 1 : 0]?.get(b) ?? 0) - (cols[g65 ? 1 : 0]?.get(a) ?? 0) || b.war - a.war);

  const head = (key: string, label: React.ReactNode, cls = "", tip?: string) => (
    <th key={key} className={cls} aria-sort={sort.key === key ? (sort.dir === -1 ? "descending" : "ascending") : undefined} title={tip}>
      <button type="button" onClick={() => { setSort((s) => ({ key, dir: s.key === key ? (-s.dir as 1 | -1) : -1 })); track("Award table sorted", { column: key }); }}>
        {label}{sort.key === key && <span className="arrow">{sort.dir === -1 ? " ▼" : " ▲"}</span>}
      </button>
    </th>
  );
  // Phones show the first stat only when the odds leave room for it.
  const statCls = (i: number) => (i === 0 && cols.filter((c) => !c.sm).length <= 2 ? "" : "hide-sm");
  const groups = cols.reduce<{ label?: string; span: number; sm: boolean }[]>((acc, c) => {
    const last = acc[acc.length - 1];
    if (last && last.label === c.group && c.group) { last.span += 1; return acc; }
    acc.push({ label: c.group, span: 1, sm: !!c.sm });
    return acc;
  }, []);
  const anyGroup = cols.some((c) => c.group);

  const makeCard = () => {
    const top = sorted.slice(0, Math.min(sorted.length, Math.max(20, team?.spots ?? 0)));
    const lead = [...rows].sort((a, b) => headline.get(b) - headline.get(a))[0];
    const was = replayDate ? "was" : "is";
    const dek = !lead ? "" : single
      ? `${lead.name} ${was} the favorite, with a ${pct(headline.get(lead))} chance to win ${single.label}.`
      : `${lead.name} ${was} the likeliest pick, at ${pct(headline.get(lead))}${team?.kind === "select" ? ` to make the ${team.label} roster` : ""}.`;
    const when = [replayDate ? `Forecast as of ${fmtDate(replayDate, { month: "long", day: "numeric", year: "numeric" })}`
      : `Updated ${fmtDate(run.forecast_ts, { month: "short", day: "numeric" })}, ${fmtTime(run.forecast_ts)} ET`,
      `${run.n_sims.toLocaleString()} simulations of the rest of the season`, ...(healthy ? ["Injury risk ignored"] : [])].join("  ·  ");
    return renderAwardCard({
      title: `2026–27 ${view.title} predictions`, dek, when,
      statLabels: ["Games", "WAR"],
      oddsLabels: cols.map((c) => ({ label: c.label, champ: c.kind === "champ" })),
      rows: top.map((p) => ({
        name: p.name, team: p.team, color: p.team_color, flag: p.country_code ? `/flags/${p.country_code}.svg` : null,
        stats: [String(p.gp), p.war.toFixed(1)],
        odds: cols.map((c) => (g65 && p.ineligible_65 && c.key !== "p65" ? null : { p: c.get(p), champ: c.kind === "champ" })),
      })),
      note: "Shading = probability. <1% / >99% = fewer than 1 in 100 simulations either way. WAR = wins above replacement. Simulations: The Long Season.",
    });
  };

  return (
    <>
    <ShareButton deps={[rows, sort, view.key, healthy, run]} trackProps={{ award: view.key }} make={makeCard}
      name={`nba-awards-${view.key}-${replayDate ?? run.forecast_ts.slice(0, 10)}.png`} />
    <div className="matrix-wrap">
      <table className="matrix awards">
        <thead>
          {anyGroup && (
            <tr className="grp-row">
              <th className="team" /><th />
              {stats.map((c, i) => <th key={c.key} className={statCls(i)} />)}
              {groups.map((g, i) => <th key={i} colSpan={g.span} className={`grp${g.label ? " grp-line" : ""}`}>{g.label ?? ""}</th>)}
            </tr>
          )}
          <tr>
            <th className="team">Player</th>
            {head("games", "Games", "", g65 ? "Games played; how many more they can miss and stay eligible" : "Games played")}
            {stats.map((c, i) => head(c.key, c.label, statCls(i)))}
            {cols.map((c) => head(c.key, c.label, `${c.kind === "champ" ? "champ-h" : ""}${c.sm ? " hide-sm" : ""}`, c.tip))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((p) => {
            const inel = g65 && p.ineligible_65;
            return (
              <tr key={p.id} className="team-row">
                <td className="team"><PlayerCell p={p} /></td>
                <td className="rec"><Games p={p} g65={g65} /></td>
                {stats.map((c, i) => <td key={c.key} className={statCls(i)}>{c.fmt(p)}</td>)}
                {cols.map((c) => {
                  const x = c.get(p);
                  const { bg, fg } = cellColor(x, c.kind);
                  const dash = inel && c.key !== "p65";
                  const before = prevValue(prev, p, c);
                  // Only arrows for changes beyond simulation noise (the two tables may use different sim counts).
                  const se = before !== undefined && prev ? Math.sqrt((x * (1 - x)) / run.n_sims + (before * (1 - before)) / prev.nSims) : 0;
                  const d = before !== undefined && Math.abs(x - before) > 2 * se ? delta(x - before) : null;
                  return <td key={c.key} className={`cell${c.kind === "champ" ? " champ" : ""}${c.sm ? " hide-sm" : ""}${fg !== INK ? " on-dark" : ""}`}
                    style={dash ? undefined : { background: bg, color: fg }}
                    title={`${p.name}: ${c.tip.toLowerCase()}${before !== undefined ? ` · ${compareLabel}: ${pct(before)}` : ""}`}>
                    {dash ? "—" : d && x > 0 && x < 1 ? <span className={d.dir > 0 ? "up" : d.dir < 0 ? "down" : "flat"}>{d.text}</span> : pct(x)}</td>;
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
    </>
  );
}

/** A column's value in the earlier table. Players outside that day's table had under-the-radar odds (missing = 0);
 *  their games-to-65 chance wasn't stored, so that column gets no arrow. */
function prevValue(prev: Prev | null, p: PlayerRow, c: ProbCol): number | undefined {
  if (!prev) return undefined;
  const row = prev.rows.get(p.id);
  if (row) return c.get(row as PlayerRow);
  if (c.key === "p65") return undefined;
  return c.get({ ...p, awards: (prev.odds[p.id] ?? {}) as AwardOdds });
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
