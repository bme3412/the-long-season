"use client";
import { track } from "@/lib/track";
import { useMemo, useState } from "react";
import { cellColor } from "@/lib/color";
import { useJSON } from "@/lib/data";
import { addDays, fmtDate, fmtTime } from "@/lib/format";
import { MODEL_LABEL, type History, type Injuries, type ModelKey, type Snapshot, type Status } from "@/lib/types";
import ChampionshipRace from "./ChampionshipRace";
import GamesToWatch from "./GamesToWatch";
import Matrix, { type Tip } from "./Matrix";
import SeedMatrix from "./SeedMatrix";

type Compare = "none" | "1" | "7" | "30" | "open";
const COMPARE_LABEL: Record<Compare, string> = { none: "Off", "1": "1 day", "7": "7 days", "30": "30 days", open: "Opening night" };

export default function Forecast() {
  const [model, setModel] = useState<ModelKey>("blend");
  const [conf, setConf] = useState<"all" | "E" | "W">("all");
  const [date, setDate] = useState<string | null>(null); // null = latest
  const [compare, setCompare] = useState<Compare>("none");
  const [tip, setTip] = useState<Tip>(null);

  const status = useJSON<Status>("status.json");
  const latest = useJSON<Snapshot>(`latest-${model}.json`);
  const history = useJSON<History>(`history-${model}.json`);
  const injuries = useJSON<Injuries>("injuries.json");
  const dates = status.data?.models[model]?.snapshots ?? [];
  const liveDate = latest.data ? addDays(latest.data.run.last_completed_date, 1) : null;
  const timeline = useMemo(() => (liveDate ? [...dates.filter((d) => d < liveDate), liveDate] : dates), [dates, liveDate]);
  const selDate = date && date !== liveDate ? date : null;
  const replay = useJSON<Snapshot>(selDate ? `snapshots/${model}/${selDate}.json` : null);
  // The replay on screen: the requested date once it has loaded, else the previously shown one while
  // the next loads. With nothing loaded yet (or a failed fetch) the live forecast stays up, labelled as such.
  const shownDate = selDate && replay.data ? replay.data.run.as_of : null;
  const snap = shownDate ? replay.data : latest.data;
  const replayPending = selDate !== null && shownDate !== selDate;

  const refDate = useMemo(() => {
    if (compare === "none" || !liveDate) return null;
    const base = selDate ?? liveDate;
    const target = compare === "open" ? dates[0] : addDays(base, -Number(compare));
    const cands = dates.filter((d) => d <= target);
    return cands.length ? cands[cands.length - 1] : dates[0] ?? null;
  }, [compare, selDate, liveDate, dates]);
  const cmp = useJSON<Snapshot>(refDate ? `snapshots/${model}/${refDate}.json` : null);
  const cmpSnap = compare !== "none" && cmp.data?.run.as_of === refDate ? cmp.data : null;

  if (latest.error) return <main className="page"><p className="stale">Forecast data could not be loaded ({latest.error}).</p></main>;
  if (!snap || !latest.data) return <main className="page"><p className="meta" style={{ marginTop: 40 }}>Loading forecast…</p></main>;

  const r = snap.run;
  const ranked = [...snap.teams].sort((a, b) => b.p_champ - a.p_champ);
  const [a, b, c] = ranked;
  const ageH = (Date.now() - new Date(latest.data.run.forecast_ts).getTime()) / 36e5;
  const err = status.data?.last_error;
  const tIdx = timeline.indexOf(selDate ?? liveDate ?? "");

  return (
    <main className="page" onMouseLeave={() => setTip(null)}>
      <h1 className="hed">2026–27 NBA predictions</h1>
      <p className="dek">
        {shownDate ? <>As of the morning of {fmtDate(shownDate, { month: "long", day: "numeric" })}, the </> : <>The </>}
        {a.location} {a.name} {shownDate ? "were" : "are"} the projected favorites, with a <b>{Math.round(a.p_champ * 100)} percent</b> chance to win the title,
        ahead of the {b.location} {b.name} ({Math.round(b.p_champ * 100)} percent) and {c.location} {c.name} ({Math.round(c.p_champ * 100)} percent).
        Every team&rsquo;s odds below are projections, based on simulating the rest of the season {r.n_sims.toLocaleString()} times.
      </p>
      <p className="meta">
        {shownDate ? <span className="replay-flag">Replay</span> : null}
        {shownDate
          ? <>Forecast reconstructed with results through <b>{fmtDate(addDays(shownDate, -1), { month: "long", day: "numeric" })}</b> only</>
          : <>Updated <b>{fmtDate(r.forecast_ts, { month: "short", day: "numeric" })}, {fmtTime(r.forecast_ts)} ET</b> · results through <b>{fmtDate(r.last_completed_date, { month: "short", day: "numeric" })}</b></>}
        {" "}· {r.completed_games} of {r.completed_games + r.remaining_games + r.unresolved_slots.length} games played · {r.n_sims.toLocaleString()} simulations · {MODEL_LABEL[model]} model
      </p>
      {replayPending && selDate && (
        <p className={replay.error ? "stale" : "meta"} role="status">
          {replay.error
            ? <>The forecast for {fmtDate(selDate, { month: "long", day: "numeric" })} could not be loaded. Showing {shownDate ? <>{fmtDate(shownDate, { month: "long", day: "numeric" })}</> : "the latest forecast"} instead.</>
            : <>Loading the forecast for {fmtDate(selDate, { month: "long", day: "numeric" })}…</>}
        </p>
      )}
      {(err || ageH > 36) && !shownDate && (
        <p className="stale">
          {err ? <>The latest update failed during <b>{err.stage}</b> ({fmtDate(err.at)}, {fmtTime(err.at)} ET). </> : null}
          Showing the last valid forecast, from {fmtDate(latest.data.run.forecast_ts, { month: "long", day: "numeric" })} at {fmtTime(latest.data.run.forecast_ts)} ET.
        </p>
      )}

      <div className="controls" role="toolbar" aria-label="Forecast controls">
        <div className="ctl seg">
          <span className="lbl">Conference</span>
          {(["all", "E", "W"] as const).map((k) => (
            <button key={k} aria-pressed={conf === k} onClick={() => { setConf(k); track("Conference filtered", { conference: k }); }}>{k === "all" ? "All" : k === "E" ? "East" : "West"}</button>
          ))}
        </div>
        <div className="ctl seg">
          <span className="lbl">Model</span>
          {(["blend", "elo"] as const).map((k) => (
            <button key={k} aria-pressed={model === k} onClick={() => { setModel(k); track("Model switched", { model: k }); }}>{MODEL_LABEL[k]}</button>
          ))}
        </div>
        <div className="ctl">
          <span className="lbl">Change since</span>
          <select className="date-select" value={compare} onChange={(e) => { setCompare(e.target.value as Compare); track("Comparison set", { since: e.target.value }); }} aria-label="Compare with an earlier forecast">
            {(Object.keys(COMPARE_LABEL) as Compare[]).map((k) => <option key={k} value={k}>{COMPARE_LABEL[k]}</option>)}
          </select>
        </div>
        <div className="ctl scrub">
          <span className="lbl">Forecast date</span>
          <input type="range" min={0} max={Math.max(0, timeline.length - 1)} value={tIdx < 0 ? timeline.length - 1 : tIdx}
            onChange={(e) => { const d = timeline[Number(e.target.value)]; setDate(d === liveDate ? null : d); track("Forecast date changed", { via: "slider" }); }}
            aria-label="Scrub through forecast history" />
          <select className="date-select" value={selDate ?? "latest"} onChange={(e) => { setDate(e.target.value === "latest" ? null : e.target.value); track("Forecast date changed", { via: "menu" }); }} aria-label="Forecast date">
            <option value="latest">Latest{liveDate ? ` · ${fmtDate(liveDate, { month: "short", day: "numeric" })}` : ""}</option>
            {d3group([...dates].filter((d) => !liveDate || d < liveDate).reverse()).map(([month, ds]) => (
              <optgroup key={month} label={month}>
                {ds.map((d) => <option key={d} value={d}>{fmtDate(d, { weekday: "short", month: "short", day: "numeric" })}</option>)}
              </optgroup>
            ))}
          </select>
        </div>
      </div>

      <Matrix snap={snap} compare={cmpSnap} compareLabel={refDate ? `Forecast on ${fmtDate(refDate, { month: "long", day: "numeric" })}` : ""}
        history={history.data} injuries={injuries.data} conf={conf} onTip={setTip} />

      <div className="legend">
        <span>Chance
          <span className="ramp">{[0.01, 0.1, 0.3, 0.6, 0.95].map((p) => <span key={p} style={{ background: cellColor(p).bg }} />)}</span>
          title <span className="ramp">{[0.01, 0.1, 0.3, 0.6, 0.95].map((p) => <span key={p} style={{ background: cellColor(p, "champ").bg }} />)}</span>
        </span>
        <span>&lt;1% / &gt;99% = under 1 in 100 simulations · ▲▼ = change in percentage points</span>
        {cmpSnap && <span>Arrows: change in percentage points since {fmtDate(refDate!)} (cell shade still shows today&rsquo;s chance)</span>}
        <span>Win range: ● projected · bar = middle 80% · line = 95% · dashed = current wins</span>
        <span>Click any team for its full outlook.</span>
      </div>

      {history.data && (
        <section>
          <h2 className="section">How the season has moved</h2>
          <p className="section-dek">Every forecast since opening night, rebuilt day by day using only the results known at the time.</p>
          <ChampionshipRace history={history.data} snap={latest.data} selectedDate={selDate} />
        </section>
      )}

      <section>
        <h2 className="section">Where every team will finish</h2>
        <p className="section-dek">Chance of landing each conference seed, after official NBA tiebreakers are applied in every simulation.</p>
        <div className="two-col">
          <SeedMatrix snap={snap} conf="E" />
          <SeedMatrix snap={snap} conf="W" />
        </div>
      </section>

      <section>
        <h2 className="section">The games that matter most</h2>
        <p className="section-dek">
          Upcoming games ranked by how much their result moves playoff odds across the league. We find this by splitting our simulations on who won.
        </p>
        <GamesToWatch snap={snap} />
      </section>

      <section className="rule-top" style={{ marginTop: 48, paddingTop: 16 }}>
        <p className="meta">
          How this works: two models (an Elo rating and an opponent-adjusted strength model), each backtested on eleven seasons. Unknowns are
          simulated, including how good each team really is. <a href="/methodology/">Read the methodology →</a>
        </p>
      </section>

      {tip && (
        <div className="tip" style={{ left: Math.min(tip.x + 14, (typeof window !== "undefined" ? window.innerWidth : 1200) - 300), top: tip.y + 16 }}>{tip.html}</div>
      )}
    </main>
  );
}

/** Group ISO dates (already ordered) by month label, preserving order. */
function d3group(ds: string[]): [string, string[]][] {
  const out: [string, string[]][] = [];
  for (const d of ds) {
    const m = fmtDate(d, { month: "long", year: "numeric" });
    if (!out.length || out[out.length - 1][0] !== m) out.push([m, []]);
    out[out.length - 1][1].push(d);
  }
  return out;
}
