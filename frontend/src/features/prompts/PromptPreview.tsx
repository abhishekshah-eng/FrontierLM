import { useQuery } from "@tanstack/react-query";
import { Shuffle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Card, CardHeader } from "@/components/ui/Card";
import { inputClass } from "@/components/ui/Field";
import { Spinner } from "@/components/ui/States";
import { useDatasets, useDatasetSamples } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { promptsApi } from "@/lib/api/endpoints";
import type { Dataset } from "@/lib/api/types";

const latestReady = (d: Dataset) =>
  [...d.versions]
    .filter((v) => v.status === "ready")
    .sort((a, b) => b.version - a.version)[0];

/** Renders the editor's (unsaved) text against a real dataset record, so you see what the model gets. */
export function PromptPreview({
  system,
  user,
  shots,
  taskType,
}: {
  system: string;
  user: string;
  shots: number;
  taskType: string;
}) {
  const datasets = useDatasets();
  const ready = useMemo(
    () => (datasets.data ?? []).filter((d) => latestReady(d)),
    [datasets.data],
  );
  const [slug, setSlug] = useState("");
  const [index, setIndex] = useState(0);

  // Default to a dataset of the prompt's task type.
  useEffect(() => {
    if (!ready.length) return;
    if (!slug || !ready.some((d) => d.slug === slug)) {
      setSlug((ready.find((d) => d.task_type === taskType) ?? ready[0]).slug);
      setIndex(0);
    }
  }, [ready, taskType]); // eslint-disable-line react-hooks/exhaustive-deps

  const dataset = ready.find((d) => d.slug === slug);
  const samples = useDatasetSamples(
    slug,
    dataset ? latestReady(dataset)?.version : undefined,
    { limit: 25 },
  );
  const items = samples.data?.items ?? [];
  const sample = items[index % Math.max(items.length, 1)];

  // Debounce a string: a fresh object every render would restart the timer forever.
  const key = useDebounced(
    JSON.stringify({ system, user, shots, sample: sample?.id ?? null }),
    350,
  );
  const draft = useMemo(
    () =>
      JSON.parse(key) as {
        system: string;
        user: string;
        shots: number;
        sample: string | null;
      },
    [key],
  );
  const render = useQuery({
    queryKey: ["prompt-render", draft],
    queryFn: () =>
      promptsApi.render({
        system_prompt: draft.system || null,
        user_template: draft.user,
        sample_id: draft.sample ?? undefined,
        num_shots: draft.shots,
      }),
    enabled: !!draft.user.trim() && !!draft.sample,
    placeholderData: (prev) => prev,
  });

  return (
    <Card>
      <CardHeader
        title="Preview"
        subtitle="What the model receives for one real record. Updates as you type."
      />
      <div className="space-y-3 border-b border-line p-5">
        <select
          aria-label="Dataset"
          className={`${inputClass} w-full`}
          value={slug}
          onChange={(e) => {
            setSlug(e.target.value);
            setIndex(0);
          }}
        >
          {!ready.length && <option value="">No datasets yet</option>}
          {ready.map((d) => (
            <option key={d.slug} value={d.slug}>
              {d.name}
            </option>
          ))}
        </select>
        <div className="flex gap-2">
          <select
            aria-label="Record"
            className={`${inputClass} min-w-0 flex-1 font-mono`}
            value={index}
            onChange={(e) => setIndex(Number(e.target.value))}
          >
            {items.map((s, i) => (
              <option key={s.id} value={i}>
                {s.split}:{s.external_id}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="inline-flex h-10 items-center gap-1.5 rounded-md border border-stone-300 bg-white px-3 text-sm text-stone-700 hover:border-stone-400"
            onClick={() =>
              setIndex(Math.floor(Math.random() * Math.max(items.length, 1)))
            }
            disabled={!items.length}
            title="Another record"
          >
            <Shuffle className="h-4 w-4" />
          </button>
        </div>
      </div>
      <div className="space-y-3 p-5">
        {!user.trim() ? (
          <p className="text-sm text-stone-500">
            Write a user template to see the preview.
          </p>
        ) : render.isLoading || samples.isLoading ? (
          <Spinner label="Rendering…" />
        ) : render.data?.error ? (
          <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">
            {render.data.error}
          </p>
        ) : !sample ? (
          <p className="text-sm text-stone-500">
            Pick a dataset to render the prompt with one of its records.
          </p>
        ) : (
          render.data?.messages.map((m, i) => (
            <div key={i}>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-stone-500">
                {m.role}
              </div>
              <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-subtle p-3 font-mono text-xs leading-relaxed text-stone-800">
                {m.content}
              </pre>
            </div>
          ))
        )}
        {render.error && (
          <p className="text-sm text-rose-700">
            {(render.error as Error).message}
          </p>
        )}
      </div>
    </Card>
  );
}
