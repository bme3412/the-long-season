"use client";
import { cellColor } from "./color";
import { pct } from "./format";
import { fontVar, loadImage } from "./shareImage";

/** Share card for an award table (1200px wide, drawn at 2x), in the style of the team forecast card. */

const PAPER = "#FAF8F3", INK = "#191817", INK2 = "#5B5853", INK3 = "#8C887F", RULE = "#E4DFD5";

export type AwardCardRow = {
  name: string; team: string; color: string; flag: string | null;
  stats: string[];                                  // text columns, e.g. games, WAR
  odds: ({ p: number; champ: boolean } | null)[];   // null = not eligible (drawn as a dash)
};

export async function renderAwardCard({ title, dek, when, statLabels, oddsLabels, rows, note }: {
  title: string; dek: string; when: string; statLabels: string[]; oddsLabels: { label: string; champ: boolean }[];
  rows: AwardCardRow[]; note: string;
}): Promise<Blob> {
  await document.fonts.ready;
  const SERIF = fontVar("--serif", "Georgia, serif");
  const COND = fontVar("--cond", "'Arial Narrow', sans-serif");
  const flags = await Promise.all(rows.map((r) => (r.flag ? loadImage(r.flag) : Promise.resolve(null))));

  const W = 1200, P = 48, rowH = 36;
  const headTop = 236, tableTop = headTop + 34;
  const H = tableTop + rows.length * rowH + 86;
  const S = 2;
  const canvas = document.createElement("canvas");
  canvas.width = W * S; canvas.height = H * S;
  const ctx = canvas.getContext("2d")!;
  ctx.scale(S, S);
  ctx.fillStyle = PAPER; ctx.fillRect(0, 0, W, H);

  const text = (s: string, x: number, y: number, font: string, color = INK, align: CanvasTextAlign = "left") => {
    ctx.font = font; ctx.fillStyle = color; ctx.textAlign = align; ctx.fillText(s, x, y);
  };
  const fit = (s: string, font: string, max: number) => {
    ctx.font = font;
    let t = s;
    while (t.length > 1 && ctx.measureText(t).width > max) t = t.slice(0, -1);
    return t === s ? s : `${t.trimEnd()}…`;
  };

  // Masthead
  text("The Long Season", P, 52, `700 22px ${SERIF}`);
  text("NBA AWARD FORECAST", W - P, 50, `600 13px ${COND}`, INK2, "right");
  ctx.fillStyle = INK; ctx.fillRect(P, 66, W - 2 * P, 2);

  // Headline + dek
  text(fit(title, `600 40px ${SERIF}`, W - 2 * P), P, 124, `600 40px ${SERIF}`);
  text(fit(dek, `400 20px ${SERIF}`, W - 2 * P), P, 162, `400 20px ${SERIF}`, INK2);
  text(when, P, 194, `500 14px ${COND}`, INK2);

  // Column geometry: odds right-aligned, stats just left of them.
  const champW = 116, gap = 2;
  const nOdds = oddsLabels.length;
  const cellW = Math.min(110, Math.floor((560 - champW) / Math.max(1, nOdds - 1)));
  const probRight = W - P;
  const widths = oddsLabels.map((c) => (c.champ ? champW : cellW));
  const probLeft = probRight - widths.reduce((a, b) => a + b, 0) - gap * (nOdds - 1);
  const colX: number[] = [];
  { let x = probLeft; widths.forEach((w) => { colX.push(x); x += w + gap; }); }
  const statW = 84;
  const statX = statLabels.map((_, i) => probLeft - 24 - (statLabels.length - 1 - i) * statW);  // right edges
  const nameMax = (statX[0] ?? probLeft) - statW - (P + 46);

  // Headers
  text("CHANCE TO …", (probLeft + probRight) / 2, headTop - 6, `600 11px ${COND}`, INK3, "center");
  const hy = headTop + 22, hf = `600 12px ${COND}`;
  text("PLAYER", P, hy, hf, INK2);
  statLabels.forEach((l, i) => text(l.toUpperCase(), statX[i], hy, hf, INK2, "right"));
  oddsLabels.forEach((c, i) => text(fit(c.label.toUpperCase(), hf, widths[i] - 6), colX[i] + widths[i] / 2, hy, hf, c.champ ? INK : INK2, "center"));
  ctx.fillStyle = INK; ctx.fillRect(P, tableTop - 2, W - 2 * P, 2);

  // Rows
  rows.forEach((r, i) => {
    const y = tableTop + i * rowH, mid = y + rowH / 2;
    ctx.fillStyle = r.color; ctx.fillRect(P, mid - 11, 3, 22);
    const flag = flags[i];
    if (flag) {
      ctx.save(); ctx.beginPath(); ctx.arc(P + 24, mid, 11, 0, Math.PI * 2); ctx.clip();
      ctx.drawImage(flag, P + 13, mid - 11, 22, 22); ctx.restore();
    }
    const nf = `600 17px ${COND}`;
    const nm = fit(r.name, nf, nameMax - 40);
    text(nm, P + 46, mid + 6, nf);
    ctx.font = nf;
    text(r.team, P + 46 + ctx.measureText(nm).width + 6, mid + 6, `500 12px ${COND}`, INK3);
    r.stats.forEach((s, j) => text(s, statX[j], mid + 6, `400 16px ${COND}`, INK, "right"));
    r.odds.forEach((o, j) => {
      const w = widths[j];
      if (!o) { text("—", colX[j] + w / 2, mid + 6, `500 16px ${COND}`, INK3, "center"); return; }
      const { bg, fg } = cellColor(o.p, o.champ ? "champ" : "prob");
      ctx.fillStyle = bg; ctx.fillRect(colX[j], y + 1, w, rowH - 2);
      text(pct(o.p), colX[j] + w / 2, mid + 6, `${o.champ ? 700 : 500} 16px ${COND}`, fg, "center");
    });
    ctx.fillStyle = RULE; ctx.fillRect(P, y + rowH - 0.5, probLeft - P - 8, 1);
  });

  // Footer
  const fy = tableTop + rows.length * rowH + 40;
  ctx.fillStyle = RULE; ctx.fillRect(P, fy - 22, W - 2 * P, 1);
  text(fit(note, `400 13px ${COND}`, W - 2 * P - 180), P, fy, `400 13px ${COND}`, INK2);
  text("The Long Season", W - P, fy, `700 15px ${SERIF}`, INK, "right");

  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("toBlob failed"))), "image/png"));
}
