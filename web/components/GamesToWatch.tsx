"use client";
import { fmtDate, fmtTime, pctLong } from "@/lib/format";
import type { Snapshot } from "@/lib/types";

/** Upcoming games ranked by how much their result moves playoff odds league-wide,
 *  computed by conditioning the simulations on each outcome. */
export default function GamesToWatch({ snap }: { snap: Snapshot }) {
  const meta = new Map(snap.teams.map((t) => [t.abbr, t]));
  const games = [...snap.upcoming].sort((a, b) => b.importance - a.importance).slice(0, 9);
  if (!games.length) return <p className="note">No upcoming games in this snapshot.</p>;
  return (
    <div className="games">
      {games.map((g) => {
        const h = meta.get(g.home)!, a = meta.get(g.away)!;
        return (
          <div className="game" key={g.game_id}>
            <div className="top">
              <span>{fmtDate(g.date, { weekday: "short", month: "short", day: "numeric" })} · {fmtTime(g.start_utc)} ET</span>
              <span>Importance {(g.importance * 100).toFixed(0)}</span>
            </div>
            <div className="match">{a.name} at {h.name}</div>
            <div style={{ display: "flex", height: 6, margin: "0 0 8px" }} role="img" aria-label={`${h.name} win probability ${pctLong(g.p_home)}`}>
              <span style={{ width: `${(1 - g.p_home) * 100}%`, background: a.color }} />
              <span style={{ width: `${g.p_home * 100}%`, background: h.color, opacity: 0.85 }} />
            </div>
            <div className="swing">
              <span className="h" /> <span className="h">Playoff odds if win</span><span className="h">if loss</span>
              <b>{a.abbr}</b><span>{pctLong(g.away_po_if_win)} <span className="note">({pctLong(1 - g.p_home)} to win)</span></span><span>{pctLong(g.away_po_if_loss)}</span>
              <b>{h.abbr}</b><span>{pctLong(g.home_po_if_win)} <span className="note">({pctLong(g.p_home)} to win)</span></span><span>{pctLong(g.home_po_if_loss)}</span>
            </div>
            {g.note && <div className="note" style={{ marginTop: 6 }}>{g.note}</div>}
          </div>
        );
      })}
    </div>
  );
}
