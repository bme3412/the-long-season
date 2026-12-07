"use client";
import { track as vercelTrack } from "@vercel/analytics";

/** Named interaction events for Vercel Web Analytics (cookieless; no personal data is sent).
 *  Kept to a small, fixed vocabulary so the dashboard stays readable. */
export type EventName =
  | "Team expanded" | "Model switched" | "Conference filtered" | "Comparison set" | "Forecast date changed"
  | "Season chart view" | "Copy image" | "Award tab" | "Player search result" | "Copy image result"
  | "Award table sorted" | "Injury risk toggled";

export function track(name: EventName, props?: Record<string, string | number | boolean | null>) {
  try {
    vercelTrack(name, props);
  } catch {
    // analytics must never break the page
  }
}
