// Copies the square (1x1) flag SVGs for every country code the pipeline can emit into public/flags/.
// Source: flag-icons (MIT). Re-run after adding countries to pipeline/src/nbafc/countries.py.
import { copyFileSync, readFileSync, mkdirSync } from "node:fs";
const py = readFileSync(new URL("../../pipeline/src/nbafc/countries.py", import.meta.url), "utf8");
const codes = [...new Set([...py.matchAll(/:\s*"([a-z]{2}(?:-[a-z]{3})?)"/g)].map((m) => m[1]))];
const src = new URL("../node_modules/flag-icons/", import.meta.url);
const out = new URL("../public/flags/", import.meta.url);
mkdirSync(out, { recursive: true });
let n = 0;
for (const c of codes) {
  try { copyFileSync(new URL(`flags/1x1/${c}.svg`, src), new URL(`${c}.svg`, out)); n++; } catch { console.warn("missing flag:", c); }
}
copyFileSync(new URL("LICENSE", src), new URL("LICENSE-flag-icons.txt", out));
console.log(`copied ${n} flags`);
