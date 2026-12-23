import { Link } from "react-router-dom";

import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useExperiments } from "@/hooks/queries";
import { fmtDateTime } from "@/lib/format";

export function ExperimentsPage() {
  const { data, isLoading, error } = useExperiments();
  return (
    <>
      <PageHeader
        eyebrow="Experiments"
        title="Benchmark experiments"
        description="An experiment freezes one dataset version, one prompt version and a protocol, and runs it against one or more model targets."
        actions={
          <Link to="/experiments/new" className="rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-700">
            New experiment
          </Link>
        }
      />
      <Card>
        {isLoading ? (
          <Spinner />
        ) : error ? (
          <ErrorState error={error} />
        ) : !data?.length ? (
          <EmptyState title="No experiments yet" action={<Link className="link" to="/experiments/new">Create your first experiment →</Link>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Dataset</th>
                  <th>Models</th>
                  <th>Created</th>
                  <th>Finished</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.map((e) => (
                  <tr key={e.id}>
                    <td>
                      <Link to={`/experiments/${e.id}`} className="font-semibold text-slate-900 hover:text-brand-700">
                        {e.name}
                      </Link>
                    </td>
                    <td><StatusBadge status={e.status} /></td>
                    <td>{e.dataset}</td>
                    <td className="max-w-xs truncate" title={e.models.join(", ")}>{e.models.join(", ")}</td>
                    <td className="text-xs">{fmtDateTime(e.created_at)}</td>
                    <td className="text-xs">{fmtDateTime(e.finished_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
