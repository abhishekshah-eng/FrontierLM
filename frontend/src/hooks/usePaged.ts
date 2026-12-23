import { useEffect, useState } from "react";

/** Client-side pagination for lists already in memory. Resets to page 1 when ``resetKey`` changes. */
export function usePaged<T>(items: T[], limit = 50, resetKey?: unknown) {
  const [offset, setOffset] = useState(0);
  useEffect(() => setOffset(0), [resetKey, limit]);
  const safe = offset >= items.length ? 0 : offset;
  return { visible: items.slice(safe, safe + limit), offset: safe, setOffset, limit, total: items.length };
}
