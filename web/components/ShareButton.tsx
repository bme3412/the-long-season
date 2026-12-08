"use client";
import { useEffect, useRef, useState } from "react";
import { shareFile, shareOrCopy, usesShareSheet } from "@/lib/shareImage";
import { track } from "@/lib/track";

type ShareState = "idle" | "busy" | "ready" | "copied" | "shared" | "canceled" | "downloaded" | "error";
const LABEL: Record<ShareState, string> = { idle: "Copy image", busy: "Rendering…", ready: "Tap to share", copied: "Copied — paste it anywhere", shared: "Shared", canceled: "Copy image", downloaded: "Image downloaded", error: "Couldn’t create image" };

/** The "Copy image" button: renders a share card on click, then copies it (desktop) or opens the share sheet
 *  on a second tap (phones). `deps` are what the card shows; a rendered image is dropped when they change. */
export function ShareButton({ make, name, trackProps, deps }: {
  make: () => Promise<Blob>; name: string; trackProps: Record<string, string>; deps: unknown[];
}) {
  const [state, setState] = useState<ShareState>("idle");
  const rendered = useRef<{ blob: Blob; name: string } | null>(null);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { rendered.current = null; setState((s) => (s === "ready" ? "idle" : s)); }, deps);
  const finish = (res: ShareState) => {
    setState(res);
    track("Copy image result", { result: res });
    setTimeout(() => setState("idle"), 2400);
  };
  const onShare = async () => {
    if (rendered.current) {             // second tap on a phone: open the share sheet straight from the tap
      const r = rendered.current;
      rendered.current = null;
      finish(await shareFile(r.blob, r.name));
      return;
    }
    track("Copy image", trackProps);
    setState("busy");
    try {
      if (usesShareSheet()) {
        rendered.current = { blob: await make(), name };
        setState("ready");
        return;
      }
      finish(await shareOrCopy(make, name));
    } catch { finish("error"); }
  };
  return (
    <div className="matrix-tools">
      <button className="share-btn" onClick={onShare} disabled={state === "busy"} aria-live="polite"
        title="Copy the table as an image, ready to paste into a post">
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden><rect x="5" y="5" width="9" height="9" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M11 5V3.5A1.5 1.5 0 0 0 9.5 2h-6A1.5 1.5 0 0 0 2 3.5v6A1.5 1.5 0 0 0 3.5 11H5" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
        {LABEL[state]}
      </button>
    </div>
  );
}
