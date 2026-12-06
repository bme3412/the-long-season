"use client";
import { useEffect, useState } from "react";

const cache = new Map<string, Promise<unknown>>();

export function fetchJSON<T>(path: string): Promise<T> {
  if (!cache.has(path)) {
    cache.set(path, fetch(`/data/${path}`).then((r) => {
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return r.json();
    }).catch((e) => { cache.delete(path); throw e; }));
  }
  return cache.get(path) as Promise<T>;
}

export function useJSON<T>(path: string | null): { data: T | null; error: string | null } {
  const [state, setState] = useState<{ data: T | null; error: string | null; path: string | null }>({ data: null, error: null, path: null });
  useEffect(() => {
    if (!path) return;
    let live = true;
    fetchJSON<T>(path).then((d) => live && setState({ data: d, error: null, path }))
      .catch((e) => live && setState({ data: null, error: String(e.message ?? e), path }));
    return () => { live = false; };
  }, [path]);
  // keep showing the previous data while the next file loads (no layout flash)
  return { data: state.data, error: state.error };
}
