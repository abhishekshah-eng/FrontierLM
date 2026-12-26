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
import { VllmFoundCard } from "./VllmSection";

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
  const [reviewKey, setReviewKey] = useState(false);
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
          action={
            check.error.includes("host key") ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setReviewKey(true)}
              >
                Review new host key
              </Button>
            ) : undefined
          }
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
      <VllmFoundCard machine={m} />
      <ConnectionCard machine={m} onReviewKey={() => setReviewKey(true)} />
      {reviewKey && (
        <HostKeyDialog
          machine={m}
          onClose={() => setReviewKey(false)}
          onTrusted={refresh}
        />
      )}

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

function ConnectionCard({
  machine: m,
  onReviewKey,
}: {
  machine: GpuMachine;
  onReviewKey: () => void;
}) {
  const rows: [string, React.ReactNode][] = [
    [
      "Host key",
      <span>
        <span className="break-all font-mono text-xs">
          {m.host_key_fingerprint}
        </span>
        <button
          className="ml-3 text-xs text-brand-700 hover:underline"
          onClick={onReviewKey}
        >
          Check for a new key
        </button>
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

function HostKeyDialog({
  machine: m,
  onClose,
  onTrusted,
}: {
  machine: GpuMachine;
  onClose: () => void;
  onTrusted: () => void;
}) {
  const scan = useQuery({
    queryKey: ["gpu", "scan", m.id],
    queryFn: () => gpuApi.scan(m.host, m.port),
    retry: false,
    gcTime: 0,
  });
  const trust = useMutation({
    mutationFn: (key: string) => gpuApi.trustHostKey(m.id, key),
    onSuccess: () => {
      onTrusted();
      onClose();
    },
  });
  const current = scan.data;
  const same = current?.fingerprint === m.host_key_fingerprint;
  return (
    <Dialog open onClose={onClose} title="Host key">
      {scan.isLoading ? (
        <Spinner label="Reading the machine's key…" />
      ) : scan.error ? (
        <p className="text-sm text-rose-700">{(scan.error as Error).message}</p>
      ) : current ? (
        <div className="space-y-4 text-sm">
          <dl className="grid gap-2 sm:grid-cols-[110px_1fr]">
            <dt className="text-stone-500">Trusted</dt>
            <dd className="break-all font-mono text-xs">
              {m.host_key_fingerprint}
            </dd>
            <dt className="text-stone-500">Machine now</dt>
            <dd className="break-all font-mono text-xs">
              {current.fingerprint}
            </dd>
          </dl>
          {same ? (
            <p className="text-emerald-700">
              The machine still presents the key you trusted.
            </p>
          ) : (
            <p className="text-amber-800">
              The key changed. Trust the new one only if this machine was
              rebuilt or reinstalled: otherwise something else may be answering
              at {m.host}.
            </p>
          )}
          {trust.error && (
            <p className="text-rose-700">{(trust.error as Error).message}</p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose}>
              Close
            </Button>
            {!same && (
              <Button
                variant="primary"
                disabled={trust.isPending}
                onClick={() => trust.mutate(current.public_key)}
              >
                {trust.isPending ? "Signing in…" : "Trust new key"}
              </Button>
            )}
          </div>
        </div>
      ) : null}
    </Dialog>
  );
}
