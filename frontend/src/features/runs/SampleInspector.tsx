import clsx from "clsx";
import { useState } from "react";

import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";

import { Badge, type Tone } from "@/components/ui/Badge";
import { Drawer } from "@/components/ui/Drawer";
import { Pagination } from "@/components/ui/Pagination";
import { ErrorState, Spinner } from "@/components/ui/States";
import { useRunSample, useRunSamples } from "@/hooks/queries";
import type { ScoreOutcome } from "@/lib/api/types";
import { fmtMs, humanize } from "@/lib/format";

const OUTCOME: Record<ScoreOutcome, { tone: Tone; label: string }> = {
  correct: { tone: "green", label: "Correct" },
  incorrect: { tone: "red", label: "Incorrect" },
  invalid: { tone: "amber", label: "Unparsable" },
  inference_failed: { tone: "neutral", label: "No output" },
};

export function OutcomeBadge({ outcome }: { outcome: ScoreOutcome | null }) {
  if (!outcome) return <Badge>pending</Badge>;
  return <Badge tone={OUTCOME[outcome].tone}>{OUTCOME[outcome].label}</Badge>;
}

function SampleDetailView({ runId, jobId }: { runId: string; jobId: string }) {
  const { data, isLoading, error } = useRunSample(runId, jobId);
  if (isLoading) return <Spinner />;
  if (error) return <ErrorState error={error} />;
  const s = data!;
  const choices = s.input.choices ?? [];
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <OutcomeBadge outcome={s.outcome} />
        <Badge>{humanize(s.subset ?? "")}</Badge>
        <Badge tone="neutral" className="font-mono">{s.external_id}</Badge>
        {s.finish_reason && <Badge tone="neutral">finish: {s.finish_reason}</Badge>}
        {s.latency_ms !== null && <Badge tone="neutral">{fmtMs(s.latency_ms)}</Badge>}
      </div>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">Question</h3>
        <p className="whitespace-pre-wrap text-stone-900">{s.input.question}</p>
        <ol className="mt-3 space-y-1.5">
          {choices.map((c, i) => {
            const letter = "ABCDEFGHIJ"[i];
            const expected = letter === s.expected_answer;
            const picked = letter === s.extracted_answer;
            return (
              <li
                key={letter}
                className={clsx(
                  "flex gap-2 rounded-lg border px-3 py-2",
                  expected ? "border-emerald-300 bg-emerald-50" : picked ? "border-rose-300 bg-rose-50" : "border-stone-200",
                )}
              >
                <span className="font-semibold">{letter}.</span>
                <span className="flex-1">{c}</span>
                {expected && <span className="text-xs font-semibold text-emerald-700">reference</span>}
                {picked && <span className="text-xs font-semibold text-stone-700">model</span>}
              </li>
            );
          })}
        </ol>
      </section>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">Model output</h3>
        <pre className="code-block">{s.output_text ?? "— no output —"}</pre>
        {s.score_details && <p className="mt-1 text-xs text-stone-500">Extraction method: {String(s.score_details.method ?? "—")}</p>}
      </section>

      {s.request && (
        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">Exact prompt sent</h3>
          <div className="space-y-2">
            {s.request.messages.map((m, i) => (
              <div key={i}>
                <div className="mb-0.5 text-[11px] font-semibold uppercase text-stone-400">{m.role}</div>
                <pre className="code-block max-h-64 overflow-auto">{m.content}</pre>
              </div>
            ))}
          </div>
          <p className="mt-1 font-mono text-xs text-stone-500">{JSON.stringify(s.request.params)}</p>
        </section>
      )}

      {s.attempts.length > 0 && (
        <section>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">Failed attempts</h3>
          <ul className="space-y-1.5">
            {s.attempts.map((a) => (
              <li key={a.attempt} className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-900">
                <span className="font-semibold">#{a.attempt} {a.error_code}</span>
                {a.status_code && ` (HTTP ${a.status_code})`} — {a.error_message}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

export function SampleInspector({ runId, subset, onSubsetChange, subsets }: {
  runId: string;
  subset: string;
  onSubsetChange: (s: string) => void;
  subsets: string[];
}) {
  const [outcome, setOutcome] = useState<ScoreOutcome | "">("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const limit = 25;
  const { data, isLoading, error, isFetching } = useRunSamples(runId, { subset, outcome, search, limit, offset });

  return (
    <div>
      <TableToolbar
        q={search}
        onQ={(v) => {
          setSearch(v);
          setOffset(0);
        }}
        placeholder="Search question text or sample ID"
        summary={isFetching ? "updating…" : undefined}
      >
        {subsets.length > 0 && (
          <SelectControl
            label="Subject"
            className="max-w-[14rem]"
            value={subset}
            onChange={(v) => {
              onSubsetChange(v);
              setOffset(0);
            }}
            options={[{ value: "", label: "All subjects" }, ...subsets.map((x) => ({ value: x, label: humanize(x) }))]}
          />
        )}
        <SelectControl<ScoreOutcome | "">
          label="Outcome"
          value={outcome}
          onChange={(v) => {
            setOutcome(v);
            setOffset(0);
          }}
          options={[{ value: "", label: "All outcomes" }, ...Object.entries(OUTCOME).map(([k, v]) => ({ value: k as ScoreOutcome, label: v.label }))]}
        />
      </TableToolbar>
      {isLoading ? (
        <Spinner />
      ) : error ? (
        <ErrorState error={error} />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Question</th>
                  <th>Subject</th>
                  <th className="text-center">Ref</th>
                  <th className="text-center">Model</th>
                  <th>Outcome</th>
                  <th className="text-right">Latency</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {data!.items.map((r) => (
                  <tr key={r.job_id} className="cursor-pointer" onClick={() => setOpen(r.job_id)}>
                    <td className="max-w-md truncate !whitespace-nowrap" title={r.question ?? ""}>{r.question}</td>
                    <td className="text-xs text-stone-500">{humanize(r.subset ?? "")}</td>
                    <td className="text-center font-semibold">{r.expected_answer}</td>
                    <td className="text-center font-semibold">{r.extracted_answer ?? "—"}</td>
                    <td><OutcomeBadge outcome={r.outcome} />{r.error_code && <span className="ml-1 text-xs text-rose-600">{r.error_code}</span>}</td>
                    <td className="text-right tabular-nums text-xs">{fmtMs(r.latency_ms)}</td>
                  </tr>
                ))}
                {!data!.items.length && (
                  <tr><td colSpan={6} className="py-8 text-center text-stone-500">No samples match these filters.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Pagination total={data!.total} limit={limit} offset={offset} onChange={setOffset} />
        </>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title="Sample detail">
        {open && <SampleDetailView runId={runId} jobId={open} />}
      </Drawer>
    </div>
  );
}
