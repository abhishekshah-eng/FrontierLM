import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { useBenchmarks } from "@/hooks/queries";
import { humanize } from "@/lib/format";

export function BenchmarksPage() {
  const { data, isLoading, error } = useBenchmarks();
  return (
    <>
      <PageHeader
        eyebrow="Benchmarks directory"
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
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {data.map((b) => (
            <Link
              key={b.slug}
              to={`/benchmarks/${b.slug}`}
              className="group flex flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-brand-300 hover:shadow"
            >
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-bold text-slate-900 group-hover:text-brand-700">{b.name}</h2>
                <Badge tone="brand">{humanize(b.category)}</Badge>
              </div>
              <p className="mt-2 line-clamp-3 flex-1 text-sm text-slate-600">{b.description}</p>
              <div className="mt-4 border-t border-slate-100 pt-3">
                <div className="text-xs text-slate-500">
                  {b.num_models} model{b.num_models === 1 ? "" : "s"} evaluated · {humanize(b.task_type)}
                </div>
                {b.top_model && (
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <span className="truncate text-sm font-medium text-slate-800">🏆 {b.top_model}</span>
                    <ScoreBar score={b.top_score} width="w-20" size="sm" />
                  </div>
                )}
              </div>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}
