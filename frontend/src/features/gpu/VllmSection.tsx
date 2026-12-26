import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Download } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, inputClass } from "@/components/ui/Field";
import { Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { gpuApi } from "@/lib/api/endpoints";
import type {
  GpuMachine,
  InstallMethodOption,
  VllmInstall,
  VllmInstallJob,
} from "@/lib/api/types";

const ACTIVE = ["queued", "running", "cancelling"];
const OTHER = "__other__";
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export interface Row {
  key: string;
  version: string;
  method: "docker" | "python";
  where: string;
  size?: string | null;
  status: string;
  job?: VllmInstallJob;
}

function foundBy(job: VllmInstallJob, i: VllmInstall): boolean {
  if (job.method !== i.method) return false;
  if (i.method === "docker") return `${i.image}:${i.tag ?? i.version}` === job.target;
  return !!i.python?.endsWith(job.target.replace(/^~/, "") + "/bin/python");
}

function rowsFor(m: GpuMachine, jobs: VllmInstallJob[]): Row[] {
  const visible = jobs.filter((j) => j.status !== "removed");
  const found = m.facts.vllm_installs ?? [];
  // A later check that no longer finds the install means it was deleted on the machine.
  const gone = (j: VllmInstallJob) =>
    !!m.last_checked_at && !!j.finished_at && m.last_checked_at > j.finished_at && !found.some((i) => foundBy(j, i));
  const rows: Row[] = visible.map((j) => ({
    key: j.id,
    version: j.version,
    method: j.method,
    where: j.target,
    status: j.status === "completed" ? (gone(j) ? "missing" : "installed") : j.status,
    job: j,
  }));
  for (const i of found) {
    if (visible.some((j) => j.status === "completed" && foundBy(j, i)))
      continue;
    rows.push({
      key: `${i.method}-${i.image ?? i.python}-${i.version}`,
      version: i.version,
      method: i.method,
      where:
        i.method === "docker" ? `${i.image}:${i.tag ?? i.version}` : (i.python ?? ""),
      size: i.size,
      status: "found",
    });
  }
  return rows;
}

function useInstalls(m: GpuMachine) {
  const qc = useQueryClient();
  const jobs = useQuery({
    queryKey: ["gpu", "installs", m.id],
    queryFn: () => gpuApi.installs(m.id),
    refetchInterval: (q) =>
      q.state.data?.some((j) => ACTIVE.includes(j.status)) ? 2000 : false,
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["gpu", "installs", m.id] });
    qc.invalidateQueries({ queryKey: ["gpu", "machine", m.id] });
    qc.invalidateQueries({ queryKey: ["gpu", "machines"] });
  };
  // The machine is rechecked after an install, so refresh it once the job ends.
  const prevActive = useRef(false);
  const active = !!jobs.data?.some((j) => ACTIVE.includes(j.status));
  useEffect(() => {
    if (prevActive.current && !active) refresh();
    prevActive.current = active;
  });
  return { jobs, refresh, rows: rowsFor(m, jobs.data ?? []) };
}

export const usableVllm = (r: Row) => r.status === "installed" || r.status === "found";

function ServersList({ machine: m }: { machine: GpuMachine }) {
  const servers = m.facts.servers ?? [];
  if (!servers.length) return null;
  return (
    <div className="border-t border-line px-5 py-4 text-sm">
      <div className="mb-2 font-medium text-stone-900">Already running</div>
      <ul className="space-y-1 font-mono text-xs text-stone-600">
        {servers.map((s) => (
          <li key={s.id}>
            {s.kind === "docker" ? `${s.name || s.id} · ${s.image}` : `pid ${s.id} · ${s.command}`}
            {s.ports && <span className="text-stone-400"> · {s.ports}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Read-only: what the check found. Installing happens in the setup on the Models page. */
export function VllmFoundCard({ machine: m }: { machine: GpuMachine }) {
  const rows = useInstalls(m).rows.filter(usableVllm);
  if (!m.last_checked_at) return null;
  return (
    <Card className="overflow-x-auto">
      <CardHeader
        title="vLLM on this machine"
        subtitle="Found by the last check. Install or pick a version when you set up a model."
        actions={
          <Link to={`/models?tab=gpu&machine=${m.id}`} className="text-sm font-medium text-brand-700 hover:underline">
            Set up a model on this machine →
          </Link>
        }
      />
      {rows.length ? (
        <table className="table-base">
          <thead>
            <tr>
              <th>Version</th>
              <th>Installed as</th>
              <th>Where</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td className="font-medium text-stone-900">{r.version}</td>
                <td>{r.method === "docker" ? "Docker image" : "Python environment"}</td>
                <td className="font-mono text-xs text-stone-600">
                  {r.where}
                  {r.size && <span className="ml-2 text-stone-400">{r.size}</span>}
                </td>
                <td>
                  <StatusBadge status={r.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="px-5 py-4 text-sm text-stone-500">No vLLM on this machine yet.</p>
      )}
      <ServersList machine={m} />
    </Card>
  );
}

/** Setup step: pick a vLLM that's on the machine, or install one. */
export function VllmPicker({
  machine: m,
  selected,
  onSelect,
}: {
  machine: GpuMachine;
  selected: string | null;
  onSelect: (key: string | null) => void;
}) {
  const { rows, refresh } = useInstalls(m);
  const [installing, setInstalling] = useState(false);
  const [logFor, setLogFor] = useState<string | null>(null);
  const cancel = useMutation({ mutationFn: gpuApi.cancelInstall, onSuccess: refresh });
  const remove = useMutation({
    mutationFn: gpuApi.removeInstall,
    onSuccess: (j) => {
      if (selected === j.id) onSelect(null);
      refresh();
    },
  });

  const usable = rows.filter(usableVllm);
  useEffect(() => {
    if (!selected && usable.length === 1) onSelect(usable[0].key);
  }, [selected, usable, onSelect]);

  return (
    <>
      {rows.length ? (
        <table className="table-base">
          <thead>
            <tr>
              <th className="w-10" />
              <th>Version</th>
              <th>Installed as</th>
              <th>Where</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const pickable = usableVllm(r);
              return (
                <tr
                  key={r.key}
                  className={clsx(pickable && "cursor-pointer", selected === r.key && "bg-brand-50/50")}
                  onClick={() => pickable && onSelect(r.key)}
                >
                  <td>
                    <input
                      type="radio"
                      name={`vllm-${m.id}`}
                      aria-label={`Use vLLM ${r.version}`}
                      disabled={!pickable}
                      checked={selected === r.key}
                      onChange={() => onSelect(r.key)}
                    />
                  </td>
                  <td className="font-medium text-stone-900">{r.version}</td>
                  <td>{r.method === "docker" ? "Docker image" : "Python environment"}</td>
                  <td className="font-mono text-xs text-stone-600">
                    {r.where}
                    {r.size && <span className="ml-2 text-stone-400">{r.size}</span>}
                  </td>
                  <td>
                    <span
                      title={
                        r.status === "found"
                          ? "Already on the machine: FrontierLM doesn't change it"
                          : r.status === "missing"
                            ? "The last check didn't find it: it was removed on the machine. Install it again."
                            : (r.job?.error ?? undefined)
                      }
                    >
                      <StatusBadge status={r.status} />
                    </span>
                  </td>
                  <td className="text-right" onClick={(e) => e.stopPropagation()}>
                    {r.job && (
                      <div className="flex justify-end gap-3 text-sm">
                        <button className="text-brand-700 hover:underline" onClick={() => setLogFor(r.job!.id)}>
                          Log
                        </button>
                        {r.job.status === "running" && (
                          <button className="text-rose-700 hover:underline" onClick={() => cancel.mutate(r.job!.id)}>
                            Cancel
                          </button>
                        )}
                        {["completed", "failed", "cancelled"].includes(r.job.status) && (
                          <button
                            className="text-stone-500 hover:text-rose-700 hover:underline disabled:opacity-50"
                            disabled={remove.isPending}
                            onClick={() => remove.mutate(r.job!.id)}
                          >
                            Remove
                          </button>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className="px-5 py-4 text-sm text-stone-500">No vLLM on this machine yet: install one to continue.</p>
      )}
      {remove.error && <p className="px-5 pb-3 text-sm text-rose-700">{message(remove.error)}</p>}
      <div className="flex items-center justify-between gap-3 border-t border-line px-5 py-3">
        <span className="text-xs text-stone-500">
          Installs found on the machine are reused as they are. New versions install alongside them.
        </span>
        <Button variant={usable.length ? "secondary" : "primary"} size="sm" onClick={() => setInstalling(true)}>
          <Download className="h-4 w-4" /> Install {usable.length ? "another version" : "vLLM"}
        </Button>
      </div>
      <ServersList machine={m} />
      {installing && (
        <InstallDialog
          machine={m}
          onClose={() => setInstalling(false)}
          onStarted={(id) => {
            setInstalling(false);
            refresh();
            setLogFor(id);
          }}
        />
      )}
      {logFor && <InstallLog id={logFor} onClose={() => setLogFor(null)} onChange={refresh} />}
    </>
  );
}

function InstallDialog({
  machine: m,
  onClose,
  onStarted,
}: {
  machine: GpuMachine;
  onClose: () => void;
  onStarted: (id: string) => void;
}) {
  const options = useQuery({
    queryKey: ["gpu", "install-options", m.id],
    queryFn: () => gpuApi.installOptions(m.id),
  });
  const [methodId, setMethodId] = useState<string | null>(null);
  const [choice, setChoice] = useState("");
  const [custom, setCustom] = useState("");

  const methods = options.data?.methods ?? [];
  const method: InstallMethodOption | undefined =
    methods.find((x) => x.id === methodId) ??
    methods.find((x) => x.recommended) ??
    methods.find((x) => x.available);
  useEffect(() => {
    setChoice(method?.versions[0]?.tag ?? OTHER);
    setCustom("");
  }, [method?.id, method?.versions]);

  const tag = choice === OTHER ? custom.trim() : choice;
  const shown = method?.versions.find((v) => v.tag === tag)?.version ?? tag;
  const where = useMemo(() => {
    if (!method || !tag) return null;
    return method.id === "docker"
      ? `docker pull ${method.target}:${tag}`
      : `${(method.target ?? "").replace("<version>", tag)}`;
  }, [method, tag]);

  const start = useMutation({
    mutationFn: () => gpuApi.install(m.id, method!.id, tag),
    onSuccess: (j) => onStarted(j.id),
  });

  return (
    <Dialog open onClose={onClose} title="Install vLLM">
      {options.isLoading ? (
        <Spinner label="Loading published versions…" />
      ) : options.error ? (
        <p className="text-sm text-rose-700">{message(options.error)}</p>
      ) : (
        <div className="space-y-5">
          <p className="text-sm text-stone-600">
            For{" "}
            <span className="font-medium text-stone-900">
              {options.data?.accelerator.label}
            </span>{" "}
            on {m.name}.
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            {methods.map((x) => (
              <button
                key={x.id}
                disabled={!x.available}
                onClick={() => setMethodId(x.id)}
                className={clsx(
                  "rounded-lg border p-3 text-left text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-60",
                  method?.id === x.id
                    ? "border-brand-600 ring-1 ring-brand-600"
                    : "border-line hover:border-stone-400",
                )}
              >
                <div className="flex items-center justify-between gap-2 font-medium text-stone-900">
                  {x.label}
                  {x.recommended && <Badge tone="green">recommended</Badge>}
                </div>
                <div className="mt-1 text-xs text-stone-500">
                  {x.available ? (x.target ?? "") : x.missing.join("; ")}
                </div>
              </button>
            ))}
          </div>

          {method && (
            <Field
              label="Version"
              hint={
                method.versions_error ??
                (method.versions.length
                  ? "Published versions, newest first."
                  : undefined)
              }
            >
              <div className="flex gap-2">
                {method.versions.length > 0 && (
                  <select
                    className={clsx(inputClass, "w-full")}
                    value={choice}
                    onChange={(e) => setChoice(e.target.value)}
                  >
                    {method.versions.map((v, i) => (
                      <option key={v.tag} value={v.tag}>
                        {v.version}
                        {i === 0 ? " (latest)" : ""}
                        {v.published
                          ? ` · ${new Date(v.published).toLocaleDateString()}`
                          : ""}
                      </option>
                    ))}
                    <option value={OTHER}>Other…</option>
                  </select>
                )}
                {choice === OTHER && (
                  <input
                    className={clsx(inputClass, "w-full font-mono")}
                    placeholder={
                      method.id === "docker"
                        ? "image tag, e.g. v0.9.2"
                        : "version, e.g. 0.9.2"
                    }
                    value={custom}
                    onChange={(e) => setCustom(e.target.value)}
                  />
                )}
              </div>
            </Field>
          )}

          {where && (
            <div className="rounded-md bg-stone-50 px-3 py-2 text-xs text-stone-600">
              Installs{" "}
              <span className="font-medium text-stone-900">{shown}</span>:{" "}
              <span className="break-all font-mono">{where}</span>
            </div>
          )}
          {start.error && (
            <p className="text-sm text-rose-700">{message(start.error)}</p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!method?.available || !tag || start.isPending}
              onClick={() => start.mutate()}
            >
              <Download className="h-4 w-4" /> Install
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

function elapsed(from: string | null, to: string | null): string {
  if (!from) return "";
  const s = Math.max(
    0,
    Math.round(
      ((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) /
        1000,
    ),
  );
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

function InstallLog({
  id,
  onClose,
  onChange,
}: {
  id: string;
  onClose: () => void;
  onChange: () => void;
}) {
  const detail = useQuery({
    queryKey: ["gpu", "install", id],
    queryFn: () => gpuApi.installDetail(id),
    refetchInterval: (q) =>
      q.state.data && !ACTIVE.includes(q.state.data.status) ? false : 1500,
  });
  const cancel = useMutation({
    mutationFn: () => gpuApi.cancelInstall(id),
    onSuccess: onChange,
  });
  const pre = useRef<HTMLPreElement>(null);
  const d = detail.data;
  useEffect(() => {
    if (pre.current) pre.current.scrollTop = pre.current.scrollHeight;
  }, [d?.log]);

  return (
    <Dialog
      open
      onClose={onClose}
      title={d ? `vLLM ${d.version}` : "Install"}
      wide
    >
      {!d ? (
        <Spinner />
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <StatusBadge
              status={d.status === "completed" ? "installed" : d.status}
            />
            <span className="break-all font-mono text-xs text-stone-500">
              {d.target}
            </span>
            <span className="ml-auto text-xs text-stone-500">
              {elapsed(d.started_at, d.finished_at)}
            </span>
          </div>
          {d.error && <p className="text-sm text-rose-700">{d.error}</p>}
          <pre
            ref={pre}
            className="h-80 overflow-auto rounded-md bg-stone-950 p-3 font-mono text-xs leading-relaxed text-stone-100"
          >
            {d.log || (d.status === "queued" ? "Waiting for a worker…" : "")}
          </pre>
          <div className="flex justify-end gap-2">
            {d.status === "running" && (
              <Button
                variant="danger"
                disabled={cancel.isPending}
                onClick={() => cancel.mutate()}
              >
                Cancel install
              </Button>
            )}
            <Button variant="secondary" onClick={onClose}>
              Close
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
