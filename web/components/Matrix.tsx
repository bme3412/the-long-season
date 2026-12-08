"use client";
import { track } from "@/lib/track";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { cellColor } from "@/lib/color";
import { delta, pct, pctLong } from "@/lib/format";
import type { History, Injuries, Snapshot, Team } from "@/lib/types";
import TeamDetail from "./TeamDetail";
import { renderShareCard, shareFile, shareOrCopy, usesShareSheet } from "@/lib/shareImage";

type ProbKey = "p_top6" | "p_playoffs" | "p_r2" | "p_cf" | "p_finals" | "p_champ";
type SortKey = "name" | "record" | "rating" | "proj_w" | ProbKey;

const PROB_COLS: { key: ProbKey; label: string; long: string; hideSm?: boolean; hideXs?: boolean }[] = [
  { key: "p_top6", label: "Top 6", long: "finish in the top six (avoid the play-in)", hideSm: true },
  { key: "p_playoffs", label: "Make playoffs", long: "make the playoffs (including via the play-in)" },
  { key: "p_r2", label: "2nd round", long: "reach the second round", hideSm: true },
  { key: "p_cf", label: "Conf. finals", long: "reach the conference finals", hideSm: true },
  { key: "p_finals", label: "Finals", long: "reach the NBA Finals", hideXs: true },
  { key: "p_champ", label: "Win title", long: "win the championship" },
];

export type Tip = { x: number; y: number; html: React.ReactNode } | null;

export default function Matrix({
  snap, compare, compareLabel, history, injuries, conf, onTip,
}: {
  snap: Snapshot; compare: Snapshot | null; compareLabel: string; history: History | null; injuries: Injuries | null;
  conf: "all" | "E" | "W"; onTip: (t: Tip) => void;
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "p_champ", dir: -1 });
  const [open, setOpen] = useState<string | null>(null);
  const prev = useMemo(() => new Map(compare?.teams.map((t) => [t.abbr, t]) ?? []), [compare]);
  const isElo = snap.run.model === "elo";
  const nSims = snap.run.n_sims;

  const rows = useMemo(() => {
    const val = (t: Team): number | string => {
      switch (sort.key) {
        case "name": return t.location;
        case "record": return t.w / Math.max(1, t.w + t.l) + t.w * 1e-4;
        case "rating": return t.rating;
        default: return t[sort.key];
      }
    };
    const list = snap.teams.filter((t) => conf === "all" || t.conf === conf);
    return [...list].sort((a, b) => {
      const va = val(a), vb = val(b);
      const c = typeof va === "string" ? va.localeCompare(vb as string) : (va as number) - (vb as number);
      return c * sort.dir || b.p_champ - a.p_champ;
    });
  }, [snap, conf, sort]);

  const maxW = 82;
  const header = (key: SortKey, label: React.ReactNode, cls = "", title?: string) => {
    const active = sort.key === key;
    return (
      <th key={key} className={cls} aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : undefined} title={title}>
        <button onClick={() => setSort({ key, dir: active ? (-sort.dir as 1 | -1) : key === "name" ? 1 : -1 })}>
          {label}{active && <span className="arrow">{sort.dir === 1 ? "▲" : "▼"}</span>}
        </button>
      </th>
    );
  };

  const cellTip = (e: React.MouseEvent, t: Team, c: (typeof PROB_COLS)[number]) => {
    const p = t[c.key];
    const before = prev.get(t.abbr)?.[c.key];
    const se = Math.sqrt((p * (1 - p)) / nSims) * 100;
    onTip({
      x: e.clientX, y: e.clientY,
      html: (
        <>
          <b>{t.location} {t.name}</b>: projected <b>{pctLong(p)}</b> chance to {c.long}, based on {nSims.toLocaleString()} simulations
          {p > 0 && p < 1 && <span className="muted"> (simulation error ±{se < 0.1 ? "<0.1" : se.toFixed(1)} pts)</span>}.
          {before !== undefined && (
            <div className="muted" style={{ marginTop: 4 }}>{compareLabel}: {pctLong(before)}</div>
          )}
        </>
      ),
    });
  };

  type ShareState = "idle" | "busy" | "ready" | "copied" | "shared" | "canceled" | "downloaded" | "error";
  const [shareState, setShareState] = useState<ShareState>("idle");
  const rendered = useRef<{ blob: Blob; name: string } | null>(null);
  // A rendered image belongs to the table as it was: drop it when the table changes.
  useEffect(() => { rendered.current = null; setShareState((s) => (s === "ready" ? "idle" : s)); }, [snap, rows, conf]);
  const finish = (res: ShareState) => {
    setShareState(res);
    track("Copy image result", { result: res });
    setTimeout(() => setShareState("idle"), 2400);
  };
  const onShare = async () => {
    if (rendered.current) {             // second tap on a phone: open the share sheet straight from the tap
      const { blob, name } = rendered.current;
      rendered.current = null;
      finish(await shareFile(blob, name));
      return;
    }
    track("Copy image", { conference: conf });
    setShareState("busy");
    const replayDate = snap.run.replay ? snap.run.as_of : null;
    const name = `nba-forecast-${replayDate ?? snap.run.last_completed_date}${conf === "all" ? "" : "-" + conf.toLowerCase()}.png`;
    const make = () => renderShareCard({ snap, rows, conf, replayDate });
    try {
      if (usesShareSheet()) {
        rendered.current = { blob: await make(), name };
        setShareState("ready");
        return;
      }
      finish(await shareOrCopy(make, name));
    } catch { finish("error"); }
  };
  const shareLabel = { idle: "Copy image", busy: "Rendering…", ready: "Tap to share", copied: "Copied — paste it anywhere", shared: "Shared", canceled: "Copy image", downloaded: "Image downloaded", error: "Couldn’t create image" }[shareState];

  // Divider after the 6th / 10th row when showing one conference sorted by default
  const showCuts = conf !== "all" && sort.dir === -1 && ["proj_w", "p_top6", "p_playoffs", "record"].includes(sort.key);

  return (
    <>
    <div className="matrix-tools">
      <button className="share-btn" onClick={onShare} disabled={shareState === "busy"} aria-live="polite"
        title="Copy the table as an image, ready to paste into a post">
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden><rect x="5" y="5" width="9" height="9" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M11 5V3.5A1.5 1.5 0 0 0 9.5 2h-6A1.5 1.5 0 0 0 2 3.5v6A1.5 1.5 0 0 0 3.5 11H5" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
        {shareLabel}
      </button>
    </div>
    <div className="matrix-wrap">
      <table className="matrix">
        <thead>
          <tr className="grp-row">
            <th className="team" />
            <th colSpan={2} className="hide-sm" />
            <th colSpan={2} className="grp hide-sm">Projected</th>
            <th className="hide-sm" style={{ borderBottom: 0 }} />
            <th colSpan={6} className="grp">Chance to …</th>
          </tr>
          <tr>
            {header("name", "Team", "team")}
            {header("record", "Record")}
            {header("rating", isElo ? "Elo" : "Rating", "hide-sm", isElo ? "Elo rating" : "Points per game better than an average team on a neutral floor")}
            {header("proj_w", <><span className="only-lg">Record</span><span className="only-sm">Proj.</span></>, "sep", "Projected final record")}
            <th className="hide-sm" style={{ textAlign: "left", minWidth: 150 }}>
              <span>Win range</span>
              <svg width="148" height="12" style={{ display: "block", marginTop: 3, overflow: "visible" }} aria-hidden>
                {[0, 20, 41, 61, 82].map((w) => (
                  <text key={w} x={(w / maxW) * 136 + 2} y="10" fontSize="9" fill="#8C887F" textAnchor="middle">{w}</text>
                ))}
              </svg>
            </th>
            <th className="hide-sm" />
            {PROB_COLS.map((c) => header(c.key, c.key === "p_playoffs" ? <><span className="only-lg">Make playoffs</span><span className="only-sm">Playoffs</span></> : c.key === "p_champ" ? <><span className="only-lg">Win title</span><span className="only-sm">Title</span></> : c.label, (c.hideSm ? "hide-sm " : "") + (c.hideXs ? "hide-xs " : "") + (c.key === "p_champ" ? "champ-h" : ""), `Chance to ${c.long}`))}
          </tr>
        </thead>
        <tbody>
          {rows.map((t, i) => {
            const isOpen = open === t.abbr;
            const lo = t.win_p10, hi = t.win_p90;
            const sx = (w: number) => (w / maxW) * 136 + 2;
            const cut = showCuts && (i === 5 || i === 9);
            return (
              <Fragment key={t.abbr}>
                <tr
                  className={`team-row${isOpen ? " open" : ""}${cut ? " divider" : ""}`}
                  onClick={() => { if (!isOpen) track("Team expanded", { team: t.abbr }); setOpen(isOpen ? null : t.abbr); }}
                >
                  <td className="team">
                    {/* A real button so the row opens from the keyboard; its click bubbles to the row handler. */}
                    <button type="button" className="team-cell" aria-expanded={isOpen}>
                      <span className="tick" style={{ background: t.color }} />
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={t.logo} alt="" loading="lazy" />
                      <span>
                        <span className="nm"><span className="loc">{t.location} </span>{t.name}</span>{" "}
                        {conf === "all" && <span className="cf">{t.conf}</span>}
                      </span>
                      <span className="chev" aria-hidden>▶</span>
                    </button>
                  </td>
                  <td className="rec">{t.w}–{t.l}</td>
                  <td className="rating hide-sm">{isElo ? Math.round(t.rating) : (t.rating > 0 ? "+" : "") + t.rating.toFixed(1)}</td>
                  <td className="proj sep">{Math.round(t.proj_w)}–{82 - Math.round(t.proj_w)}</td>
                  <td className="hide-sm" style={{ textAlign: "left" }}
                    onMouseMove={(e) => onTip({ x: e.clientX, y: e.clientY, html: (
                      <><b>{t.name}</b>: projected to finish with <b>{lo}–{hi}</b> wins in 80% of simulations (median {t.win_p50}); 95% between {t.win_p025} and {t.win_p975}.</>
                    ) })}
                    onMouseLeave={() => onTip(null)}>
                    <svg className="range" width="140" height="16" aria-label={`80% range ${lo} to ${hi} wins`}>
                      <line x1={sx(41)} x2={sx(41)} y1="1" y2="15" stroke="#E4DFD5" />
                      <line x1={sx(t.win_p025)} x2={sx(t.win_p975)} y1="8" y2="8" stroke="#C9C3B8" strokeWidth="1" />
                      <rect x={sx(lo)} y="4" width={Math.max(2, sx(hi) - sx(lo))} height="8" fill="#B8CCD9" />
                      <line x1={sx(t.w)} x2={sx(t.w)} y1="2" y2="14" stroke="#8C887F" strokeWidth="1" strokeDasharray="2 1.5" />
                      <circle cx={sx(t.proj_w)} cy="8" r="3" fill="#163F5E" />
                    </svg>
                  </td>
                  <td className="hide-sm" style={{ width: 4, padding: 0 }} />
                  {PROB_COLS.map((c) => {
                    const p = t[c.key];
                    const { bg, fg } = cellColor(p, c.key === "p_champ" ? "champ" : "prob");
                    const before = prev.get(t.abbr)?.[c.key];
                    const d = before !== undefined ? delta(p - before) : null;
                    return (
                      <td key={c.key}
                        className={`cell${c.key === "p_champ" ? " champ" : ""}${c.hideSm ? " hide-sm" : ""}${c.hideXs ? " hide-xs" : ""}${fg !== "#191817" ? " on-dark" : ""}`}
                        style={{ background: bg, color: fg }}
                        onMouseMove={(e) => cellTip(e, t, c)} onMouseLeave={() => onTip(null)}>
                        {d && p > 0 && p < 1 ? <span className={d.dir > 0 ? "up" : d.dir < 0 ? "down" : "flat"}>{d.text}</span> : pct(p)}
                      </td>
                    );
                  })}
                </tr>
                {isOpen && (
                  <tr className="detail-row">
                    <td colSpan={12}>
                      <TeamDetail team={t} snap={snap} history={history} injuries={injuries} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
    </>
  );
}
