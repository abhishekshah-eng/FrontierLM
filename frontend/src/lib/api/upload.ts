/** Chunked, resumable-per-part upload: file → 8 MB parts → PUT /imports/{id}/files/{fid}/parts/{n}. */

import { ApiError, API_BASE } from "./client";
import { importsApi } from "./endpoints";
import type { UUID } from "./types";

export interface UploadProgress {
  name: string;
  loaded: number;
  total: number;
  status: "queued" | "uploading" | "done" | "error";
  error?: string;
}

const CONCURRENCY = 3;
const RETRIES = 3;

async function putPart(url: string, blob: Blob, signal?: AbortSignal): Promise<void> {
  for (let attempt = 1; ; attempt++) {
    try {
      const res = await fetch(url, { method: "PUT", body: blob, signal, headers: { "Content-Type": "application/octet-stream" } });
      if (res.ok) return;
      const body = await res.json().catch(() => ({}));
      const err = new ApiError(res.status, body?.error?.code ?? "upload_error", body?.error?.message ?? `HTTP ${res.status}`);
      if (res.status < 500 || attempt >= RETRIES) throw err;
    } catch (e) {
      if (signal?.aborted || (e instanceof ApiError && e.status < 500) || attempt >= RETRIES) throw e;
    }
    await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
  }
}

export async function uploadFile(
  importId: UUID,
  file: File,
  onProgress: (loaded: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  const meta = await importsApi.addFile(importId, { name: file.name, size: file.size, content_type: file.type || undefined });
  const done = new Array<number>(meta.parts_total).fill(0);
  let next = 0;
  const worker = async () => {
    while (next < meta.parts_total) {
      const i = next++;
      const blob = file.slice(i * meta.part_size, Math.min(file.size, (i + 1) * meta.part_size));
      await putPart(`${API_BASE}/imports/${importId}/files/${meta.file_id}/parts/${i + 1}`, blob, signal);
      done[i] = blob.size;
      onProgress(done.reduce((a, b) => a + b, 0));
    }
  };
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, meta.parts_total) }, worker));
  await importsApi.completeFile(importId, meta.file_id);
}
