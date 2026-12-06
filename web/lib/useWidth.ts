"use client";
import { useEffect, useRef, useState } from "react";

/** Measures an element's content width so SVG charts can be laid out at real pixel size
 *  (instead of scaling a desktop-width drawing down, which shrinks text on phones). */
export function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width) || fallback));
    ro.observe(el);
    return () => ro.disconnect();
  }, [fallback]);
  return [ref, w] as const;
}
