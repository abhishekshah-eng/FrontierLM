import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Download, FileCode2, FlaskConical, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button, buttonClass } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { ErrorState, Spinner } from "@/components/ui/States";
import { FolderBrowser } from "@/features/datasets/explorer/FolderBrowser";
import { taskLabel } from "@/features/datasets/taskTypes";
import { queryKeys, useCollection, useCollectionTree } from "@/hooks/queries";
import { assetUrl, collectionsApi, manifestUrl } from "@/lib/api/endpoints";
import type { CollectionDataset } from "@/lib/api/types";
import { fmtBytes, fmtDate, fmtInt } from "@/lib/format";

/** Collection datasets in tree order (parents first) with their depth. */
export function collectionTree(datasets: CollectionDataset[]): { d: CollectionDataset; depth: number }[] {
  const ids = new Set(datasets.map((d) => d.id));
  const children = new Map<string | null, CollectionDataset[]>();
  for (const d of datasets) {
    const parent = d.parent_id && ids.has(d.parent_id) ? d.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), d]);
  }
  const out: { d: CollectionDataset; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    const list = (children.get(parent) ?? []).sort(
      (a, b) => Number(b.is_root) - Number(a.is_root) || (a.root ?? "").localeCompare(b.root ?? ""),
    );
    for (const d of list) {
      out.push({ d, depth });
      walk(d.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

const PAGE = 100;

export function CollectionPage() {
  const { slug = "" } = useParams();
  const col = useCollection(slug);
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const root = col.data?.root_path ?? "";
  const dir = params.get("dir") ?? root;
  const setDir = (d: string) => setParams((p) => (p.set("dir", d), p), { replace: true });
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => setOffset(0), [dir, q]);
  const tree = useCollectionTree(slug, { dir, q: q || undefined, limit: PAGE, offset });
  const regenerate = useMutation({
    mutationFn: () => collectionsApi.regenerateManifest(slug),
    onSuccess: () => void qc.invalidateQueries({ queryKey: queryKeys.collection(slug) }),
  });
  const rows = useMemo(() => collectionTree(col.data?.datasets ?? []), [col.data]);
  const byId = useMemo(() => new Map((col.data?.datasets ?? []).map((d) => [d.id, d])), [col.data]);

  if (col.isLoading) return <Spinner />;
  if (col.error) return <ErrorState error={col.error} />;
  const c = col.data!;
  const totals = c.summary.totals;
  const records = c.datasets.reduce((n, d) => n + (d.versions[0]?.num_samples ?? 0), 0);
  const archive = c.source as { name?: string; size?: number };

  return (
    <>
      <PageHeader
        title={c.name}
        meta={
          <MetaLine
            items={[
              [c.datasets.length, "datasets"],
              [fmtInt(records), "records"],
              ...(totals ? ([[fmtInt(totals.files), "files"]] as [string, string][]) : []),
              archive.name ? `from ${archive.name}${archive.size ? ` (${fmtBytes(archive.size)})` : ""}` : "",
              fmtDate(c.created_at),
            ].filter(Boolean)}
          />
        }
        description="A collection keeps the uploaded ZIP's folders as they were. Every folder holding JSONL files is a dataset; assets are stored once and any dataset may use them."
        actions={
          <>
            <a href={manifestUrl(slug, true)} className={buttonClass("secondary")}>
              <Download className="h-4 w-4" /> collection.yaml
            </a>
            <Link to={`/experiments/new?collection=${slug}`} className={buttonClass("primary")}>
              <FlaskConical className="h-4 w-4" /> Run benchmark
            </Link>
          </>
        }
      />

      <div className="space-y-6">
        <Card>
          <CardHeader
            title="Datasets"
            subtitle="One per folder with JSONL files. A dataset owns only the JSONL files in its own folder; datasets in sub-folders are separate."
          />
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th className="rownum">#</th>
                  <th>Dataset</th>
                  <th>Parent</th>
                  <th>Folder</th>
                  <th>JSONL files</th>
                  <th>Task</th>
                  <th className="text-right">Records</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ d }, i) => {
                  const parent = d.parent_id ? byId.get(d.parent_id) : undefined;
                  const rel = (d.root ?? "") === root ? "/" : `${(d.root ?? "").slice(root ? root.length + 1 : 0)}/`;
                  return (
                    <tr key={d.id}>
                      <td className="rownum">{i + 1}</td>
                      <td>
                        <span className="flex items-center gap-1.5">
                          <Link to={`/datasets/${d.slug}`} className="font-medium text-stone-900 hover:text-brand-700 hover:underline">
                            {d.name}
                          </Link>
                          {d.is_root && <Badge tone="brand">Root</Badge>}
                        </span>
                      </td>
                      <td className="text-sm text-stone-600">
                        {parent ? (
                          <Link to={`/datasets/${parent.slug}`} className="hover:text-brand-700 hover:underline">
                            {parent.name}
                          </Link>
                        ) : (
                          <span className="text-stone-400">—</span>
                        )}
                      </td>
                      <td>
                        <button type="button" className="font-mono text-xs text-brand-700 hover:underline" onClick={() => setDir(d.root ?? root)}>
                          {rel}
                        </button>
                      </td>
                      <td className="max-w-[22rem] truncate font-mono text-xs text-stone-700" title={d.files.map((f) => f.name).join(", ")}>
                        {d.files.length ? d.files.map((f) => f.name).join(", ") : <span className="font-sans text-stone-400">none</span>}
                      </td>
                      <td className="text-xs text-stone-600">{d.task_type === "none" ? "—" : taskLabel(d.task_type)}</td>
                      <td className="text-right tabular-nums">{fmtInt(d.versions[0]?.num_samples ?? 0)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Files"
            subtitle="The original folder hierarchy. Dataset folders are marked."
            actions={
              <span className="flex items-center gap-2">
                <a href={manifestUrl(slug)} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline">
                  <FileCode2 className="h-3.5 w-3.5" /> View collection.yaml
                </a>
                <Button
                  variant="ghost"
                  size="sm"
                  loading={regenerate.isPending}
                  onClick={() => regenerate.mutate()}
                  title="Rebuild collection.yaml from the collection's current datasets and files"
                >
                  <RefreshCw className="h-3.5 w-3.5" /> Regenerate
                </Button>
                {regenerate.isSuccess && <span className="text-xs text-emerald-700">Saved</span>}
              </span>
            }
          />
          <FolderBrowser
            root={root}
            dir={dir}
            onDir={(d) => {
              setQ("");
              setDir(d);
            }}
            q={q}
            onQ={setQ}
            loading={tree.isFetching}
            folders={(tree.data?.folders ?? []).map((f) => ({
              path: f.path,
              name: f.name,
              files: f.files,
              bytes: f.bytes,
              tag: f.dataset ? (
                <Link
                  to={`/datasets/${f.dataset.slug}`}
                  onClick={(e) => e.stopPropagation()}
                  className={clsx("inline-flex")}
                >
                  <Badge tone="brand">Dataset · {f.dataset.name}</Badge>
                </Link>
              ) : undefined,
            }))}
            files={(tree.data?.items ?? []).map((f) => ({
              path: f.path,
              name: f.name,
              kind: f.kind,
              role: f.role,
              size: f.size,
              ref_count: f.ref_count,
              detail: f.sha256 ? <span className="font-mono text-stone-500">{f.sha256.slice(0, 12)}</span> : undefined,
              href: f.asset_id ? assetUrl(f.asset_id) : undefined,
            }))}
            detailLabel="SHA-256"
            total={tree.data?.total ?? 0}
            limit={PAGE}
            offset={offset}
            onOffset={setOffset}
          />
        </Card>
      </div>
    </>
  );
}
