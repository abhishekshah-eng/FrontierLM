import { Database, Plus } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button, buttonClass } from "@/components/ui/Button";
import { CheckRow, FilterPanel, FilterSection } from "@/components/ui/Filters";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { SearchInput } from "@/components/ui/SearchInput";
import { SortSelect } from "@/components/ui/SortSelect";
import { ErrorState, Spinner } from "@/components/ui/States";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Tabs } from "@/components/ui/Tabs";
import { useCollections, useDatasets, useImportDataset, useLoaders } from "@/hooks/queries";
import type { Dataset } from "@/lib/api/types";
import { fmtAgo, fmtInt, matchesQuery } from "@/lib/format";

import { ImportHistory } from "../imports/ImportHistory";
import { SOURCE_LABEL, SourceLogo, sourceDetail, sourceKind, type SourceKind } from "./SourceLogo";
import { MODALITY_LABEL, taskLabel } from "./taskTypes";

type Sort = "updated" | "samples" | "name";
type Tab = "datasets" | "imports";

const PAGE_SIZE = 25;

const latestReady = (d: Dataset) => [...d.versions].filter((v) => v.status === "ready").sort((a, b) => b.version - a.version)[0];
const updatedAt = (d: Dataset) => d.versions.reduce((m, v) => (v.created_at > m ? v.created_at : m), d.created_at);

export function DatasetsPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) ?? "datasets";
  const datasets = useDatasets();
  const loaders = useLoaders();
  const importer = useImportDataset();
  const collections = useCollections();
  const collectionById = useMemo(() => new Map((collections.data ?? []).map((c) => [c.id, c])), [collections.data]);
  const inCollection = params.get("collection");
  const filterCollection = inCollection ? collections.data?.find((c) => c.slug === inCollection) : undefined;

  const [q, setQ] = useState("");
  const [sources, setSources] = useState<SourceKind[]>([]);
  const [tasks, setTasks] = useState<string[]>([]);
  const [modalities, setModalities] = useState<string[]>([]);
  const [sort, setSort] = useState<Sort>("updated");
  const [offset, setOffset] = useState(0);

  const all = useMemo(() => datasets.data ?? [], [datasets.data]);
  const count = <T extends string>(fn: (d: Dataset) => T) => {
    const m = new Map<T, number>();
    all.forEach((d) => m.set(fn(d), (m.get(fn(d)) ?? 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  };
  const sourceCounts = count((d) => sourceKind(d.source));
  const taskCounts = count((d) => d.task_type);
  const modalityCounts = count((d) => d.modality);
  const toggle = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const reset = () => {
    setSources([]);
    setTasks([]);
    setModalities([]);
    setQ("");
    clearCollection();
  };
  const clearCollection = () =>
    setParams(
      (p) => {
        p.delete("collection");
        return p;
      },
      { replace: true },
    );

  const rows = useMemo(() => {
    const list = all.filter(
      (d) =>
        (!sources.length || sources.includes(sourceKind(d.source))) &&
        (!tasks.length || tasks.includes(d.task_type)) &&
        (!modalities.length || modalities.includes(d.modality)) &&
        (!filterCollection || d.collection_id === filterCollection.id) &&
        matchesQuery(q, d.name, d.slug, d.description, sourceDetail(d.source), d.task_type, d.category),
    );
    const by: Record<Sort, (a: Dataset, b: Dataset) => number> = {
      updated: (a, b) => updatedAt(b).localeCompare(updatedAt(a)),
      samples: (a, b) => (latestReady(b)?.num_samples ?? 0) - (latestReady(a)?.num_samples ?? 0),
      name: (a, b) => a.name.localeCompare(b.name),
    };
    return list.sort(by[sort]);
  }, [all, sources, tasks, modalities, q, sort, filterCollection]);

  // back to the first page whenever the filters or sort change
  useEffect(() => setOffset(0), [sources, tasks, modalities, q, sort, filterCollection]);
  const page = rows.slice(offset, offset + PAGE_SIZE);

  const totalSamples = all.reduce((n, d) => n + (latestReady(d)?.num_samples ?? 0), 0);
  const imported = new Set(all.map((d) => d.slug));

  return (
    <>
      <PageHeader
        title="Datasets"
        meta={<MetaLine items={[[all.length, "datasets"], [fmtInt(totalSamples), "records"], [sourceCounts.length, "sources"]]} />}
        description="Upload files (CSV, JSON, JSONL, Parquet, Excel, ZIP), pull from Hugging Face or a URL, or sample an existing dataset. Every import is normalized to one canonical format and saved as an immutable, checksummed version."
        actions={
          <Link to="/datasets/import" className={buttonClass("primary")}>
            <Plus className="h-4 w-4" /> Import dataset
          </Link>
        }
      />

      <div className="mb-5">
        <Tabs<Tab>
          tabs={[
            { value: "datasets", label: "Datasets", count: all.length },
            { value: "imports", label: "Import history" },
          ]}
          value={tab}
          onChange={(t) => setParams(t === "datasets" ? {} : { tab: t }, { replace: true })}
        />
      </div>

      {tab === "imports" ? (
        <ImportHistory />
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[16rem_minmax(0,1fr)] lg:gap-5">
          <FilterPanel onReset={reset}>
            <FilterSection title="Source">
              {sourceCounts.map(([s, n]) => (
                <CheckRow
                  key={s}
                  checked={sources.includes(s)}
                  onChange={() => setSources((l) => toggle(l, s))}
                  label={SOURCE_LABEL[s]}
                  count={n}
                  icon={<SourceLogo kind={s} size="sm" />}
                />
              ))}
            </FilterSection>
            <FilterSection title="Task type">
              {taskCounts.map(([t, n]) => (
                <CheckRow key={t} checked={tasks.includes(t)} onChange={() => setTasks((l) => toggle(l, t))} label={taskLabel(t)} count={n} />
              ))}
            </FilterSection>
            <FilterSection title="Modality">
              {modalityCounts.map(([m, n]) => (
                <CheckRow
                  key={m}
                  checked={modalities.includes(m)}
                  onChange={() => setModalities((l) => toggle(l, m))}
                  label={MODALITY_LABEL[m] ?? m}
                  count={n}
                />
              ))}
            </FilterSection>
            {!!loaders.data?.length && (
              <FilterSection title="Built-in benchmarks" hint="Official loaders with fixed provenance.">
                {loaders.data.map((l) => (
                  <div key={l.slug} className="flex items-center justify-between gap-2 text-sm">
                    <span className="truncate">{l.name}</span>
                    <Button size="sm" variant="secondary" loading={importer.isPending} onClick={() => importer.mutate(l.slug)}>
                      {imported.has(l.slug) ? "Re-import" : "Import"}
                    </Button>
                  </div>
                ))}
                {importer.error && <p className="text-xs text-rose-700">{(importer.error as Error).message}</p>}
              </FilterSection>
            )}
          </FilterPanel>

          <div className="overflow-hidden rounded-lg border border-line bg-white">
            <div className="flex flex-wrap gap-3 p-5 pb-4">
              <SearchInput className="min-w-[16rem] flex-1" value={q} onChange={setQ} placeholder="Search datasets, sources or task types" />
              <SortSelect<Sort>
                value={sort}
                onChange={setSort}
                options={[
                  { value: "updated", label: "Recently updated" },
                  { value: "samples", label: "Records" },
                  { value: "name", label: "Name" },
                ]}
              />
            </div>
            <div className="px-5 pb-3 text-sm text-stone-600">
              <span className="font-semibold text-stone-900">{rows.length}</span> of{" "}
              <span className="font-semibold text-stone-900">{all.length}</span> datasets
              {filterCollection && (
                <>
                  {" "}
                  in{" "}
                  <Link className="link" to={`/collections/${filterCollection.slug}`}>
                    {filterCollection.name}
                  </Link>{" "}
                  <button className="text-xs text-stone-500 hover:text-stone-800 hover:underline" onClick={clearCollection}>
                    (show all)
                  </button>
                </>
              )}
            </div>
            {datasets.isLoading ? (
              <Spinner />
            ) : datasets.error ? (
              <ErrorState error={datasets.error} />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="table-base">
                    <thead>
                      <tr>
                        <th>Dataset</th>
                        <th>Task</th>
                        <th>Modality</th>
                        <th className="text-right">Records</th>
                        <th>Splits</th>
                        <th>Latest</th>
                        <th>Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      {page.map((d) => {
                        const v = latestReady(d);
                        const newest = [...d.versions].sort((a, b) => b.version - a.version)[0];
                        const kind = sourceKind(d.source);
                        return (
                          <tr key={d.id} className="cursor-pointer" onClick={() => navigate(`/datasets/${d.slug}`)}>
                            <td>
                              <div className="flex items-center gap-3">
                                <SourceLogo kind={kind} />
                                <div className="min-w-0">
                                  <div className="truncate font-medium text-stone-900">{d.name}</div>
                                  <div className="truncate text-xs text-stone-500">
                                    {d.collection_id && collectionById.get(d.collection_id) ? (
                                      <Link
                                        to={`/collections/${collectionById.get(d.collection_id)!.slug}`}
                                        onClick={(e) => e.stopPropagation()}
                                        className="hover:text-brand-700 hover:underline"
                                      >
                                        Collection · {collectionById.get(d.collection_id)!.name}
                                      </Link>
                                    ) : (
                                      sourceDetail(d.source)
                                    )}
                                  </div>
                                </div>
                              </div>
                            </td>
                            <td>
                              {d.task_type === "none" ? <span className="text-xs text-stone-500">Folder only</span> : <Badge tone="brand">{taskLabel(d.task_type)}</Badge>}
                            </td>
                            <td className="text-stone-600">{MODALITY_LABEL[d.modality] ?? d.modality}</td>
                            <td className="text-right tabular-nums">{fmtInt(v?.num_samples)}</td>
                            <td className="text-xs text-stone-600">
                              {v ? Object.entries(v.splits).map(([k, n]) => `${k} ${fmtInt(n)}`).join(" · ") : "—"}
                            </td>
                            <td>
                              {newest && newest.status !== "ready" ? (
                                <StatusBadge status={newest.status} />
                              ) : (
                                <span className="text-stone-700">
                                  v{v?.version ?? "—"}
                                  {d.versions.length > 1 && <span className="text-xs text-stone-500"> · {d.versions.length} versions</span>}
                                </span>
                              )}
                            </td>
                            <td className="text-xs text-stone-500">{fmtAgo(updatedAt(d))}</td>
                          </tr>
                        );
                      })}
                      {!rows.length && (
                        <tr>
                          <td colSpan={7} className="py-14 text-center text-sm text-stone-500">
                            <Database className="mx-auto mb-2 h-5 w-5 text-stone-400" />
                            {all.length ? (
                              <>
                                No datasets match.{" "}
                                <button className="link" onClick={reset}>
                                  Reset filters
                                </button>
                              </>
                            ) : (
                              <>
                                No datasets yet.{" "}
                                <Link to="/datasets/import" className="link">
                                  Import your first dataset
                                </Link>
                              </>
                            )}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
                <Pagination total={rows.length} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}
