import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Download, FolderSearch, KeyRound, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, inputClass } from "@/components/ui/Field";
import { Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Tabs } from "@/components/ui/Tabs";
import { gpuApi } from "@/lib/api/endpoints";
import type { GpuMachine, HubLookup, MachineModel } from "@/lib/api/types";

import { bytes } from "./format";

const ACTIVE = ["queued", "downloading", "verifying", "cancelling"];
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const modelName = (r: MachineModel) =>
  r.repo_id ?? r.path.split("/").filter(Boolean).slice(-1)[0] ?? r.path;

function params(n: number | null | undefined): string | null {
  if (!n) return null;
  return n >= 1e9
    ? `${(n / 1e9).toFixed(n >= 1e10 ? 0 : 1)}B params`
    : `${Math.round(n / 1e6)}M params`;
}

function Progress({
  done,
  total,
}: {
  done: number | null;
  total: number | null;
}) {
  const pct = total ? Math.min(100, ((done ?? 0) / total) * 100) : 0;
  return (
    <div className="w-40">
      <div className="h-1.5 overflow-hidden rounded-full bg-stone-100">
        <div
          className="h-full rounded-full bg-brand-600 transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="mt-1 text-xs tabular-nums text-stone-500">
        {bytes(done)} of {bytes(total)}
      </div>
    </div>
  );
}

export function useMachineModels(machineId: string) {
  const qc = useQueryClient();
  const models = useQuery({
    queryKey: ["gpu", "models", machineId],
    queryFn: () => gpuApi.models(machineId),
    refetchInterval: (q) =>
      q.state.data?.some((r) => ACTIVE.includes(r.status)) ? 2000 : false,
  });
  const refresh = () =>
    qc.invalidateQueries({ queryKey: ["gpu", "models", machineId] });
  return { models, refresh };
}

/** Setup step: pick a model on the machine, or get one onto it. */
export function ModelPicker({
  machine: m,
  selected,
  onSelect,
}: {
  machine: GpuMachine;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const { models, refresh } = useMachineModels(m.id);
  const [source, setSource] = useState<"hub" | "machine">("hub");
  const [logFor, setLogFor] = useState<string | null>(null);
  const [removing, setRemoving] = useState<MachineModel | null>(null);
  const cancel = useMutation({
    mutationFn: gpuApi.cancelModel,
    onSuccess: refresh,
  });
  const rows = models.data ?? [];

  const started = (r: MachineModel) => {
    refresh();
    if (r.status === "ready") onSelect(r.id);
    else setLogFor(r.id);
  };

  return (
    <>
      {models.isLoading ? (
        <Spinner />
      ) : rows.length ? (
        <table className="table-base">
          <thead>
            <tr>
              <th className="w-10" />
              <th>Model</th>
              <th>Where</th>
              <th>Size</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const ready = r.status === "ready";
              const busy = ACTIVE.includes(r.status);
              return (
                <tr
                  key={r.id}
                  className={clsx(
                    ready && "cursor-pointer",
                    selected === r.id && "bg-brand-50/50",
                  )}
                  onClick={() => ready && onSelect(r.id)}
                >
                  <td>
                    <input
                      type="radio"
                      name={`model-${m.id}`}
                      aria-label={`Use ${modelName(r)}`}
                      disabled={!ready}
                      checked={selected === r.id}
                      onChange={() => onSelect(r.id)}
                    />
                  </td>
                  <td>
                    <div className="font-medium text-stone-900">
                      {modelName(r)}
                    </div>
                    <div className="text-xs text-stone-500">
                      {[
                        r.info.architectures?.[0],
                        params(r.info.parameters),
                        r.info.weight_format,
                        r.info.license,
                        r.source === "path" ? "already on the machine" : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </td>
                  <td
                    className="max-w-xs truncate font-mono text-xs text-stone-600"
                    title={r.path}
                  >
                    {r.path}
                  </td>
                  <td className="tabular-nums">
                    {busy && r.status !== "queued" ? (
                      <Progress done={r.done_bytes} total={r.total_bytes} />
                    ) : (
                      bytes(r.total_bytes)
                    )}
                  </td>
                  <td>
                    <span title={r.error ?? undefined}>
                      <StatusBadge status={r.status} />
                    </span>
                  </td>
                  <td
                    className="text-right"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <div className="flex justify-end gap-3 text-sm">
                      {r.source === "huggingface" && (
                        <button
                          className="text-brand-700 hover:underline"
                          onClick={() => setLogFor(r.id)}
                        >
                          Log
                        </button>
                      )}
                      {busy && r.status !== "cancelling" && (
                        <button
                          className="text-rose-700 hover:underline"
                          onClick={() => cancel.mutate(r.id)}
                        >
                          Cancel
                        </button>
                      )}
                      {!busy && (
                        <button
                          className="text-stone-500 hover:text-rose-700 hover:underline"
                          onClick={() => setRemoving(r)}
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className="px-5 py-4 text-sm text-stone-500">
          No models on this machine yet: add one below.
        </p>
      )}

      <div className="space-y-4 border-t border-line px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs<"hub" | "machine">
            tabs={[
              { value: "hub", label: "From Hugging Face" },
              { value: "machine", label: "Already on the machine" },
            ]}
            value={source}
            onChange={setSource}
          />
          {source === "hub" && <HfTokenControl />}
        </div>
        {source === "hub" ? (
          <HubAdd machine={m} onStarted={started} />
        ) : (
          <FolderAdd machine={m} onAdded={started} />
        )}
      </div>

      {logFor && (
        <ModelLog
          id={logFor}
          onClose={() => setLogFor(null)}
          onChange={refresh}
        />
      )}
      {removing && (
        <RemoveModelDialog
          model={removing}
          onClose={() => setRemoving(null)}
          onRemoved={() => {
            if (selected === removing.id) onSelect(null);
            setRemoving(null);
            refresh();
          }}
        />
      )}
    </>
  );
}

function HubAdd({
  machine: m,
  onStarted,
}: {
  machine: GpuMachine;
  onStarted: (r: MachineModel) => void;
}) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [revision, setRevision] = useState("main");
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  const looksLikeRepo =
    /^[\w.-]+\/[\w.-]+$/.test(debounced) || debounced.startsWith("https://");
  const search = useQuery({
    queryKey: ["gpu", "hub-search", debounced],
    queryFn: () => gpuApi.hubSearch(debounced),
    enabled: debounced.length >= 2 && !picked,
    staleTime: 60_000,
  });
  const lookup = useMutation({
    mutationFn: (repo: string) =>
      gpuApi.hubLookup(m.id, repo, revision || "main"),
  });
  const download = useMutation({
    mutationFn: (info: HubLookup) =>
      gpuApi.downloadModel(m.id, info.repo_id, info.revision),
    onSuccess: (r) => {
      lookup.reset();
      setPicked(null);
      setQ("");
      onStarted(r);
    },
  });

  const choose = (repo: string) => {
    setPicked(repo);
    setQ(repo);
    lookup.mutate(repo);
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <div className="relative min-w-[16rem] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400" />
          <input
            className={clsx(inputClass, "w-full pl-9")}
            placeholder="Search Hugging Face, or paste a repo like Qwen/Qwen2.5-7B-Instruct"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPicked(null);
              lookup.reset();
            }}
            onKeyDown={(e) =>
              e.key === "Enter" && looksLikeRepo && choose(q.trim())
            }
          />
        </div>
        <input
          className={clsx(inputClass, "w-36 font-mono")}
          aria-label="Revision"
          title="Branch, tag or commit"
          value={revision}
          onChange={(e) => setRevision(e.target.value)}
        />
        <Button
          variant="secondary"
          disabled={!q.trim() || lookup.isPending}
          onClick={() => choose(q.trim())}
        >
          Look up
        </Button>
      </div>

      {!picked && search.data && search.data.length > 0 && (
        <ul className="divide-y divide-line overflow-hidden rounded-md border border-line">
          {search.data.map((r) => (
            <li key={r.repo_id}>
              <button
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-stone-50"
                onClick={() => choose(r.repo_id)}
              >
                <span className="font-medium text-stone-900">{r.repo_id}</span>
                <span className="text-xs text-stone-500">
                  {[
                    r.pipeline_tag,
                    r.downloads != null
                      ? `${r.downloads.toLocaleString()} downloads`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {!picked && search.data?.length === 0 && debounced.length >= 2 && (
        <p className="text-sm text-stone-500">
          No models match. Paste the exact repo id and press Look up.
        </p>
      )}

      {lookup.isPending && (
        <Spinner label="Reading the repo on Hugging Face…" />
      )}
      {lookup.error && (
        <p className="text-sm text-rose-700">{message(lookup.error)}</p>
      )}
      {lookup.data && (
        <LookupCard
          info={lookup.data}
          error={download.error}
          pending={download.isPending}
          onDownload={() => download.mutate(lookup.data!)}
        />
      )}
    </div>
  );
}

function LookupCard({
  info,
  error,
  pending,
  onDownload,
}: {
  info: HubLookup;
  error: unknown;
  pending: boolean;
  onDownload: () => void;
}) {
  const blocked =
    !info.access ||
    info.weight_format === "none" ||
    !info.fits_disk ||
    !!info.already;
  const [showFiles, setShowFiles] = useState(false);
  return (
    <div className="rounded-lg border border-line">
      <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
        <div>
          <a
            href={`https://huggingface.co/${info.repo_id}`}
            target="_blank"
            rel="noreferrer"
            className="font-medium text-stone-900 hover:underline"
          >
            {info.repo_id}
          </a>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {info.architectures[0] && <Badge>{info.architectures[0]}</Badge>}
            {params(info.parameters) && (
              <Badge>{params(info.parameters)}</Badge>
            )}
            <Badge
              tone={
                info.weight_format === "safetensors"
                  ? "green"
                  : info.weight_format === "none"
                    ? "red"
                    : "amber"
              }
            >
              {info.weight_format === "none"
                ? "no usable weights"
                : info.weight_format}
            </Badge>
            {info.license && <Badge tone="sky">{info.license}</Badge>}
            {info.gated && (
              <Badge tone={info.access ? "neutral" : "amber"}>gated</Badge>
            )}
          </div>
        </div>
        <Button
          variant="primary"
          size="sm"
          disabled={blocked || pending}
          onClick={onDownload}
        >
          <Download className="h-4 w-4" /> Download {bytes(info.total_bytes)}
        </Button>
      </div>
      <dl className="grid gap-x-6 gap-y-1 border-t border-line px-4 py-3 text-xs sm:grid-cols-[8rem_1fr]">
        <dt className="text-stone-500">Version</dt>
        <dd className="font-mono text-stone-700">
          {info.revision !== info.sha && (
            <span className="mr-1">{info.revision} →</span>
          )}
          {info.sha.slice(0, 12)}
        </dd>
        <dt className="text-stone-500">Saved to</dt>
        <dd className="break-all font-mono text-stone-700">{info.path}</dd>
        <dt className="text-stone-500">Disk free</dt>
        <dd
          className={clsx(info.fits_disk ? "text-stone-700" : "text-rose-700")}
        >
          {bytes(info.disk_free)}
        </dd>
        <dt className="text-stone-500">Files</dt>
        <dd>
          <button
            className="text-brand-700 hover:underline"
            onClick={() => setShowFiles((v) => !v)}
          >
            {info.files.length} files {showFiles ? "▴" : "▾"}
          </button>
        </dd>
      </dl>
      {showFiles && (
        <ul className="max-h-48 overflow-auto border-t border-line px-4 py-2 font-mono text-xs text-stone-600">
          {info.files.map((f) => (
            <li key={f.name} className="flex justify-between gap-3">
              <span className="truncate">{f.name}</span>
              <span className="shrink-0 tabular-nums text-stone-400">
                {bytes(f.size)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {(info.warnings.length > 0 || info.already) && (
        <ul className="space-y-1 border-t border-line bg-amber-50/60 px-4 py-2 text-xs text-amber-900">
          {info.already && (
            <li>This model at this version is already on the machine.</li>
          )}
          {info.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      {!!error && (
        <p className="border-t border-line px-4 py-2 text-sm text-rose-700">
          {message(error)}
        </p>
      )}
    </div>
  );
}

function HfTokenControl() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["gpu", "hf-token"],
    queryFn: gpuApi.hfToken,
  });
  const [open, setOpen] = useState(false);
  const [token, setToken] = useState("");
  const done = () => qc.invalidateQueries({ queryKey: ["gpu", "hf-token"] });
  const save = useMutation({
    mutationFn: () => gpuApi.saveHfToken(token),
    onSuccess: () => {
      setToken("");
      setOpen(false);
      done();
    },
  });
  const remove = useMutation({
    mutationFn: gpuApi.deleteHfToken,
    onSuccess: done,
  });
  const s = status.data;
  return (
    <>
      <button
        className="inline-flex items-center gap-1.5 text-xs text-stone-600 hover:text-stone-900"
        onClick={() => setOpen(true)}
      >
        <KeyRound className="h-3.5 w-3.5" />
        {s?.source === "saved"
          ? `Hugging Face token ${s.hint ?? "saved"}`
          : s?.source === "environment"
            ? "Hugging Face token from HF_TOKEN"
            : "Add a Hugging Face token for gated models"}
      </button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="Hugging Face token"
      >
        <div className="space-y-4">
          <p className="text-sm text-stone-600">
            Needed for gated or private models. Use a read token from
            huggingface.co/settings/tokens. It is stored encrypted and sent to
            the machine only while it downloads.
          </p>
          <Field label="Token">
            <input
              type="password"
              autoComplete="off"
              className={clsx(inputClass, "w-full font-mono")}
              placeholder="hf_…"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </Field>
          {save.error && (
            <p className="text-sm text-rose-700">{message(save.error)}</p>
          )}
          <div className="flex justify-between gap-2">
            {s?.source === "saved" ? (
              <Button
                variant="danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                Remove saved token
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button
                variant="primary"
                disabled={token.trim().length < 8 || save.isPending}
                onClick={() => save.mutate()}
              >
                Check and save
              </Button>
            </div>
          </div>
        </div>
      </Dialog>
    </>
  );
}

function FolderAdd({
  machine: m,
  onAdded,
}: {
  machine: GpuMachine;
  onAdded: (r: MachineModel) => void;
}) {
  const [path, setPath] = useState("");
  const scan = useMutation({ mutationFn: () => gpuApi.scanModels(m.id) });
  const add = useMutation({
    mutationFn: (p: string) => gpuApi.addModelFolder(m.id, p),
    onSuccess: (r) => {
      setPath("");
      scan.data && scan.mutate();
      onAdded(r);
    },
  });
  const found = scan.data ?? [];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <input
          className={clsx(inputClass, "min-w-[16rem] flex-1 font-mono")}
          placeholder="/data/models/Llama-3.1-8B-Instruct"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          onKeyDown={(e) =>
            e.key === "Enter" && path.trim() && add.mutate(path.trim())
          }
        />
        <Button
          variant="secondary"
          disabled={!path.trim() || add.isPending}
          onClick={() => add.mutate(path.trim())}
        >
          Add folder
        </Button>
        <Button
          variant="secondary"
          disabled={scan.isPending}
          onClick={() => scan.mutate()}
        >
          <FolderSearch className="h-4 w-4" />{" "}
          {scan.isPending ? "Scanning…" : "Find models"}
        </Button>
      </div>
      <p className="text-xs text-stone-500">
        The folder needs config.json and weight files. Files you add this way
        are never changed or deleted.
      </p>
      {add.error && (
        <p className="text-sm text-rose-700">{message(add.error)}</p>
      )}
      {scan.error && (
        <p className="text-sm text-rose-700">{message(scan.error)}</p>
      )}
      {scan.isSuccess && !found.length && (
        <p className="text-sm text-stone-500">
          No models found in the usual places. Enter the folder path instead.
        </p>
      )}
      {found.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table-base">
            <thead>
              <tr>
                <th>Found</th>
                <th>Architecture</th>
                <th>Size</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {found.map((f) => (
                <tr key={f.path}>
                  <td>
                    <div className="font-medium text-stone-900">
                      {f.repo_id ?? f.path.split("/").slice(-1)[0]}
                    </div>
                    <div className="break-all font-mono text-xs text-stone-500">
                      {f.path}
                    </div>
                  </td>
                  <td className="text-sm">{f.architecture ?? "—"}</td>
                  <td className="tabular-nums">{bytes(f.size)}</td>
                  <td className="text-right">
                    {f.added ? (
                      <span className="text-xs text-stone-500">Added</span>
                    ) : (
                      <button
                        className="text-sm font-medium text-brand-700 hover:underline disabled:opacity-50"
                        disabled={add.isPending}
                        onClick={() => add.mutate(f.path)}
                      >
                        Add
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ModelLog({
  id,
  onClose,
  onChange,
}: {
  id: string;
  onClose: () => void;
  onChange: () => void;
}) {
  const detail = useQuery({
    queryKey: ["gpu", "model", id],
    queryFn: () => gpuApi.modelDetail(id),
    refetchInterval: (q) =>
      q.state.data && !ACTIVE.includes(q.state.data.status) ? false : 1500,
  });
  const cancel = useMutation({
    mutationFn: () => gpuApi.cancelModel(id),
    onSuccess: onChange,
  });
  const pre = useRef<HTMLPreElement>(null);
  const d = detail.data;
  const wasActive = useRef(true);
  useEffect(() => {
    if (pre.current) pre.current.scrollTop = pre.current.scrollHeight;
    const active = !!d && ACTIVE.includes(d.status);
    if (wasActive.current && d && !active) onChange();
    wasActive.current = active;
  }, [d, onChange]);

  return (
    <Dialog open onClose={onClose} title={d ? modelName(d) : "Download"} wide>
      {!d ? (
        <Spinner />
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <StatusBadge status={d.status} />
            {ACTIVE.includes(d.status) && (
              <Progress done={d.done_bytes} total={d.total_bytes} />
            )}
            <span className="ml-auto break-all font-mono text-xs text-stone-500">
              {d.path}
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
            {["downloading", "verifying"].includes(d.status) && (
              <Button
                variant="danger"
                disabled={cancel.isPending}
                onClick={() => cancel.mutate()}
              >
                Cancel download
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

function RemoveModelDialog({
  model: r,
  onClose,
  onRemoved,
}: {
  model: MachineModel;
  onClose: () => void;
  onRemoved: () => void;
}) {
  const ours = r.source === "huggingface";
  const [deleteFiles, setDeleteFiles] = useState(ours);
  const remove = useMutation({
    mutationFn: () => gpuApi.removeModel(r.id, ours && deleteFiles),
    onSuccess: onRemoved,
  });
  return (
    <Dialog open onClose={onClose} title={`Remove ${modelName(r)}?`}>
      <div className="space-y-4 text-sm text-stone-600">
        {ours ? (
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={deleteFiles}
              onChange={(e) => setDeleteFiles(e.target.checked)}
            />
            <span>
              Also delete its files from the machine ({bytes(r.total_bytes)} in{" "}
              <span className="break-all font-mono text-xs">{r.path}</span>)
            </span>
          </label>
        ) : (
          <p>
            FrontierLM stops listing this folder. Its files stay on the machine.
          </p>
        )}
        {remove.error && (
          <p className="text-rose-700">{message(remove.error)}</p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="danger"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Remove
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
