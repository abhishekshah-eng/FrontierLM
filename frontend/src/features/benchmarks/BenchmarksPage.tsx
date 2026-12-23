import { useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { SearchInput } from "@/components/ui/SearchInput";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { useBenchmarks } from "@/hooks/queries";
import { humanize, matchesQuery } from "@/lib/format";

export function BenchmarksPage() {
  const { data, isLoading, error } = useBenchmarks();
  const [q, setQ] = useState("");
  const shown = (data ?? []).filter((b) => matchesQuery(q, b.name, b.slug, b.category, b.task_type, b.top_model));
  return (
    <>
      <PageHeader
        title="Benchmarks"
        description="Every benchmark we run, with its task type, category and current leader. More public benchmarks (GSM8K, GPQA, HumanEval…) plug in as new dataset loaders."
      />
      {isLoading ? (
        <Spinner />
      ) : error ? (
        <ErrorState error={error} />
      ) : !data?.length ? (
        <EmptyState title="No benchmarks yet" description="Import a dataset to create a benchmark." action={<Link className="link" to="/datasets">Go to datasets →</Link>} />
      ) : (
        <>
        <SearchInput className="mb-5" value={q} onChange={setQ} placeholder="Search benchmarks, categories or task types" />
        {!shown.length && <p className="py-10 text-center text-sm text-stone-500">No benchmarks match.</p>}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {shown.map((b) => (
            <Link
              key={b.slug}
              to={`/benchmarks/${b.slug}`}
              className="group flex flex-col rounded-lg border border-line bg-white p-5 transition hover:border-stone-400"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-bold text-stone-900 group-hover:text-brand-700">{b.name}</h2>
                <Badge tone="brand">{humanize(b.category)}</Badge>
              </div>
              <p className="mt-2 line-clamp-3 flex-1 text-sm text-stone-600">{b.description}</p>
              <div className="mt-4 border-t border-stone-100 pt-3">
                <div className="text-xs text-stone-500">
                  {b.num_models} model{b.num_models === 1 ? "" : "s"} evaluated · {humanize(b.task_type)}
                </div>
                {b.top_model && (
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <span className="truncate text-sm font-medium text-stone-800">🏆 {b.top_model}</span>
                    <ScoreBar score={b.top_score} width="w-20" size="sm" />
                  </div>
                )}
              </div>
            </Link>
          ))}
        </div>
        </>
      )}
    </>
  );
}
