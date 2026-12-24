import clsx from "clsx";
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Drawer } from "@/components/ui/Drawer";
import { Spinner } from "@/components/ui/States";
import { useRunResponse } from "@/hooks/queries";
import { assetUrl } from "@/lib/api/endpoints";
import { fmtInt, fmtMs, fmtUsd } from "@/lib/format";

/** Parse JSON text (also inside ```json fences); null when it isn't JSON. */
export function parseJson(
  text: string | null | undefined,
): Record<string, unknown> | unknown[] | null {
  if (!text) return null;
  const t = text
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/, "");
  try {
    const v = JSON.parse(t);
    return v && typeof v === "object" ? v : null;
  } catch {
    return null;
  }
}

const same = (a: unknown, b: unknown) =>
  JSON.stringify(a) === JSON.stringify(b);

/** Keys of two JSON objects, side by side, with differing values marked. */
function JsonCompare({
  reference,
  response,
}: {
  reference: string | null;
  response: string | null;
}) {
  const ref = parseJson(reference);
  const res = parseJson(response);
  if (!ref || !res || Array.isArray(ref) || Array.isArray(res)) {
    return (
      <div className="grid gap-3 md:grid-cols-2">
        <TextBlock title="Reference" text={reference} />
        <TextBlock
          title="Response"
          text={response}
          invalid={!!response && !res}
        />
      </div>
    );
  }
  const keys = [...new Set([...Object.keys(ref), ...Object.keys(res)])];
  const diff = keys.filter((k) => !same(ref[k], res[k])).length;
  return (
    <div className="overflow-hidden rounded-md border border-line">
      <div className="flex items-center justify-between border-b border-line bg-head px-3 py-2 text-xs text-stone-600">
        <span>Reference vs response, key by key</span>
        <span
          className={
            diff ? "font-medium text-amber-700" : "font-medium text-emerald-700"
          }
        >
          {diff ? `${diff} of ${keys.length} keys differ` : "identical"}
        </span>
      </div>
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-line text-left text-stone-500">
            <th className="w-44 px-3 py-1.5 font-medium">Key</th>
            <th className="px-3 py-1.5 font-medium">Reference</th>
            <th className="px-3 py-1.5 font-medium">Response</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {keys.map((k) => {
            const differs = !same(ref[k], res[k]);
            return (
              <tr
                key={k}
                className={clsx(
                  "border-b border-line last:border-0",
                  differs && "bg-amber-50",
                )}
              >
                <td className="px-3 py-1.5 text-stone-600">{k}</td>
                <td className="break-all px-3 py-1.5 text-stone-900">
                  {k in ref ? JSON.stringify(ref[k]) : <Missing />}
                </td>
                <td
                  className={clsx(
                    "break-all px-3 py-1.5",
                    differs ? "font-semibold text-amber-800" : "text-stone-900",
                  )}
                >
                  {k in res ? JSON.stringify(res[k]) : <Missing />}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const Missing = () => (
  <span className="font-sans italic text-stone-400">missing</span>
);

function TextBlock({
  title,
  text,
  invalid,
}: {
  title: string;
  text: string | null;
  invalid?: boolean;
}) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-stone-500">
        {title}
        {invalid && <Badge tone="amber">not JSON</Badge>}
      </div>
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-subtle p-3 font-mono text-xs text-stone-800">
        {text ?? "—"}
      </pre>
    </div>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-stone-500">
        {title}
      </h3>
      {children}
    </section>
  );
}

export function ResponseDrawer({
  runId,
  jobId,
  onClose,
  onPrev,
  onNext,
  position,
}: {
  runId: string;
  jobId: string | null;
  onClose: () => void;
  onPrev?: () => void;
  onNext?: () => void;
  position?: string;
}) {
  const q = useRunResponse(runId, jobId);
  const d = q.data;
  const [zoom, setZoom] = useState(false);
  const [showPrompt, setShowPrompt] = useState(false);

  // ← / → step through records.
  useEffect(() => {
    if (!jobId) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
      if (e.key === "ArrowLeft") onPrev?.();
      if (e.key === "ArrowRight") onNext?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [jobId, onPrev, onNext]);

  const nav =
    "inline-flex h-8 w-8 items-center justify-center rounded-md border border-line text-stone-600 hover:bg-subtle disabled:opacity-40";
  return (
    <Drawer
      open={!!jobId}
      onClose={onClose}
      wide
      title={
        <span className="flex items-center gap-3">
          <span className="truncate font-mono">{d?.external_id ?? "…"}</span>
          {d && (
            <Badge
              tone={
                d.status === "succeeded"
                  ? "green"
                  : d.status === "failed"
                    ? "red"
                    : "neutral"
              }
            >
              {d.status === "succeeded" ? "responded" : d.status}
            </Badge>
          )}
          <span className="ml-auto flex items-center gap-1.5 text-xs font-normal text-stone-500">
            {position}
            <button
              className={nav}
              onClick={onPrev}
              disabled={!onPrev}
              aria-label="Previous record"
              title="Previous (←)"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              className={nav}
              onClick={onNext}
              disabled={!onNext}
              aria-label="Next record"
              title="Next (→)"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </span>
        </span>
      }
    >
      {!d ? (
        <Spinner />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
          <div className="space-y-3">
            {d.images.length ? (
              d.images.map((img) =>
                img.asset_id ? (
                  <div
                    key={img.asset_id}
                    className="relative overflow-hidden rounded-md border border-line bg-subtle"
                  >
                    <div
                      className={clsx(zoom ? "max-h-[78vh] overflow-auto" : "")}
                    >
                      <img
                        src={assetUrl(img.asset_id)}
                        alt={`Input image for ${d.external_id}`}
                        className={clsx(
                          "block",
                          zoom
                            ? "max-w-none cursor-zoom-out"
                            : "w-full cursor-zoom-in",
                        )}
                        onClick={() => setZoom((z) => !z)}
                      />
                    </div>
                    <button
                      className="absolute right-2 top-2 inline-flex h-8 w-8 items-center justify-center rounded-md bg-white/90 text-stone-700 shadow ring-1 ring-line"
                      onClick={() => setZoom((z) => !z)}
                      aria-label={zoom ? "Fit image" : "Zoom image"}
                    >
                      {zoom ? (
                        <ZoomOut className="h-4 w-4" />
                      ) : (
                        <ZoomIn className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                ) : null,
              )
            ) : (
              <p className="rounded-md border border-dashed border-line p-6 text-center text-sm text-stone-500">
                No image on this record
              </p>
            )}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
              <dt className="text-stone-500">Split · row</dt>
              <dd className="text-right font-mono text-stone-800">
                {d.split} · {d.ordinal + 1}
              </dd>
              {d.images[0]?.size ? (
                <>
                  <dt className="text-stone-500">Image</dt>
                  <dd className="text-right text-stone-800">
                    {d.images[0].mime} · {Math.round(d.images[0].size / 1024)}{" "}
                    KB
                  </dd>
                </>
              ) : null}
              <dt className="text-stone-500">Model version</dt>
              <dd className="truncate text-right font-mono text-stone-800">
                {d.model_version ?? "—"}
              </dd>
            </dl>
          </div>

          <div className="space-y-6">
            <JsonCompare reference={d.reference} response={d.response} />

            <Section title="Usage">
              <div className="grid grid-cols-3 gap-2 text-sm sm:grid-cols-6">
                {[
                  ["Input", fmtInt(d.input_tokens)],
                  ["Output", fmtInt(d.output_tokens)],
                  ["Thinking", fmtInt(d.reasoning_tokens)],
                  ["Latency", fmtMs(d.latency_ms)],
                  ["Cost", fmtUsd(d.cost_usd, 5)],
                  ["Finish", d.finish_reason ?? "—"],
                ].map(([k, v]) => (
                  <div
                    key={k}
                    className="rounded-md border border-line px-2.5 py-1.5"
                  >
                    <div className="text-[11px] text-stone-500">{k}</div>
                    <div className="font-medium tabular-nums text-stone-900">
                      {v}
                    </div>
                  </div>
                ))}
              </div>
            </Section>

            {(d.error_code || d.attempt_log.length > 0) && (
              <Section title={`Attempts (${d.attempts})`}>
                {d.error_message && (
                  <p className="text-sm text-rose-700">
                    {d.error_code}: {d.error_message}
                  </p>
                )}
                <ul className="space-y-1 text-xs text-stone-600">
                  {d.attempt_log.map((a) => (
                    <li key={a.attempt} className="font-mono">
                      #{a.attempt} {a.error_code} {a.status_code ?? ""}{" "}
                      {a.error_message.slice(0, 160)}
                    </li>
                  ))}
                </ul>
              </Section>
            )}

            <Section title="Prompt sent">
              <button
                className="link text-sm"
                onClick={() => setShowPrompt((s) => !s)}
              >
                {showPrompt ? "Hide" : "Show"} the exact messages
                {d.images.length
                  ? ` (the image went first in the user message)`
                  : ""}
              </button>
              {showPrompt &&
                d.messages.map((m, i) => (
                  <div key={i}>
                    <div className="mb-1 text-xs font-medium uppercase tracking-wide text-stone-500">
                      {m.role}
                    </div>
                    <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-subtle p-3 font-mono text-xs leading-relaxed text-stone-800">
                      {m.content}
                    </pre>
                  </div>
                ))}
            </Section>
          </div>
        </div>
      )}
    </Drawer>
  );
}
