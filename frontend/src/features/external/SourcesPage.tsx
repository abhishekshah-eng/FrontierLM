import { ArrowUpRight, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { Toggle } from "@/components/ui/Toggle";
import {
  useExternalBenchmarks,
  useExternalCategories,
  useExternalModels,
  useExternalSources,
  useLinkExternalModel,
  useModels,
  usePatchExternalBenchmark,
  usePatchSource,
  useSyncRuns,
  useSyncSource,
} from "@/hooks/queries";
import type { ExternalBenchmark, ExternalSource } from "@/lib/api/types";
import { fmtAgo, fmtDateTime, fmtInt, matchesQuery } from "@/lib/format";

import { OrgLogo } from "./parts";

type Tab = "sources" | "matching" | "benchmarks";

export function SourcesPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "sources";
  const setTab = (t: Tab) => setParams(t === "sources" ? {} : { tab: t });
  return (
    <>
      <PageHeader
        title="Benchmark sources"
        description="Where published benchmark results come from. Each source is a config file in configs/external/sources; the catalog of benchmarks and labs is configs/external/catalog.yaml."
      />
      <div className="mb-4">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "sources", label: "Sources" },
            { value: "matching", label: "Model matching" },
            { value: "benchmarks", label: "Benchmarks" },
          ]}
        />
      </div>
      {tab === "sources" && <SourcesTab />}
      {tab === "matching" && <MatchingTab />}
      {tab === "benchmarks" && <BenchmarksTab />}
    </>
  );
}

// ---- sources ------------------------------------------------------------------------------------
const STATUS_TONE = {
  succeeded: "green",
  failed: "red",
  running: "sky",
  queued: "amber",
} as const;
const SCHEDULES = [6, 12, 24, 48, 168];

function SourcesTab() {
  const sources = useExternalSources();
  const [history, setHistory] = useState<string | null>(null);
  if (sources.isLoading) return <Spinner />;
  if (sources.error) return <ErrorState error={sources.error} />;
  return (
    <Card>
      <div className="overflow-x-auto">
        <table className="table-base">
          <thead>
            <tr>
              <th>Source</th>
              <th>Last sync</th>
              <th className="text-right">Results</th>
              <th className="text-right">Models linked</th>
              <th>Schedule</th>
              <th>Enabled</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {sources.data!.map((s) => (
              <SourceRow
                key={s.slug}
                s={s}
                onHistory={() => setHistory(history === s.slug ? null : s.slug)}
                showHistory={history === s.slug}
              />
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function SourceRow({
  s,
  onHistory,
  showHistory,
}: {
  s: ExternalSource;
  onHistory: () => void;
  showHistory: boolean;
}) {
  const sync = useSyncSource();
  const patch = usePatchSource();
  const manual = s.connector === "manual";
  const busy = s.last_status === "queued" || s.last_status === "running";
  return (
    <>
      <tr>
        <td className="whitespace-normal align-top">
          <div className="flex items-center gap-2">
            <OrgLogo src={s.logo} name={s.name} size={18} />
            <span className="font-medium text-stone-900">{s.name}</span>
            {s.homepage && (
              <a
                href={s.homepage}
                target="_blank"
                rel="noreferrer noopener"
                className="text-stone-400 hover:text-stone-700"
              >
                <ArrowUpRight className="h-3.5 w-3.5" />
              </a>
            )}
          </div>
          <div className="mt-1 max-w-md text-xs text-stone-500">
            {s.description}
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Badge className="font-mono">{s.connector}</Badge>
            {s.license && <Badge tone="neutral">{s.license}</Badge>}
            {s.credential_ref && !s.credential_configured && (
              <Badge
                tone="amber"
                title="Add this variable to .env and restart the workers"
              >
                Needs {s.credential_ref}
              </Badge>
            )}
          </div>
        </td>
        <td className="whitespace-normal align-top text-sm">
          {manual ? (
            <span className="text-stone-500">Entered by hand</span>
          ) : s.last_status ? (
            <>
              <Badge tone={STATUS_TONE[s.last_status]}>{s.last_status}</Badge>
              <div
                className="mt-1 text-xs text-stone-500"
                title={fmtDateTime(s.last_sync_at)}
              >
                {fmtAgo(s.last_sync_at)}
              </div>
              {s.last_status === "failed" && s.last_error && (
                <div className="mt-1 max-w-xs text-xs text-rose-700">
                  {s.last_error}
                </div>
              )}
            </>
          ) : (
            <span className="text-stone-500">Never</span>
          )}
        </td>
        <td className="text-right align-top tabular-nums">
          {fmtInt(s.scores)}
        </td>
        <td className="text-right align-top tabular-nums">
          {fmtInt(s.linked_models)}{" "}
          <span className="text-stone-400">/ {fmtInt(s.models)}</span>
        </td>
        <td className="align-top">
          {manual ? (
            "—"
          ) : (
            <select
              className="h-8 rounded-md border border-stone-300 bg-white px-2 text-xs"
              value={s.schedule_hours ?? ""}
              onChange={(e) =>
                patch.mutate(
                  e.target.value
                    ? { slug: s.slug, schedule_hours: Number(e.target.value) }
                    : { slug: s.slug, clear_schedule: true },
                )
              }
            >
              <option value="">Manual only</option>
              {[
                ...new Set([
                  ...SCHEDULES,
                  ...(s.schedule_hours ? [s.schedule_hours] : []),
                ]),
              ]
                .sort((a, b) => a - b)
                .map((h) => (
                  <option key={h} value={h}>
                    Every{" "}
                    {h % 24 === 0
                      ? `${h / 24} day${h === 24 ? "" : "s"}`
                      : `${h} h`}
                  </option>
                ))}
            </select>
          )}
          {s.next_sync_at && (
            <div className="mt-1 text-[11px] text-stone-400">
              next {fmtDateTime(s.next_sync_at)}
            </div>
          )}
        </td>
        <td className="align-top">
          <Toggle
            checked={s.enabled}
            onChange={(v) => patch.mutate({ slug: s.slug, enabled: v })}
            label=""
          />
        </td>
        <td className="align-top">
          {!manual && (
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                loading={sync.isPending || busy}
                disabled={!s.credential_configured}
                title={
                  s.credential_configured
                    ? undefined
                    : `Add ${s.credential_ref} to .env first`
                }
                onClick={() => sync.mutate(s.slug)}
              >
                {!(sync.isPending || busy) && (
                  <RefreshCw className="h-3.5 w-3.5" />
                )}{" "}
                {busy ? "Syncing" : "Sync now"}
              </Button>
              <button
                type="button"
                className="link text-xs"
                onClick={onHistory}
              >
                {showHistory ? "Hide" : "History"}
              </button>
            </div>
          )}
        </td>
      </tr>
      {showHistory && (
        <tr>
          <td colSpan={7} className="bg-subtle">
            <RunHistory slug={s.slug} />
          </td>
        </tr>
      )}
    </>
  );
}

function RunHistory({ slug }: { slug: string }) {
  const runs = useSyncRuns(slug);
  if (runs.isLoading) return <Spinner />;
  if (!runs.data?.length)
    return <span className="text-xs text-stone-500">No runs yet.</span>;
  return (
    <table className="w-full text-xs">
      <tbody>
        {runs.data.map((r) => {
          const secs =
            r.started_at && r.finished_at
              ? (new Date(r.finished_at).getTime() -
                  new Date(r.started_at).getTime()) /
                1000
              : null;
          return (
            <tr key={r.id} className="align-top">
              <td className="py-1 pr-4">
                <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>
              </td>
              <td className="py-1 pr-4 text-stone-600">
                {fmtDateTime(r.created_at)}
              </td>
              <td className="py-1 pr-4 text-stone-500">{r.trigger}</td>
              <td className="py-1 pr-4 tabular-nums text-stone-500">
                {secs !== null ? `${secs.toFixed(0)} s` : ""}
              </td>
              <td className="whitespace-normal py-1 text-stone-600">
                {r.error ? (
                  <span className="text-rose-700">{r.error}</span>
                ) : (
                  Object.entries(r.stats)
                    .map(([k, v]) => `${k.replace(/_/g, " ")} ${fmtInt(v)}`)
                    .join(" · ")
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// ---- model matching -----------------------------------------------------------------------------
type MatchFilter = "suggested" | "unlinked" | "linked" | "ignored";
const PAGE = 50;

function MatchingTab() {
  const [params, setParams] = useSearchParams();
  const state = (params.get("state") as MatchFilter) || "suggested";
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const sources = useExternalSources();
  const ours = useModels();
  const models = useExternalModels({
    state,
    source: source || undefined,
    q: q || undefined,
    limit: PAGE,
    offset,
  });
  const link = useLinkExternalModel();

  const setState = (s: MatchFilter) => {
    setOffset(0);
    setParams({ tab: "matching", state: s });
  };

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3">
        <Tabs<MatchFilter>
          value={state}
          onChange={setState}
          tabs={[
            { value: "suggested", label: "Suggested" },
            { value: "unlinked", label: "Unlinked" },
            { value: "linked", label: "Linked" },
            { value: "ignored", label: "Ignored" },
          ]}
        />
        <select
          className="h-8 rounded-md border border-stone-300 bg-white px-2 text-xs"
          value={source}
          onChange={(e) => {
            setSource(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All sources</option>
          {sources.data
            ?.filter((s) => s.models)
            .map((s) => (
              <option key={s.slug} value={s.slug}>
                {s.name}
              </option>
            ))}
        </select>
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOffset(0);
          }}
          placeholder="Search names"
          className="h-8 w-56 rounded-md border border-stone-300 bg-white px-2.5 text-xs placeholder:text-stone-400 focus:border-brand-500 focus:outline-none"
        />
        <span className="ml-auto text-xs text-stone-500">
          Exact name matches link themselves. Close variants (previews, dated
          snapshots) wait here for a person to confirm.
        </span>
      </div>
      {models.isLoading ? (
        <Spinner />
      ) : models.error ? (
        <ErrorState error={models.error} />
      ) : !models.data?.items.length ? (
        <EmptyState
          title={
            state === "suggested" ? "No suggestions waiting" : "Nothing here"
          }
        />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Name in the source</th>
                  <th>Source</th>
                  <th>Developer</th>
                  <th className="text-right">Results</th>
                  <th>Our model</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {models.data.items.map((m) => (
                  <tr key={m.id}>
                    <td>
                      <div className="font-medium text-stone-900">{m.name}</div>
                      {m.key !== m.name && (
                        <div className="font-mono text-xs text-stone-500">
                          {m.key}
                        </div>
                      )}
                    </td>
                    <td>
                      <span className="inline-flex items-center gap-1.5 text-sm">
                        <OrgLogo
                          src={m.source.logo}
                          name={m.source.name}
                          size={14}
                        />
                        {m.source.name}
                      </span>
                    </td>
                    <td className="text-sm text-stone-600">{m.lab ?? "—"}</td>
                    <td className="text-right tabular-nums">{m.scores}</td>
                    <td>
                      <select
                        className="h-8 max-w-[16rem] rounded-md border border-stone-300 bg-white px-2 text-xs"
                        value={m.model?.slug ?? ""}
                        onChange={(e) =>
                          link.mutate({
                            id: m.id,
                            model_slug: e.target.value || null,
                          })
                        }
                      >
                        <option value="">
                          {m.suggestion
                            ? `Suggested: ${m.suggestion.display_name}`
                            : "Not linked"}
                        </option>
                        {ours.data?.map((o) => (
                          <option key={o.slug} value={o.slug}>
                            {o.display_name}
                          </option>
                        ))}
                      </select>
                      {m.match !== "none" && m.match !== "ignored" && (
                        <span className="ml-2 text-[11px] text-stone-400">
                          {m.match === "auto" ? "exact name" : "set by hand"}
                        </span>
                      )}
                    </td>
                    <td>
                      <div className="flex justify-end gap-2">
                        {m.suggestion && !m.model && (
                          <Button
                            size="sm"
                            onClick={() =>
                              link.mutate({
                                id: m.id,
                                model_slug: m.suggestion!.slug,
                              })
                            }
                          >
                            Link to {m.suggestion.display_name}
                          </Button>
                        )}
                        {m.match === "ignored" ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              link.mutate({ id: m.id, model_slug: null })
                            }
                          >
                            Restore
                          </Button>
                        ) : (
                          !m.model && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() =>
                                link.mutate({ id: m.id, ignore: true })
                              }
                            >
                              Ignore
                            </Button>
                          )
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            total={models.data.total}
            limit={PAGE}
            offset={offset}
            onChange={setOffset}
          />
        </>
      )}
    </Card>
  );
}

// ---- benchmarks ---------------------------------------------------------------------------------
function BenchmarksTab() {
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const categories = useExternalCategories();
  const benchmarks = useExternalBenchmarks({ category: category || undefined });
  const rows = (benchmarks.data ?? []).filter((b) =>
    matchesQuery(q, b.name, b.key, ...b.aliases),
  );
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3">
        <select
          className="h-8 rounded-md border border-stone-300 bg-white px-2 text-xs"
          value={category}
          onChange={(e) => {
            setCategory(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All categories</option>
          {categories.data?.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
          <option value="uncategorized">Uncategorized</option>
        </select>
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOffset(0);
          }}
          placeholder="Search benchmarks"
          className="h-8 w-56 rounded-md border border-stone-300 bg-white px-2.5 text-xs placeholder:text-stone-400 focus:border-brand-500 focus:outline-none"
        />
        <span className="ml-auto text-xs text-stone-500">
          Changes here are kept when the catalog is reloaded. A ranking weight
          makes verified results count towards rankings.
        </span>
      </div>
      {benchmarks.isLoading ? (
        <Spinner />
      ) : benchmarks.error ? (
        <ErrorState error={benchmarks.error} />
      ) : !rows.length ? (
        <EmptyState title="No benchmarks" />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Benchmark</th>
                  <th>Category</th>
                  <th>Unit</th>
                  <th>Better</th>
                  <th>Ranking weight</th>
                  <th className="text-right">Results</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(offset, offset + PAGE).map((b) => (
                  <BenchmarkRow
                    key={b.key}
                    b={b}
                    categories={categories.data ?? []}
                  />
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            total={rows.length}
            limit={PAGE}
            offset={offset}
            onChange={setOffset}
          />
        </>
      )}
      <div className="border-t border-line px-5 py-3 text-xs text-stone-500">
        Benchmarks a source publishes that the catalog doesn't know yet are
        added automatically as Uncategorized. Add an alias for them in
        catalog.yaml to merge them into a catalog entry.{" "}
        <Link to="/methodology" className="link">
          Methodology →
        </Link>
      </div>
    </Card>
  );
}

function BenchmarkRow({
  b,
  categories,
}: {
  b: ExternalBenchmark;
  categories: { key: string; label: string }[];
}) {
  const patch = usePatchExternalBenchmark();
  const [weight, setWeight] = useState(
    b.ranking_weight !== null
      ? String(Math.round(b.ranking_weight * 1000) / 10)
      : "",
  );
  const [unit, setUnit] = useState(b.unit);
  const save = (body: Parameters<typeof patch.mutate>[0]["body"]) =>
    patch.mutate({ key: b.key, body });
  return (
    <tr>
      <td className="whitespace-normal">
        <div className="flex items-center gap-2 font-medium text-stone-900">
          {b.url ? (
            <a
              href={b.url}
              target="_blank"
              rel="noreferrer noopener"
              className="hover:text-brand-700"
            >
              {b.name}
            </a>
          ) : (
            b.name
          )}
          {b.origin === "discovered" && <Badge tone="amber">new</Badge>}
          {b.edited && (
            <Badge
              tone="neutral"
              title="Edited here; the catalog file no longer overrides it"
            >
              edited
            </Badge>
          )}
        </div>
        <div className="font-mono text-xs text-stone-500">{b.key}</div>
      </td>
      <td>
        <select
          className="h-8 rounded-md border border-stone-300 bg-white px-2 text-xs"
          value={b.category ?? ""}
          onChange={(e) =>
            save(
              e.target.value
                ? { category: e.target.value }
                : { clear_category: true },
            )
          }
        >
          <option value="">Uncategorized</option>
          {categories.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
        </select>
      </td>
      <td>
        <input
          className="h-8 w-20 rounded-md border border-stone-300 bg-white px-2 text-xs"
          value={unit}
          onChange={(e) => setUnit(e.target.value)}
          onBlur={() =>
            unit.trim() && unit !== b.unit && save({ unit: unit.trim() })
          }
        />
      </td>
      <td>
        <select
          className="h-8 rounded-md border border-stone-300 bg-white px-2 text-xs"
          value={b.lower_is_better ? "lower" : "higher"}
          onChange={(e) =>
            save({ lower_is_better: e.target.value === "lower" })
          }
        >
          <option value="higher">Higher</option>
          <option value="lower">Lower</option>
        </select>
      </td>
      <td>
        <div className="flex items-center gap-1 text-xs text-stone-500">
          <input
            className="h-8 w-16 rounded-md border border-stone-300 bg-white px-2 text-right text-xs"
            inputMode="decimal"
            placeholder="—"
            value={weight}
            onChange={(e) => setWeight(e.target.value)}
            onBlur={() => {
              const v = weight.trim();
              if (!v)
                return (
                  b.ranking_weight !== null &&
                  save({ clear_ranking_weight: true })
                );
              const n = Number(v);
              if (!Number.isNaN(n) && n >= 0 && n <= 100)
                save({ ranking_weight: n / 100 });
            }}
          />
          %
        </div>
      </td>
      <td className="text-right tabular-nums">{fmtInt(b.scores)}</td>
    </tr>
  );
}
