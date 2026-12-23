import clsx from "clsx";
import { Check, Download, FileUp, Globe, Heart, Lock, X } from "lucide-react";
import { useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { siHuggingface } from "simple-icons";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, inputClass } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { SearchInput } from "@/components/ui/SearchInput";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useHfDescribe, useHfSearch, useImportOptions } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { importsApi } from "@/lib/api/endpoints";
import { uploadFile } from "@/lib/api/upload";
import { fmtBytes, fmtCompact, fmtInt } from "@/lib/format";

type Source = "upload" | "huggingface" | "url";

const ACCEPT = ".csv,.tsv,.json,.jsonl,.ndjson,.parquet,.xlsx,.zip,.gz";

function HfMark() {
  return (
    <svg viewBox="0 0 24 24" width={16} height={16} fill={`#${siHuggingface.hex}`} aria-hidden>
      <path d={siHuggingface.path} />
    </svg>
  );
}

// ---- upload ---------------------------------------------------------------------------------------
interface Pending {
  file: File;
  loaded: number;
  status: "queued" | "uploading" | "done" | "error";
  error?: string;
}

function UploadSource({ into }: { into: string | null }) {
  const navigate = useNavigate();
  const options = useImportOptions();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<Pending[]>([]);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  const add = (list: FileList | null) => {
    if (!list) return;
    const exts = options.data?.extensions ?? [];
    const next = [...list].map<Pending>((file) => {
      const ext = "." + file.name.toLowerCase().replace(/\.gz$/, "").split(".").pop();
      const ok = !exts.length || exts.includes(ext);
      const tooBig = options.data && file.size > options.data.max_file_bytes;
      return {
        file,
        loaded: 0,
        status: ok && !tooBig ? "queued" : "error",
        error: !ok ? `Unsupported type ${ext}` : tooBig ? `Larger than ${fmtBytes(options.data!.max_file_bytes)}` : undefined,
      };
    });
    setFiles((f) => [...f, ...next.filter((n) => !f.some((x) => x.file.name === n.file.name && x.file.size === n.file.size))]);
  };

  const start = async () => {
    const todo = files.filter((f) => f.status === "queued");
    if (!todo.length) return;
    setBusy(true);
    setError(null);
    abort.current = new AbortController();
    try {
      const imp = await importsApi.create({ type: "upload" }, into ? { existing_slug: into } : undefined);
      for (const p of todo) {
        setFiles((fs) => fs.map((f) => (f === p ? { ...f, status: "uploading" } : f)));
        await uploadFile(
          imp.id,
          p.file,
          (loaded) => setFiles((fs) => fs.map((f) => (f.file === p.file ? { ...f, loaded, status: "uploading" } : f))),
          abort.current.signal,
        );
        setFiles((fs) => fs.map((f) => (f.file === p.file ? { ...f, loaded: p.file.size, status: "done" } : f)));
      }
      await importsApi.inspect(imp.id);
      navigate(`/imports/${imp.id}`);
    } catch (e) {
      if (!abort.current?.signal.aborted) setError((e as Error).message);
      setBusy(false);
    }
  };

  const total = files.filter((f) => f.status !== "error").reduce((n, f) => n + f.file.size, 0);
  const loaded = files.reduce((n, f) => n + (f.status === "done" ? f.file.size : f.loaded), 0);

  return (
    <Card>
      <CardHeader
        title="Upload files"
        subtitle="CSV, TSV, JSON, JSONL, Parquet, Excel (.xlsx, one split per sheet) or a ZIP with data files and media. Large files are sent in parts."
      />
      <div className="space-y-4 p-5">
        <button
          type="button"
          onClick={() => input.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            add(e.dataTransfer.files);
          }}
          disabled={busy}
          className={clsx(
            "flex w-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-6 py-12 text-center transition-colors",
            drag ? "border-brand-500 bg-brand-50/50" : "border-stone-300 bg-stone-50/60 hover:border-stone-400 hover:bg-stone-50",
          )}
        >
          <FileUp className="h-6 w-6 text-stone-500" />
          <span className="text-sm font-medium text-stone-900">Drop files here or click to browse</span>
          <span className="text-xs text-stone-500">
            Up to {options.data ? fmtBytes(options.data.max_file_bytes) : "…"} per file · file names like <span className="font-mono">train.csv</span> /{" "}
            <span className="font-mono">test.jsonl</span> become splits
          </span>
        </button>
        <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => add(e.target.files)} />

        {files.length > 0 && (
          <ul className="divide-y divide-line rounded-md border border-line">
            {files.map((p) => (
              <li key={p.file.name + p.file.size} className="flex items-center gap-3 px-4 py-3 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-stone-900">{p.file.name}</span>
                  <span className="text-xs text-stone-500">
                    {fmtBytes(p.file.size)}
                    {p.error && <span className="ml-2 text-rose-700">{p.error}</span>}
                  </span>
                  {p.status === "uploading" && (
                    <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-stone-100">
                      <span className="block h-full bg-brand-600 transition-all" style={{ width: `${(p.loaded / p.file.size) * 100}%` }} />
                    </span>
                  )}
                </span>
                {p.status === "done" ? (
                  <Check className="h-4 w-4 text-emerald-600" />
                ) : p.status === "uploading" ? (
                  <span className="text-xs tabular-nums text-stone-500">{Math.round((p.loaded / p.file.size) * 100)}%</span>
                ) : (
                  !busy && (
                    <button className="text-stone-400 hover:text-stone-700" onClick={() => setFiles((f) => f.filter((x) => x !== p))} aria-label="Remove">
                      <X className="h-4 w-4" />
                    </button>
                  )
                )}
              </li>
            ))}
          </ul>
        )}
        {error && <ErrorState error={new Error(error)} />}
        <div className="flex items-center justify-between">
          <span className="text-xs text-stone-500">
            {busy ? `Uploading ${fmtBytes(loaded)} of ${fmtBytes(total)}…` : files.length ? `${files.length} file(s) · ${fmtBytes(total)}` : ""}
          </span>
          <div className="flex gap-2">
            {busy && (
              <Button variant="secondary" onClick={() => abort.current?.abort()}>
                Stop
              </Button>
            )}
            <Button onClick={start} loading={busy} disabled={!files.some((f) => f.status === "queued")}>
              Upload & inspect
            </Button>
          </div>
        </div>
      </div>
    </Card>
  );
}

// ---- hugging face -------------------------------------------------------------------------------------
function HuggingFaceSource({ into }: { into: string | null }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim(), 350);
  const results = useHfSearch(query);
  const [repo, setRepo] = useState<string | null>(null);
  const info = useHfDescribe(repo);
  const [config, setConfig] = useState<string>("");
  const [splits, setSplits] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const conf = info.data?.configs.find((c) => c.name === config) ?? info.data?.configs[0];
  const pick = (r: string) => {
    setRepo(r);
    setConfig("");
    setSplits([]);
  };
  const start = async () => {
    if (!repo || !conf) return;
    setBusy(true);
    setError(null);
    try {
      const imp = await importsApi.create(
        { type: "huggingface", repo, config: conf.name, splits: splits.length ? splits : null },
        into ? { existing_slug: into } : undefined,
      );
      navigate(`/imports/${imp.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="overflow-hidden rounded-lg border border-line bg-white">
        <div className="border-b border-line p-5">
          <SearchInput value={q} onChange={setQ} placeholder="Search Hugging Face datasets, or paste owner/name" />
        </div>
        {query.length < 2 ? (
          <p className="p-8 text-center text-sm text-stone-500">Type at least two characters — results are ranked by downloads.</p>
        ) : results.isLoading ? (
          <Spinner />
        ) : results.error ? (
          <ErrorState error={results.error} />
        ) : (
          <table className="table-base">
            <thead>
              <tr>
                <th>Dataset</th>
                <th className="text-right">Downloads</th>
                <th className="text-right">Likes</th>
              </tr>
            </thead>
            <tbody>
              {(results.data ?? []).map((r) => (
                <tr key={r.repo} className={clsx("cursor-pointer", repo === r.repo && "bg-brand-50/50")} onClick={() => pick(r.repo)}>
                  <td>
                    <div className="flex items-center gap-2 font-medium text-stone-900">
                      <HfMark /> {r.repo}
                      {r.gated && <Lock className="h-3.5 w-3.5 text-amber-600" aria-label="Gated" />}
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {r.tags.slice(0, 4).map((t) => (
                        <Badge key={t} className="font-normal">
                          {t}
                        </Badge>
                      ))}
                    </div>
                  </td>
                  <td className="text-right tabular-nums text-stone-600">
                    <span className="inline-flex items-center gap-1">
                      <Download className="h-3 w-3" /> {fmtCompact(r.downloads)}
                    </span>
                  </td>
                  <td className="text-right tabular-nums text-stone-600">
                    <span className="inline-flex items-center gap-1">
                      <Heart className="h-3 w-3" /> {fmtCompact(r.likes)}
                    </span>
                  </td>
                </tr>
              ))}
              {query.includes("/") && !results.data?.some((r) => r.repo === query) && (
                <tr className="cursor-pointer" onClick={() => pick(query)}>
                  <td colSpan={3} className="text-sm">
                    Use <span className="font-mono">{query}</span> directly →
                  </td>
                </tr>
              )}
              {!results.data?.length && !query.includes("/") && (
                <tr>
                  <td colSpan={3} className="py-10 text-center text-sm text-stone-500">
                    No datasets found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>

      <Card className="lg:sticky lg:top-20">
        <CardHeader title={repo ?? "Select a dataset"} subtitle={repo ? "Choose a configuration and splits." : "Pick a result on the left."} />
        <div className="space-y-4 p-5">
          {!repo ? null : info.isLoading ? (
            <Spinner />
          ) : info.error ? (
            <ErrorState error={info.error} />
          ) : (
            <>
              <div className="flex flex-wrap gap-2 text-xs text-stone-600">
                {info.data!.license && <Badge>License: {String(info.data!.license)}</Badge>}
                {info.data!.sha && <Badge className="font-mono">{info.data!.sha.slice(0, 10)}</Badge>}
                {info.data!.gated && <Badge tone="amber">Gated — needs HF_TOKEN</Badge>}
              </div>
              {info.data!.configs.length > 1 && (
                <Field label="Configuration">
                  <select className={`${inputClass} w-full`} value={conf?.name} onChange={(e) => (setConfig(e.target.value), setSplits([]))}>
                    {info.data!.configs.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
              <div>
                <div className="mb-1.5 text-sm font-medium text-stone-800">Splits</div>
                <div className="space-y-2">
                  {conf?.splits.map((s) => (
                    <label key={s.split} className="flex items-center gap-2.5 text-sm">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-brand-700"
                        checked={!splits.length || splits.includes(s.split)}
                        onChange={() => {
                          const all = conf.splits.map((x) => x.split);
                          const cur = splits.length ? splits : all;
                          const next = cur.includes(s.split) ? cur.filter((x) => x !== s.split) : [...cur, s.split];
                          setSplits(next.length === all.length ? [] : next);
                        }}
                      />
                      <span className="flex-1">{s.split}</span>
                      <span className="text-xs tabular-nums text-stone-500">{fmtInt(s.num_rows)}</span>
                    </label>
                  ))}
                </div>
              </div>
              {error && <p className="text-sm text-rose-700">{error}</p>}
              <Button className="w-full" onClick={start} loading={busy} disabled={!conf}>
                Inspect dataset
              </Button>
              <p className="text-xs text-stone-500">The commit SHA is pinned, so the import is reproducible even if the dataset changes later.</p>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}

// ---- url ----------------------------------------------------------------------------------------------
function UrlSource({ into }: { into: string | null }) {
  const navigate = useNavigate();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const imp = await importsApi.create({ type: "url", url: url.trim() }, into ? { existing_slug: into } : undefined);
      navigate(`/imports/${imp.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <Card>
      <CardHeader
        title="Import from a URL"
        subtitle="A direct link to a data file or ZIP — GitHub raw files, Kaggle/Zenodo downloads, Hugging Face resolve links, S3/GCS public URLs."
      />
      <form
        className="flex flex-wrap items-end gap-3 p-5"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <label className="min-w-[20rem] flex-1">
          <span className="mb-1.5 block text-sm font-medium text-stone-800">File URL</span>
          <span className="flex h-10 items-center gap-2 rounded-md border border-stone-300 bg-white px-3 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-500/20">
            <Globe className="h-4 w-4 text-stone-500" />
            <input
              className="min-w-0 flex-1 bg-transparent text-sm outline-none"
              placeholder="https://raw.githubusercontent.com/org/repo/main/data/test.jsonl"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
          </span>
        </label>
        <Button type="submit" loading={busy} disabled={!/^https?:\/\/\S+$/.test(url.trim())}>
          Download & inspect
        </Button>
        {error && <p className="w-full text-sm text-rose-700">{error}</p>}
        <p className="w-full text-xs text-stone-500">
          The file is downloaded once and kept with the import, so the dataset can be rebuilt from exactly the same bytes. Private network addresses are
          blocked.
        </p>
      </form>
    </Card>
  );
}

export function NewImportPage() {
  const [params] = useSearchParams();
  const into = params.get("into");
  const [source, setSource] = useState<Source>((params.get("source") as Source) ?? "upload");
  return (
    <>
      <PageHeader
        title={into ? `New version of ${into}` : "Import dataset"}
        description="Bring in any dataset. Next you'll review the detected schema, map fields to the canonical format, preview validation, and optionally take a reproducible sample."
      />
      <div className="mb-5">
        <Tabs<Source>
          tabs={[
            { value: "upload", label: "Upload files" },
            { value: "huggingface", label: "Hugging Face" },
            { value: "url", label: "URL" },
          ]}
          value={source}
          onChange={setSource}
        />
      </div>
      {source === "upload" ? <UploadSource into={into} /> : source === "huggingface" ? <HuggingFaceSource into={into} /> : <UrlSource into={into} />}
    </>
  );
}
