/** Cell label. 0 or 1 in the simulations is not the same as mathematically eliminated/clinched
 *  (the model doesn't compute that), so they display as <1% / >99% rather than —/✓. */
export function pct(p: number): string {
  const v = p * 100;
  if (v < 1) return "<1%";
  if (v > 99) return ">99%";
  return `${Math.round(v)}%`;
}

export function pctLong(p: number): string {
  const v = p * 100;
  if (v === 0) return "0%";
  if (v < 0.1) return "<0.1%";
  if (v > 99.9 && v < 100) return ">99.9%";
  return `${v < 10 ? v.toFixed(1) : v.toFixed(0)}%`;
}

export function delta(d: number): { text: string; dir: -1 | 0 | 1 } {
  const v = Math.round(d * 100);
  if (v === 0) return { text: "0", dir: 0 };
  return { text: `${v > 0 ? "▲" : "▼"}${Math.abs(v)}`, dir: v > 0 ? 1 : -1 };
}

const ET = "America/New_York";
export function fmtDate(iso: string, opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" }): string {
  const d = iso.length === 10 ? new Date(`${iso}T12:00:00-05:00`) : new Date(iso);
  return d.toLocaleDateString("en-US", { timeZone: ET, ...opts });
}
export function fmtTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { timeZone: ET, hour: "numeric", minute: "2-digit" }).replace("AM", "a.m.").replace("PM", "p.m.");
}
export function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
