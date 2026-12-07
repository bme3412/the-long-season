"use client";
import { cellColor } from "@/lib/color";
import { pctLong } from "@/lib/format";
import type { Snapshot } from "@/lib/types";

/** 15x15 heatmap: rows = teams ordered by expected seed, columns = seed. */
export default function SeedMatrix({ snap, conf }: { snap: Snapshot; conf: "E" | "W" }) {
  const teams = snap.teams.filter((t) => t.conf === conf)
    .map((t) => ({ t, exp: t.seed_probs.reduce((s, p, i) => s + p * (i + 1), 0) }))
    .sort((a, b) => a.exp - b.exp);
  return (
    <div>
      <h3 className="label" style={{ fontSize: 13, textTransform: "uppercase", letterSpacing: ".08em", margin: "0 0 6px" }}>
        {conf === "E" ? "Eastern" : "Western"} Conference
      </h3>
      <div className="seeds-wrap"><table className="seeds">
        <thead>
          <tr><th /> {Array.from({ length: 15 }, (_, i) => <th key={i} className={i >= 10 ? "lg-col" : ""}>{i + 1}</th>)}
            <th className="sm-col">Out</th><th className="lg-col" style={{ textAlign: "right" }}>Avg.</th></tr>
        </thead>
        <tbody>
          {teams.map(({ t, exp }) => (
            <tr key={t.abbr}>
              <td className="tm"><span className="tm-name">{t.name}</span><span className="tm-abbr">{t.abbr}</span></td>
              {t.seed_probs.map((p, i) => {
                const { bg, fg } = cellColor(p);
                return (
                  <td key={i} className={`${i === 6 || i === 10 ? "cut" : ""}${i >= 10 ? " lg-col" : ""}`} style={{ background: bg, color: fg }} title={`${t.name}, seed ${i + 1}: ${pctLong(p)}`}>
                    {p >= 0.01 ? Math.round(p * 100) : p > 0 ? "·" : ""}
                  </td>
                );
              })}
              {(() => {
                // Phones fold seeds 11–15 (no postseason) into one column.
                const out = t.seed_probs.slice(10).reduce((a, b) => a + b, 0);
                const { bg, fg } = cellColor(out);
                return <td className="sm-col cut" style={{ background: bg, color: fg }} title={`${t.name}, seed 11–15: ${pctLong(out)}`}>
                  {out >= 0.01 ? Math.round(out * 100) : out > 0 ? "·" : ""}</td>;
              })()}
              <td className="lg-col" style={{ textAlign: "right", paddingLeft: 6, color: "var(--ink-2)" }}>{exp.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <p className="note" style={{ marginTop: 6 }}>Heavy rules after seeds 6 and 10: top six go straight to the playoffs; 7–10 enter the play-in.<span className="only-sm"> Out = seeds 11–15.</span> “·” = under 1%.</p>
    </div>
  );
}
