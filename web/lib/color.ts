import { interpolateRgbBasis } from "d3";

const PROB = ["#FAF8F3", "#D7E3EA", "#8FB3C9", "#3F7397", "#163F5E"];
const CHAMP = ["#FAF8F3", "#F4D9C6", "#E39C72", "#C35A2C", "#7F2E10"];
const probRamp = interpolateRgbBasis(PROB);
const champRamp = interpolateRgbBasis(CHAMP);

/** p^0.6 spends more of the ramp on the 1-30% range where most teams live. */
export function cellColor(p: number, kind: "prob" | "champ" = "prob"): { bg: string; fg: string } {
  const t = Math.pow(Math.max(0, Math.min(1, p)), 0.6);
  const bg = (kind === "champ" ? champRamp : probRamp)(t);
  return { bg, fg: t > 0.55 ? "#FAF8F3" : "#191817" };
}

export const INK = "#191817";
export const INK2 = "#5B5853";
export const RULE = "#E4DFD5";
export const UP = "#1F6E4A";
export const DOWN = "#A63A1E";
export const ACCENT = "#C35A2C";
export const STEEL = "#3F7397";
