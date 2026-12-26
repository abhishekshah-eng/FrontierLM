import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  MinusCircle,
  RefreshCw,
  Trash2,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Notice } from "@/components/ui/Notice";
import { PageHeader } from "@/components/ui/PageHeader";
import { StatTile } from "@/components/ui/StatTile";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { gpuApi } from "@/lib/api/endpoints";
import type { CheckStep, GpuMachine } from "@/lib/api/types";

import { ago, bytes, familySummary } from "./format";

const STEP_ICON = {
  pass: <CheckCircle2 className="h-4 w-4 text-emerald-600" />,
  warn: <AlertTriangle className="h-4 w-4 text-amber-600" />,
  fail: <XCircle className="h-4 w-4 text-rose-600" />,
  skip: <MinusCircle className="h-4 w-4 text-stone-400" />,
};

function stepIcon(s: CheckStep) {
  return s.status === "fail" && s.severity === "info"
    ? STEP_ICON.skip
    : STEP_ICON[s.status];
}

export function MachineDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const machine = useQuery({
    queryKey: ["gpu", "machine", id],
    queryFn: () => gpuApi.machine(id),
    refetchInterval: (q) =>
      q.state.data?.status === "checking" ? 1500 : false,
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["gpu", "machine", id] });
    qc.invalidateQueries({ queryKey: ["gpu", "machines"] });
  };
  const recheck = useMutation({
    mutationFn: () => gpuApi.recheck(id),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => gpuApi.remove(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["gpu", "machines"] });
      navigate("/gpu");
    },
  });

  if (machine.isLoading) return <Spinner />;
  if (machine.error || !machine.data)
    return <ErrorState error={machine.error} />;
  const m = machine.data;
  const check = m.latest_check;
  const checking = m.status === "checking";

  return (
    <div className="space-y-6">
      <PageHeader
        title={m.name}
        meta={
          <div className="flex items-center gap-2 text-sm">
            <StatusBadge status={m.status} />
            <span className="font-mono text-xs text-stone-500">
              {m.username}@{m.host}:{m.port}
            </span>
          </div>
        }
        actions={
          <div className="flex gap-2">
            <Button
              variant="secondary"
              disabled={checking || recheck.isPending}
              onClick={() => recheck.mutate()}
            >
              <RefreshCw
                className={checking ? "h-4 w-4 animate-spin" : "h-4 w-4"}
              />{" "}
              {checking ? "Checking…" : "Check again"}
            </Button>
            <Button variant="danger" onClick={() => setConfirmDelete(true)}>
              <Trash2 className="h-4 w-4" /> Remove
            </Button>
          </div>
        }
      />

      {m.status === "unreachable" && check?.error && (
        <Notice
          icon={<XCircle className="h-4 w-4" />}
          label="Couldn't connect"
          tone="amber"
        >
          {check.error}
        </Notice>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          label="Accelerators"
          value={m.facts.device_count ?? "—"}
          hint={
            m.facts.accelerators?.map((f) => f.label).join(", ") ||
            (checking ? "Checking…" : "Not checked")
          }
        />
        <StatTile
          label="Accelerator memory"
          value={bytes(m.facts.accelerator_memory_total)}
          hint={
            m.facts.accelerator_memory_free != null
              ? `${bytes(m.facts.accelerator_memory_free)} free`
              : " "
          }
        />
        <StatTile
          label="Disk free"
          value={bytes(m.facts.disk_free)}
          hint={<span className="font-mono">{m.workspace}</span>}
        />
        <StatTile
          label="vLLM found"
          value={m.facts.vllm_installs?.length ?? "—"}
          hint={
            m.facts.servers?.length
              ? `${m.facts.servers.length} server running`
              : "installs on this machine"
          }
        />
      </div>

      <CheckCard machine={m} />
      <AcceleratorsCard machine={m} />
      <VllmCard machine={m} />
      <ConnectionCard machine={m} />

      <Dialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title={`Remove ${m.name}?`}
      >
        <p className="text-sm text-stone-600">
          FrontierLM forgets this machine and its stored SSH secret. Nothing on
          the machine is changed or deleted.
        </p>
        {remove.error && (
          <p className="mt-2 text-sm text-rose-700">
            {String((remove.error as Error).message)}
          </p>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Remove machine
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

function CheckCard({ machine: m }: { machine: GpuMachine }) {
  const check = m.latest_check;
  const running =
    check && (check.status === "queued" || check.status === "running");
  return (
    <Card>
      <CardHeader
        title="Machine check"
        subtitle={
          running
            ? "Running now: results appear as each step finishes."
            : check?.finished_at
              ? `Checked ${ago(check.finished_at)}.`
              : "Not checked yet."
        }
      />
      {check?.steps.length || running ? (
        <table className="table-base">
          <thead>
            <tr>
              <th className="w-8" />
              <th>Check</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {check?.steps.map((s) => (
              <tr key={s.id}>
                <td>{stepIcon(s)}</td>
                <td className="font-medium text-stone-900">{s.label}</td>
                <td className="whitespace-normal">
                  <div
                    className={
                      s.status === "skip" ? "text-stone-400" : undefined
                    }
                  >
                    {s.summary}
                  </div>
                  {s.fix && (
                    <div className="mt-1 text-xs text-amber-800">{s.fix}</div>
                  )}
                </td>
              </tr>
            ))}
            {running && (
              <tr>
                <td>
                  <Loader2 className="h-4 w-4 animate-spin text-brand-600" />
                </td>
                <td colSpan={2} className="text-stone-500">
                  {check?.status === "queued"
                    ? "Waiting for a worker…"
                    : "Checking…"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      ) : null}
    </Card>
  );
}

function AcceleratorsCard({ machine: m }: { machine: GpuMachine }) {
  const families = m.facts.accelerators ?? [];
  if (!families.length) return null;
  return (
    <Card className="overflow-x-auto">
      <CardHeader
        title="Accelerators"
        subtitle={families.map(familySummary).join("; ")}
      />
      <table className="table-base">
        <thead>
          <tr>
            <th>#</th>
            <th>Device</th>
            <th>Type</th>
            <th className="text-right">Memory</th>
            <th className="text-right">Free</th>
            <th>Precision</th>
            <th>Details</th>
          </tr>
        </thead>
        <tbody>
          {families.flatMap((f) =>
            f.devices.map((d) => (
              <tr key={`${f.id}-${d.index}`}>
                <td className="tabular-nums text-stone-500">{d.index}</td>
                <td className="font-medium text-stone-900">{d.name}</td>
                <td>{f.label}</td>
                <td className="text-right tabular-nums">
                  {bytes(d.memory_total)}
                </td>
                <td className="text-right tabular-nums">
                  {bytes(d.memory_free)}
                </td>
                <td>
                  <div className="flex gap-1">
                    {d.features.map((x) => (
                      <Badge key={x}>{x}</Badge>
                    ))}
                  </div>
                </td>
                <td className="text-xs text-stone-500">
                  {[
                    d.compute_capability != null &&
                      `compute ${d.compute_capability}`,
                    d.arch,
                    d.driver && `driver ${d.driver}`,
                  ]
                    .filter(Boolean)
                    .join(" · ") || "—"}
                </td>
              </tr>
            )),
          )}
        </tbody>
      </table>
    </Card>
  );
}

function VllmCard({ machine: m }: { machine: GpuMachine }) {
  if (!m.last_checked_at) return null;
  const installs = m.facts.vllm_installs ?? [];
  const servers = m.facts.servers ?? [];
  const methods = m.facts.install_methods ?? [];
  return (
    <Card className="overflow-x-auto">
      <CardHeader
        title="vLLM on this machine"
        subtitle="Installs FrontierLM found. They can be reused as they are, or a new version installed alongside; nothing existing is changed."
      />
      {installs.length ? (
        <table className="table-base">
          <thead>
            <tr>
              <th>Version</th>
              <th>Installed as</th>
              <th>Where</th>
            </tr>
          </thead>
          <tbody>
            {installs.map((i) => (
              <tr key={`${i.method}-${i.image ?? i.python}-${i.version}`}>
                <td className="font-medium text-stone-900">{i.version}</td>
                <td>
                  {i.method === "docker" ? "Docker image" : "Python package"}
                </td>
                <td className="font-mono text-xs text-stone-600">
                  {i.method === "docker" ? `${i.image}:${i.version}` : i.python}
                  {i.size && (
                    <span className="ml-2 text-stone-400">{i.size}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="px-5 py-4 text-sm text-stone-500">
          No vLLM found. FrontierLM can install one.
        </p>
      )}
      {servers.length > 0 && (
        <div className="border-t border-line px-5 py-4 text-sm">
          <div className="mb-2 font-medium text-stone-900">Already running</div>
          <ul className="space-y-1 font-mono text-xs text-stone-600">
            {servers.map((s) => (
              <li key={s.id}>
                {s.kind === "docker"
                  ? `${s.name || s.id} · ${s.image}`
                  : `pid ${s.id} · ${s.command}`}
                {s.ports && (
                  <span className="text-stone-400"> · {s.ports}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {methods.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-t border-line px-5 py-4 text-sm">
          <span className="text-stone-500">Install options:</span>
          {methods.map((x) => (
            <Badge
              key={x.id}
              tone={
                x.available
                  ? x.id === m.facts.recommended_install
                    ? "green"
                    : "neutral"
                  : "neutral"
              }
              title={
                x.missing.length ? `Needs: ${x.missing.join(", ")}` : undefined
              }
            >
              {x.label}
              {x.id === m.facts.recommended_install && " · recommended"}
              {!x.available && " · unavailable"}
            </Badge>
          ))}
        </div>
      )}
    </Card>
  );
}

function ConnectionCard({ machine: m }: { machine: GpuMachine }) {
  const rows: [string, React.ReactNode][] = [
    [
      "Host key",
      <span className="break-all font-mono text-xs">
        {m.host_key_fingerprint}
      </span>,
    ],
    [
      "Signs in with",
      m.auth_method === "key" ? (
        <span>
          SSH key{" "}
          <span className="ml-1 break-all font-mono text-xs text-stone-500">
            {m.key_fingerprint}
          </span>
        </span>
      ) : (
        "Password"
      ),
    ],
    ["Workspace", <span className="font-mono text-xs">{m.workspace}</span>],
    [
      "System",
      [
        m.facts.os,
        m.facts.cpu_model,
        m.facts.memory_total && `${bytes(m.facts.memory_total)} RAM`,
      ]
        .filter(Boolean)
        .join(" · ") || "—",
    ],
    ["Added", new Date(m.created_at).toLocaleString()],
  ];
  return (
    <Card>
      <CardHeader title="Connection" />
      <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-[140px_1fr]">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-stone-500">{k}</dt>
            <dd className="min-w-0 text-stone-900">{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
