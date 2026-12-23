import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { buttonClass } from "@/components/ui/Button";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { useExperiments } from "@/hooks/queries";
import { fmtAgo, fmtDateTime, matchesQuery } from "@/lib/format";

export function ExperimentsPage() {
  const navigate = useNavigate();
  const { data, isLoading, error } = useExperiments();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const all = useMemo(() => data ?? [], [data]);
  const rows = all.filter((e) => (!status || e.status === status) && matchesQuery(q, e.name, e.dataset, e.models.join(" "), e.status));
  const statuses = [...new Set(all.map((e) => e.status))].sort();

  return (
    <>
      <PageHeader
        title="Benchmark experiments"
        meta={
          <MetaLine
            items={[
              [all.length, "experiments"],
              [all.filter((e) => e.status === "running").length, "running"],
              [new Set(all.map((e) => e.dataset)).size, "datasets"],
            ]}
          />
        }
        description="An experiment freezes one dataset version, one prompt version and a protocol, and runs it against one or more model targets."
        actions={
          <Link to="/experiments/new" className={buttonClass("primary")}>
            <Plus className="h-4 w-4" /> New experiment
          </Link>
        }
      />
      <div className="overflow-hidden rounded-lg border border-line bg-white">
        <TableToolbar q={q} onQ={setQ} placeholder="Search experiments, datasets or models" shortcut>
          <SelectControl
            label="Status"
            value={status}
            onChange={setStatus}
            options={[{ value: "", label: "All statuses" }, ...statuses.map((s) => ({ value: s, label: s[0].toUpperCase() + s.slice(1) }))]}
          />
        </TableToolbar>
        {isLoading ? (
          <Spinner />
        ) : error ? (
          <ErrorState error={error} />
        ) : !all.length ? (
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
              <tbody>
                {rows.map((e) => (
                  <tr key={e.id} className="cursor-pointer" onClick={() => navigate(`/experiments/${e.id}`)}>
                    <td className="font-medium text-stone-900">{e.name}</td>
                    <td>
                      <StatusBadge status={e.status} />
                    </td>
                    <td>{e.dataset}</td>
                    <td className="max-w-xs truncate" title={e.models.join(", ")}>
                      {e.models.join(", ")}
                    </td>
                    <td className="text-xs text-stone-500" title={fmtDateTime(e.created_at)}>
                      {fmtAgo(e.created_at)}
                    </td>
                    <td className="text-xs text-stone-500">{fmtDateTime(e.finished_at)}</td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={6} className="py-12 text-center text-sm text-stone-500">
                      No experiments match.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
