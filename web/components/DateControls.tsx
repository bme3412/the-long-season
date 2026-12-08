"use client";
import { track } from "@/lib/track";
import { addDays, fmtDate } from "@/lib/format";

export type Compare = "none" | "1" | "7" | "30" | "open";
const COMPARE_LABEL: Record<Compare, string> = { none: "Off", "1": "1 day", "7": "7 days", "30": "30 days", open: "Opening night" };

/** The earlier snapshot to compare against: the newest one on or before `compare` days before `base`. */
export function compareDate(compare: Compare, base: string | null, dates: string[]): string | null {
  if (compare === "none" || !base) return null;
  const target = compare === "open" ? dates[0] : addDays(base, -Number(compare));
  const cands = dates.filter((d) => d <= target);
  const ref = cands.length ? cands[cands.length - 1] : dates[0] ?? null;
  return ref !== null && ref < base ? ref : null;   // nothing earlier to compare with: no arrows, not a table against itself
}

/** "Change since" and "Forecast date" controls, shared by the team and award forecasts.
 *  `dates` are the stored snapshots; `liveDate` is the latest forecast's morning; `selDate` null = latest. */
export default function DateControls({ dates, liveDate, selDate, onDate, compare, onCompare }: {
  dates: string[]; liveDate: string | null; selDate: string | null; onDate: (d: string | null) => void;
  compare: Compare; onCompare: (c: Compare) => void;
}) {
  const timeline = liveDate ? [...dates.filter((d) => d < liveDate), liveDate] : dates;
  const tIdx = timeline.indexOf(selDate ?? liveDate ?? "");
  return (
    <>
      <div className="ctl">
        <span className="lbl">Change since</span>
        <select className="date-select" value={compare} onChange={(e) => { onCompare(e.target.value as Compare); track("Comparison set", { since: e.target.value }); }} aria-label="Compare with an earlier forecast">
          {(Object.keys(COMPARE_LABEL) as Compare[]).map((k) => <option key={k} value={k}>{COMPARE_LABEL[k]}</option>)}
        </select>
      </div>
      <div className="ctl scrub">
        <span className="lbl">Forecast date</span>
        <input type="range" min={0} max={Math.max(0, timeline.length - 1)} value={tIdx < 0 ? timeline.length - 1 : tIdx}
          onChange={(e) => { const d = timeline[Number(e.target.value)]; onDate(d === liveDate ? null : d); track("Forecast date changed", { via: "slider" }); }}
          aria-label="Scrub through forecast history" />
        <select className="date-select" value={selDate ?? "latest"} onChange={(e) => { onDate(e.target.value === "latest" ? null : e.target.value); track("Forecast date changed", { via: "menu" }); }} aria-label="Forecast date">
          <option value="latest">Latest{liveDate ? ` · ${fmtDate(liveDate, { month: "short", day: "numeric" })}` : ""}</option>
          {groupByMonth([...dates].filter((d) => !liveDate || d < liveDate).reverse()).map(([month, ds]) => (
            <optgroup key={month} label={month}>
              {ds.map((d) => <option key={d} value={d}>{fmtDate(d, { weekday: "short", month: "short", day: "numeric" })}</option>)}
            </optgroup>
          ))}
        </select>
      </div>
    </>
  );
}

/** Group ISO dates (already ordered) by month label, preserving order. */
function groupByMonth(ds: string[]): [string, string[]][] {
  const out: [string, string[]][] = [];
  for (const d of ds) {
    const m = fmtDate(d, { month: "long", year: "numeric" });
    if (!out.length || out[out.length - 1][0] !== m) out.push([m, []]);
    out[out.length - 1][1].push(d);
  }
  return out;
}
