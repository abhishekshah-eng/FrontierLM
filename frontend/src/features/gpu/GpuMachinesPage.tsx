import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";

import { buttonClass } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { gpuApi } from "@/lib/api/endpoints";

import { acceleratorSummary, ago, bytes, vllmSummary } from "./format";

export function GpuMachinesPage() {
  const navigate = useNavigate();
  const machines = useQuery({
    queryKey: ["gpu", "machines"],
    queryFn: gpuApi.machines,
    refetchInterval: (q) =>
      q.state.data?.some((m) => m.status === "checking") ? 2000 : false,
  });
  const settings = useQuery({
    queryKey: ["gpu", "settings"],
    queryFn: gpuApi.settings,
  });

  const add = (
    <Link to="/gpu/new" className={buttonClass("primary")}>
      <Plus className="h-4 w-4" /> Add machine
    </Link>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="GPU servers"
        description="Machines you connect over SSH. FrontierLM checks what each one can run, then installs vLLM and serves models on it."
        actions={add}
      />
      {machines.isLoading ? (
        <Spinner />
      ) : machines.error ? (
        <ErrorState error={machines.error} />
      ) : !machines.data?.length ? (
        <Card>
          <EmptyState
            title="No machines yet"
            description={
              settings.data
                ? `Connect a machine with ${settings.data.accelerators
                    .filter((a) => !a.fallback)
                    .map((a) => a.label.split(" (")[0])
                    .join(
                      ", ",
                    )} accelerators, or a CPU-only one for small models.`
                : "Connect a machine over SSH to get started."
            }
            action={add}
          />
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th>Machine</th>
                <th>Accelerators</th>
                <th className="text-right">Memory</th>
                <th>Runtime</th>
                <th>vLLM found</th>
                <th>Status</th>
                <th>Last checked</th>
              </tr>
            </thead>
            <tbody>
              {machines.data.map((m) => (
                <tr
                  key={m.id}
                  className="cursor-pointer"
                  onClick={() => navigate(`/gpu/${m.id}`)}
                >
                  <td>
                    <Link
                      to={`/gpu/${m.id}`}
                      className="font-medium text-stone-900 hover:text-brand-700"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {m.name}
                    </Link>
                    <div className="font-mono text-xs text-stone-500">
                      {m.username}@{m.host}
                      {m.port !== settings.data?.ssh_port && `:${m.port}`}
                    </div>
                  </td>
                  <td>{acceleratorSummary(m)}</td>
                  <td className="text-right tabular-nums">
                    {bytes(m.facts.accelerator_memory_total)}
                  </td>
                  <td>
                    {m.facts.runtimes?.map((r) => r.text).join(", ") || "—"}
                  </td>
                  <td>{vllmSummary(m)}</td>
                  <td>
                    <StatusBadge status={m.status} />
                  </td>
                  <td className="text-stone-500">{ago(m.last_checked_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
