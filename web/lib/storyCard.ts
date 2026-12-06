"use client";
import { fontVar, loadImage } from "./shareImage";

/** 1200×675 (16:9, X's in-feed ratio) cards with one big, glanceable number per story.
 *  Drawn on canvas so they can be copied straight to the clipboard. */

export type TeamMeta = { name: string; location: string; color: string; logo: string };
export type Card =
  | { type: "race"; title: string; rows: { abbr: string; p: number; p_week: number }[]; date: string }
  | { type: "mover"; abbr: string; label: string; before: number; now: number; window: string; series: number[]; dates: string[]; record: string; mark50?: boolean }
  | { type: "upset"; winner: string; loser: string; score: string; p_win: number; po_before: number; po_now: number; date: string }
  | { type: "award"; title: string; rows: { name: string; abbr: string; p: number; p_week: number }[] }
  | { type: "game"; away: string; home: string; tip: string; p_home: number; home_if: [number, number]; away_if: [number, number]; note?: string | null };

const PAPER = "#FAF8F3", INK = "#191817", INK2 = "#5B5853", INK3 = "#8C887F", RULE = "#E4DFD5";
const UP = "#1F6E4A", DOWN = "#A63A1E", ACCENT = "#C35A2C";
const W = 1200, H = 675, P = 64;

export const pct = (p: number) => { const v = p * 100; return v < 1 ? "<1%" : v > 99 ? ">99%" : `${Math.round(v)}%`; };
const fmtDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });

export async function renderStoryCard(card: Card, teams: Record<string, TeamMeta>, siteUrl: string, asOf: string): Promise<HTMLCanvasElement> {
  await document.fonts.ready;
  const SERIF = fontVar("--serif", "Georgia, serif");
  const COND = fontVar("--cond", "'Arial Narrow', sans-serif");
  const S = 2;
  const c = document.createElement("canvas");
  c.width = W * S; c.height = H * S;
  const ctx = c.getContext("2d")!;
  ctx.scale(S, S);
  ctx.fillStyle = PAPER; ctx.fillRect(0, 0, W, H);
  const text = (s: string, x: number, y: number, font: string, color = INK, align: CanvasTextAlign = "left") => {
    ctx.font = font; ctx.fillStyle = color; ctx.textAlign = align; ctx.fillText(s, x, y); return ctx.measureText(s).width;
  };
  const logo = async (abbr: string, x: number, y: number, size: number) => {
    const img = await loadImage(teams[abbr]?.logo ?? "");
    if (img) ctx.drawImage(img, x, y, size, size);
  };

  // Chrome: masthead + footer
  text("The Long Season", P, 64, `700 26px ${SERIF}`);
  text(`NBA FORECAST · ${fmtDay(asOf).toUpperCase()}`, W - P, 62, `600 15px ${COND}`, INK2, "right");
  ctx.fillStyle = INK; ctx.fillRect(P, 82, W - 2 * P, 2);
  ctx.fillStyle = RULE; ctx.fillRect(P, H - 64, W - 2 * P, 1);
  text(card.type === "award" ? "Projected from 10,000 simulations of every player's rest of season"
    : "Projected from 50,000 simulations of the rest of the season", P, H - 32, `500 16px ${COND}`, INK2);
  text(siteUrl.replace(/^https?:\/\//, ""), W - P, H - 32, `600 16px ${COND}`, INK, "right");

  if (card.type === "race") {
    text(card.title, P, 150, `600 44px ${SERIF}`);
    const max = Math.max(...card.rows.map((r) => r.p)) * 1.12;
    const x0 = P + 270, x1 = W - P - 300;
    for (const [i, r] of card.rows.entries()) {
      const y = 205 + i * 72;
      await logo(r.abbr, P, y - 4, 44);
      text(teams[r.abbr].name, P + 60, y + 30, `600 28px ${COND}`);
      const w = Math.max(6, ((x1 - x0) * r.p) / max);
      ctx.fillStyle = i === 0 ? ACCENT : "#E39C72"; ctx.fillRect(x0, y + 2, w, 40);
      text(pct(r.p), x0 + w + 14, y + 34, `700 32px ${COND}`);
      const d = Math.round((r.p - r.p_week) * 100);
      text(d === 0 ? "no change vs. last week" : `${d > 0 ? "▲" : "▼"}${Math.abs(d)} vs. last week`, W - P, y + 32, `500 18px ${COND}`, d > 0 ? UP : d < 0 ? DOWN : INK3, "right");
    }
  }

  if (card.type === "award") {
    text(card.title, P, 150, `600 44px ${SERIF}`);
    const max = Math.max(...card.rows.map((r) => r.p)) * 1.12;
    const x0 = P + 330, x1 = W - P - 300;
    for (const [i, r] of card.rows.entries()) {
      const y = 205 + i * 72;
      await logo(r.abbr, P, y - 2, 40);
      // shrink long names so they never run into the bar
      let fs = 28;
      ctx.font = `600 ${fs}px ${COND}`;
      while (fs > 18 && ctx.measureText(r.name).width > x0 - (P + 56) - 18) { fs -= 1; ctx.font = `600 ${fs}px ${COND}`; }
      text(r.name, P + 56, y + 30, `600 ${fs}px ${COND}`);
      const w = Math.max(6, ((x1 - x0) * r.p) / max);
      ctx.fillStyle = i === 0 ? ACCENT : "#E39C72"; ctx.fillRect(x0, y + 2, w, 40);
      text(pct(r.p), x0 + w + 14, y + 34, `700 32px ${COND}`);
      const d = Math.round((r.p - r.p_week) * 100);
      text(d === 0 ? "no change vs. last week" : `${d > 0 ? "▲" : "▼"}${Math.abs(d)} vs. last week`, W - P, y + 32, `500 18px ${COND}`, d > 0 ? UP : d < 0 ? DOWN : INK3, "right");
    }
  }

  if (card.type === "mover") {
    const t = teams[card.abbr];
    await logo(card.abbr, P, 120, 96);
    text(`${t.location} ${t.name}`, P + 116, 166, `600 40px ${SERIF}`);
    text(card.record.replace("-", "–"), P + 116, 202, `500 22px ${COND}`, INK2);
    // big before → after
    const up = card.now >= card.before;
    let x = P;
    x += text(pct(card.before), x, 360, `600 112px ${COND}`, INK3);
    x += 24; x += text("→", x, 350, `400 80px ${COND}`, INK2); x += 24;
    text(pct(card.now), x, 360, `700 112px ${COND}`, up ? UP : DOWN);
    text(`${card.label[0].toUpperCase()}${card.label.slice(1)}, ${card.window}`, P, 410, `500 26px ${COND}`, INK);
    // sparkline
    const sx0 = P, sx1 = W - P, sy0 = 450, sy1 = H - 96;
    const s = card.series, n = s.length;
    const lo = 0, hi = card.label.includes("title") ? Math.min(1, Math.max(...s) * 1.25 + 0.01) : 1;
    const X = (i: number) => sx0 + ((sx1 - sx0) * i) / Math.max(1, n - 1);
    const Y = (v: number) => sy1 - ((sy1 - sy0) * (v - lo)) / (hi - lo);
    ctx.strokeStyle = RULE; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(sx0, sy1); ctx.lineTo(sx1, sy1); ctx.stroke();
    if (card.mark50 || !card.label.includes("title")) {
      ctx.setLineDash([4, 4]); ctx.strokeStyle = "#C9C3B8"; ctx.beginPath(); ctx.moveTo(sx0, Y(0.5)); ctx.lineTo(sx1, Y(0.5)); ctx.stroke(); ctx.setLineDash([]);
      text("50%", sx1, Y(0.5) - 6, `500 14px ${COND}`, INK3, "right");
    }
    ctx.beginPath(); s.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.lineTo(X(n - 1), sy1); ctx.lineTo(X(0), sy1); ctx.closePath();
    ctx.fillStyle = up ? "rgba(31,110,74,.10)" : "rgba(166,58,30,.10)"; ctx.fill();
    ctx.beginPath(); s.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.strokeStyle = up ? UP : DOWN; ctx.lineWidth = 3; ctx.stroke();
    ctx.beginPath(); ctx.arc(X(n - 1), Y(s[n - 1]), 6, 0, 7); ctx.fillStyle = up ? UP : DOWN; ctx.fill();
    text(fmtDay(card.dates[0]), sx0, sy1 + 22, `500 14px ${COND}`, INK3);
    text(fmtDay(card.dates[card.dates.length - 1]), sx1, sy1 + 22, `500 14px ${COND}`, INK3, "right");
  }

  if (card.type === "upset") {
    text("UPSET", P, 140, `700 20px ${COND}`, ACCENT);
    await logo(card.winner, P, 165, 110);
    await logo(card.loser, P + 135, 180, 80);
    text(`${teams[card.winner].name} beat the ${teams[card.loser].name}`, P + 250, 220, `600 44px ${SERIF}`);
    text(card.score, P + 250, 268, `600 30px ${COND}`, INK2);
    text(pct(card.p_win), P, 420, `700 120px ${COND}`, ACCENT);
    text("chance to win before tip-off", P, 466, `500 28px ${COND}`, INK);
    const bx = 700;
    text("PLAYOFF ODDS", bx, 330, `600 18px ${COND}`, INK2);
    let x = bx;
    x += text(pct(card.po_before), x, 410, `600 72px ${COND}`, INK3) + 18;
    x += text("→", x, 404, `400 52px ${COND}`, INK2) + 18;
    text(pct(card.po_now), x, 410, `700 72px ${COND}`, card.po_now >= card.po_before ? UP : DOWN);
  }

  if (card.type === "game") {
    text(`TONIGHT · ${card.tip.toUpperCase()}${card.note ? " · " + card.note.toUpperCase() : ""}`, P, 140, `700 20px ${COND}`, ACCENT);
    text(`${teams[card.away].name} at ${teams[card.home].name}`, P, 200, `600 48px ${SERIF}`);
    text("Chance to make the playoffs", P, 252, `500 24px ${COND}`, INK2);
    const rows: [string, [number, number], number][] = [[card.away, card.away_if, 1 - card.p_home], [card.home, card.home_if, card.p_home]];
    const colW = 230, cx = [P + 430, P + 430 + colW];
    text("WITH A WIN", cx[0], 300, `600 17px ${COND}`, INK2);
    text("WITH A LOSS", cx[1], 300, `600 17px ${COND}`, INK2);
    text("WIN CHANCE", W - P, 300, `600 17px ${COND}`, INK2, "right");
    for (const [i, [abbr, iff, pw]] of rows.entries()) {
      const y = 330 + i * 120;
      await logo(abbr, P, y, 80);
      text(teams[abbr].name, P + 100, y + 52, `600 34px ${COND}`);
      text(pct(iff[0]), cx[0], y + 60, `700 64px ${COND}`, UP);
      text(pct(iff[1]), cx[1], y + 60, `700 64px ${COND}`, DOWN);
      text(pct(pw), W - P, y + 56, `600 40px ${COND}`, INK, "right");
      if (i === 0) { ctx.fillStyle = RULE; ctx.fillRect(P, y + 100, W - 2 * P, 1); }
    }
  }
  return c;
}

export function canvasToBlob(c: HTMLCanvasElement): Promise<Blob> {
  return new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error("toBlob failed"))), "image/png"));
}
