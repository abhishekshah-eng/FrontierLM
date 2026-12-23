import { useCallback, useSyncExternalStore } from "react";

/** Run ids queued for comparison, shared across pages (localStorage-backed). */
const KEY = "frontierlm.compare";
export const MAX_COMPARE = 4;
const listeners = new Set<() => void>();

function read(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}
let snapshot = read();

function write(next: string[]) {
  snapshot = next.slice(-MAX_COMPARE);
  localStorage.setItem(KEY, JSON.stringify(snapshot));
  listeners.forEach((l) => l());
}

export function useCompareSelection() {
  const selected = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => snapshot,
  );
  const toggle = useCallback((runId: string) => {
    write(snapshot.includes(runId) ? snapshot.filter((r) => r !== runId) : [...snapshot, runId]);
  }, []);
  const clear = useCallback(() => write([]), []);
  return { selected, toggle, clear, has: (id: string) => selected.includes(id) };
}
