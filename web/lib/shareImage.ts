"use client";
import { cellColor } from "./color";
import { fmtDate, fmtTime, pct } from "./format";
import { MODEL_LABEL, type Snapshot, type Team } from "./types";

/** Draws a fixed-layout share card (1200px wide, rendered at 2x) of the forecast table
 *  straight onto a canvas. Independent of screen size, so phone and desktop shares look the same. */

const PAPER = "#FAF8F3", INK = "#191817", INK2 = "#5B5853", INK3 = "#8C887F", RULE = "#E4DFD5";
const COLS: { key: keyof Team; label: string; champ?: boolean }[] = [
  { key: "p_top6", label: "Top 6" },
  { key: "p_playoffs", label: "Playoffs" },
  { key: "p_r2", label: "2nd round" },
  { key: "p_cf", label: "Conf. finals" },
  { key: "p_finals", label: "Finals" },
  { key: "p_champ", label: "Win title", champ: true },
];

export function fontVar(name: string, fallback: string) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v ? `${v}, ${fallback}` : fallback;
}

export function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
    setTimeout(() => resolve(null), 4000);
  });
}

export async function renderShareCard({ snap, rows, conf, replayDate }: {
  snap: Snapshot; rows: Team[]; conf: "all" | "E" | "W"; replayDate: string | null;
}): Promise<Blob> {
  await document.fonts.ready;
  const SERIF = fontVar("--serif", "Georgia, serif");
  const COND = fontVar("--cond", "'Arial Narrow', sans-serif");
  const r = snap.run;
  const logos = await Promise.all(rows.map((t) => loadImage(t.logo)));

  const W = 1200, P = 48, rowH = 36;
  const headTop = 236, tableTop = headTop + 34;
  const H = tableTop + rows.length * rowH + 86;
  const S = 2;
  const canvas = document.createElement("canvas");
  canvas.width = W * S; canvas.height = H * S;
  const ctx = canvas.getContext("2d")!;
  ctx.scale(S, S);
  ctx.fillStyle = PAPER; ctx.fillRect(0, 0, W, H);
  ctx.textBaseline = "alphabetic";

  const text = (s: string, x: number, y: number, font: string, color = INK, align: CanvasTextAlign = "left") => {
    ctx.font = font; ctx.fillStyle = color; ctx.textAlign = align; ctx.fillText(s, x, y);
  };

  // Masthead
  text("The Long Season", P, 52, `700 22px ${SERIF}`);
  text("NBA FORECAST", W - P, 50, `600 13px ${COND}`, INK2, "right");
  ctx.fillStyle = INK; ctx.fillRect(P, 66, W - 2 * P, 2);

  // Headline + dek
  const confName = conf === "E" ? " · Eastern Conference" : conf === "W" ? " · Western Conference" : "";
  text(`${r.season_label.replace("-", "–")} NBA predictions${confName}`, P, 124, `600 40px ${SERIF}`);
  const fav = [...snap.teams].sort((a, b) => b.p_champ - a.p_champ)[0];
  text(`The ${fav.location} ${fav.name} ${replayDate ? "were" : "are"} the projected favorites, with a ${Math.round(fav.p_champ * 100)}% chance to win the title.`,
    P, 162, `400 20px ${SERIF}`, INK2);
  const when = replayDate
    ? `Forecast as of ${fmtDate(replayDate, { month: "long", day: "numeric", year: "numeric" })}`
    : `Updated ${fmtDate(r.forecast_ts, { month: "short", day: "numeric" })}, ${fmtTime(r.forecast_ts)} ET`;
  text(`${when}  ·  ${MODEL_LABEL[r.model]} model  ·  ${r.n_sims.toLocaleString()} simulations of the rest of the season`,
    P, 194, `500 14px ${COND}`, INK2);

  // Column geometry
  const cellW = 104, champW = 116, gap = 2;
  const probRight = W - P;
  const probLeft = probRight - (cellW * 5 + champW + gap * 5);
  const projX = probLeft - 28, recX = projX - 96;
  const colX: number[] = [];
  { let x = probLeft; COLS.forEach((c) => { colX.push(x); x += (c.champ ? champW : cellW) + gap; }); }

  // Group labels + headers
  text("PROJECTED", projX, headTop - 6, `600 11px ${COND}`, INK3, "right");
  text("CHANCE TO …", (probLeft + probRight) / 2, headTop - 6, `600 11px ${COND}`, INK3, "center");
  const hy = headTop + 22;
  const hf = `600 12px ${COND}`;
  text("TEAM", P, hy, hf, INK2);
  text("RECORD", recX, hy, hf, INK2, "right");
  text("RECORD", projX, hy, hf, INK2, "right");
  COLS.forEach((c, i) => text(c.label.toUpperCase(), colX[i] + (c.champ ? champW : cellW) / 2, hy, hf, c.champ ? INK : INK2, "center"));
  ctx.fillStyle = INK; ctx.fillRect(P, tableTop - 2, W - 2 * P, 2);

  // Rows
  rows.forEach((t, i) => {
    const y = tableTop + i * rowH;
    const mid = y + rowH / 2;
    ctx.fillStyle = t.color; ctx.fillRect(P, mid - 11, 3, 22);
    const logo = logos[i];
    if (logo) ctx.drawImage(logo, P + 12, mid - 12, 24, 24);
    ctx.font = `600 17px ${COND}`;
    text(`${t.location} ${t.name}`, P + 46, mid + 6, `600 17px ${COND}`);
    if (conf === "all") {
      const w = ctx.measureText(`${t.location} ${t.name}`).width;
      text(t.conf, P + 46 + w + 6, mid + 6, `500 12px ${COND}`, INK3);
    }
    text(`${t.w}–${t.l}`, recX, mid + 6, `400 16px ${COND}`, INK, "right");
    text(`${Math.round(t.proj_w)}–${82 - Math.round(t.proj_w)}`, projX, mid + 6, `700 16px ${COND}`, INK, "right");
    COLS.forEach((c, j) => {
      const p = t[c.key] as number;
      const { bg, fg } = cellColor(p, c.champ ? "champ" : "prob");
      const w = c.champ ? champW : cellW;
      ctx.fillStyle = bg; ctx.fillRect(colX[j], y + 1, w, rowH - 2);
      text(pct(p), colX[j] + w / 2, mid + 6, `${c.champ ? 700 : 500} 16px ${COND}`, fg, "center");
    });
    ctx.fillStyle = RULE; ctx.fillRect(P, y + rowH - 0.5, probLeft - P - 8, 1);
  });

  // Footer
  const fy = tableTop + rows.length * rowH + 40;
  ctx.fillStyle = RULE; ctx.fillRect(P, fy - 22, W - 2 * P, 1);
  text("Shading = probability. <1% / >99% = fewer than 1 in 100 simulations either way. Ratings and simulations: The Long Season.",
    P, fy, `400 13px ${COND}`, INK2);
  text("The Long Season", W - P, fy, `700 15px ${SERIF}`, INK, "right");

  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("toBlob failed"))), "image/png"));
}

export type ShareResult = "copied" | "shared" | "canceled" | "downloaded";

/** Touch devices share through the system share sheet, which needs a fresh tap: rendering the
 * image (fonts, up to 30 logos) takes longer than iOS keeps a tap's permission, so the caller
 * renders on one tap and calls shareFile on the next. */
export function usesShareSheet(): boolean {
  return typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches && typeof navigator.canShare === "function";
}

/** Open the share sheet for an already-rendered image; call it directly from a tap handler. */
export async function shareFile(blob: Blob, filename: string): Promise<ShareResult> {
  const file = new File([blob], filename, { type: "image/png" });
  if (navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file] }); return "shared"; } catch (e) {
      if ((e as Error).name === "AbortError") return "canceled";
    }
  }
  download(blob, filename);
  return "downloaded";
}

/** Desktop: copy to the clipboard, or download as a last resort. */
export async function shareOrCopy(make: () => Promise<Blob>, filename: string): Promise<ShareResult> {
  const blobP = make();
  try {
    // Passing the promise (not the resolved blob) keeps Safari's user-gesture requirement satisfied.
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blobP })]);
    return "copied";
  } catch {
    download(await blobP, filename);
    return "downloaded";
  }
}

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
