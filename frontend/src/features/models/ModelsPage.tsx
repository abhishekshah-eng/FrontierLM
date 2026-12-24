import { ArrowUpRight, FileCode2, Info, Link2, Plug, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { StatusDot } from "@/components/ui/Badge";
import { Button, buttonClass } from "@/components/ui/Button";
import { CheckRow, FilterPanel, FilterSection, RadioRow } from "@/components/ui/Filters";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { Notice } from "@/components/ui/Notice";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { ScoreValue } from "@/components/ui/ScoreValue";
import { SearchInput } from "@/components/ui/SearchInput";
import { SortSelect } from "@/components/ui/SortSelect";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { Toggle } from "@/components/ui/Toggle";
import { CompareButton } from "@/features/compare/CompareButton";
import { useBenchmarks, useInferenceConfigs, useLeaderboard, useModels } from "@/hooks/queries";
import type { LeaderboardRow, Model } from "@/lib/api/types";
import { fmtContext, fmtUsd } from "@/lib/format";
import { blendedPrice, modeLabel, modeOf } from "@/lib/models";

import { ModelCell } from "./ModelCell";

type License = "any" | "proprietary" | "open_weight";
type ModeFilter = "all" | "reasoning" | "standard";
type Sort = "rank" | "price" | "context" | "name";

const DEFAULTS = { providers: [] as string[], license: "any" as License, mode: "all" as ModeFilter, pathways: [] as string[] };

export function ModelsPage() {
  const navigate = useNavigate();
  const models = useModels();
  const benchmarks = useBenchmarks();
  const primary = benchmarks.data?.[0];
  const board = useLeaderboard(primary?.slug);
  const configs = useInferenceConfigs();

  const [q, setQ] = useState("");
  const [providerQ, setProviderQ] = useState("");
  const [providers, setProviders] = useState<string[]>(DEFAULTS.providers);
  const [license, setLicense] = useState<License>(DEFAULTS.license);
  const [mode, setMode] = useState<ModeFilter>(DEFAULTS.mode);
  const [pathways, setPathways] = useState<string[]>(DEFAULTS.pathways);
  const [includeUnranked, setIncludeUnranked] = useState(true);
  const [sort, setSort] = useState<Sort>("rank");
  const [copied, setCopied] = useState(false);

  const all = useMemo(() => models.data ?? [], [models.data]);
  const rowBySlug = useMemo(
    () => Object.fromEntries((board.data?.rows ?? []).map((r) => [r.model.slug, r])) as Record<string, LeaderboardRow>,
    [board.data],
  );
  const configCount = useMemo(() => {
    const counts: Record<string, number> = {};
    (configs.data ?? []).forEach((c) => c.model && (counts[c.model.slug] = (counts[c.model.slug] ?? 0) + 1));
    return counts;
  }, [configs.data]);

  const providerCounts = useMemo(() => {
    const counts = new Map<string, number>();
    all.forEach((m) => counts.set(m.provider, (counts.get(m.provider) ?? 0) + 1));
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [all]);

  const toggleIn = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const reset = () => {
    setProviders(DEFAULTS.providers);
    setLicense(DEFAULTS.license);
    setMode(DEFAULTS.mode);
    setPathways(DEFAULTS.pathways);
    setQ("");
  };

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return all.filter(
      (m) =>
        (!providers.length || providers.includes(m.provider)) &&
        (license === "any" || m.model_type === license) &&
        (mode === "all" || modeOf(m.capabilities) === mode) &&
        (!pathways.length || m.deployments.some((d) => pathways.includes(d.pathway))) &&
        (!needle || `${m.display_name} ${m.provider} ${m.slug} ${m.family}`.toLowerCase().includes(needle)),
    );
  }, [all, providers, license, mode, pathways, q]);

  const ranked = filtered.filter((m) => rowBySlug[m.slug]);
  const unranked = filtered.filter((m) => !rowBySlug[m.slug]);
  const sorted = useMemo(() => {
    const list = [...ranked, ...(includeUnranked ? unranked : [])];
    const by: Record<Sort, (a: Model, b: Model) => number> = {
      rank: (a, b) => (rowBySlug[a.slug]?.rank ?? 1e9) - (rowBySlug[b.slug]?.rank ?? 1e9) || a.display_name.localeCompare(b.display_name),
      price: (a, b) => (blendedPrice(a) ?? 1e9) - (blendedPrice(b) ?? 1e9),
      context: (a, b) => (b.context_window ?? 0) - (a.context_window ?? 0),
      name: (a, b) => a.display_name.localeCompare(b.display_name),
    };
    return list.sort(by[sort]);
  }, [ranked, unranked, includeUnranked, sort, rowBySlug]);

  const missingCreds = all.flatMap((m) => m.deployments.filter((d) => !d.credential_configured && d.credential_ref));
  const missingRefs = [...new Set(missingCreds.map((d) => d.credential_ref))];
  const families = new Set(all.map((m) => m.family).filter(Boolean)).size;
  const month = new Date().toLocaleDateString(undefined, { month: "long", year: "numeric" });

  return (
    <>
      <PageHeader
        title="AI model directory"
        meta={<MetaLine items={[[all.length, "models"], [providerCounts.length, "providers"], [families, "families"], month]} />}
        actions={
          <>
            <Link to="/models/new" className={buttonClass("primary")}>
              <Plus className="h-4 w-4" /> Add model
            </Link>
            <Link to="/configs" className={buttonClass("secondary")}>
              <FileCode2 className="h-4 w-4" /> Inference configs <ArrowUpRight className="h-3.5 w-3.5 text-stone-500" />
            </Link>
            <Link to="/datasets" className={buttonClass("secondary")}>
              <Plug className="h-4 w-4" /> Datasets <ArrowUpRight className="h-3.5 w-3.5 text-stone-500" />
            </Link>
          </>
        }
      >
        <div className="mt-5 flex items-center gap-4">
          <Link to="/benchmarks" className="text-sm font-medium text-brand-700 hover:underline">
            Browse benchmarks →
          </Link>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void navigator.clipboard?.writeText(window.location.href);
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            <Link2 className="h-3.5 w-3.5" /> {copied ? "Link copied" : "Share page"}
          </Button>
        </div>
      </PageHeader>

      <div className="mb-6 space-y-3">
        {missingRefs.length > 0 && (
          <Notice
            icon={<Info className="h-4 w-4" />}
            label="Setup"
            action={<Link to="/methodology">How credentials work →</Link>}
          >
            <span className="font-mono text-xs">{missingRefs.join(", ")}</span> not set — {missingCreds.length} deployment
            {missingCreds.length === 1 ? "" : "s"} can't run until the key is added to <span className="font-mono text-xs">.env</span>.
          </Notice>
        )}
        {unranked.length > 0 && primary && (
          <Notice icon={<Info className="h-4 w-4" />} label="Not yet evaluated" action={<Link to="/experiments/new">Run a benchmark →</Link>}>
            <span className="font-medium">{unranked.map((m) => m.display_name).slice(0, 3).join(", ")}</span>
            {unranked.length > 3 && ` and ${unranked.length - 3} more`} have no {primary.name} score yet.
          </Notice>
        )}
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[16rem_minmax(0,1fr)] lg:gap-5">
        <FilterPanel onReset={reset}>
          <FilterSection title="Providers">
            {providerCounts.length > 6 && (
              <SearchInput value={providerQ} onChange={setProviderQ} placeholder={`Search ${providerCounts.length} providers`} size="md" shortcut={false} />
            )}
            {providerCounts
              .filter(([p]) => p.toLowerCase().includes(providerQ.toLowerCase()))
              .map(([p, n]) => (
                <CheckRow
                  key={p}
                  checked={providers.includes(p)}
                  onChange={() => setProviders((l) => toggleIn(l, p))}
                  label={p}
                  count={n}
                  icon={<ModelLogo provider={p} size="sm" />}
                />
              ))}
          </FilterSection>
          <FilterSection title="Weights & license">
            {(
              [
                ["any", "Any license"],
                ["proprietary", "Proprietary"],
                ["open_weight", "Open weight"],
              ] as const
            ).map(([v, l]) => (
              <RadioRow key={v} name="license" checked={license === v} onChange={() => setLicense(v)} label={l} />
            ))}
          </FilterSection>
          <FilterSection title="Mode">
            <Tabs<ModeFilter>
              full
              tabs={[
                { value: "all", label: "All" },
                { value: "reasoning", label: "Reasoning" },
                { value: "standard", label: "Standard" },
              ]}
              value={mode}
              onChange={setMode}
            />
          </FilterSection>
          <FilterSection title="Runs on">
            {(["api", "gpu"] as const).map((p) => (
              <CheckRow
                key={p}
                checked={pathways.includes(p)}
                onChange={() => setPathways((l) => toggleIn(l, p))}
                label={p === "api" ? "Provider API" : "Our GPUs (vLLM)"}
                count={all.filter((m) => m.deployments.some((d) => d.pathway === p)).length}
              />
            ))}
          </FilterSection>
        </FilterPanel>

        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="flex flex-wrap gap-3 p-5 pb-4">
            <SearchInput className="min-w-[16rem] flex-1" value={q} onChange={setQ} placeholder="Search models, providers or families" />
            <SortSelect<Sort>
              value={sort}
              onChange={setSort}
              options={[
                { value: "rank", label: "Overall rank" },
                { value: "price", label: "Price (low → high)" },
                { value: "context", label: "Context window" },
                { value: "name", label: "Name" },
              ]}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 pb-3 text-sm text-stone-600">
            <span>
              <span className="font-semibold text-stone-900">{ranked.length}</span> of{" "}
              <span className="font-semibold text-stone-900">{all.filter((m) => rowBySlug[m.slug]).length}</span> ranked models
            </span>
            <Toggle checked={includeUnranked} onChange={setIncludeUnranked} label={`Include ${unranked.length} unranked`} />
          </div>

          {models.isLoading ? (
            <Spinner />
          ) : models.error ? (
            <ErrorState error={models.error} />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th className="w-12">Rank ↓</th>
                    <th>Model</th>
                    <th title={primary ? `${primary.name} accuracy` : undefined}>
                      <span className="inline-flex items-center gap-1">
                        {primary?.name ?? "Score"} <Info className="h-3 w-3" />
                      </span>
                    </th>
                    <th>Context</th>
                    <th title="3:1 input:output blend, USD per 1M tokens">
                      <span className="inline-flex items-center gap-1">
                        Blended $ / 1M <Info className="h-3 w-3" />
                      </span>
                    </th>
                    <th>Configs</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((m) => {
                    const row = rowBySlug[m.slug];
                    const n = configCount[m.slug] ?? 0;
                    return (
                      <tr key={m.id} className="cursor-pointer" onClick={() => navigate(`/models/${m.slug}`)}>
                        <td className="text-stone-500">{row ? `#${row.rank}` : "—"}</td>
                        <td>
                          <ModelCell slug={m.slug} name={m.display_name} provider={m.provider} detail={m.model_type === "open_weight" ? "Open weight" : "Proprietary"} />
                        </td>
                        <td>
                          <ScoreValue score={row?.score} />
                          <div className="mt-0.5">
                            {row ? (
                              <StatusDot tone={row.comparable ? "green" : "amber"}>{row.comparable ? "Comparable" : "Different conditions"}</StatusDot>
                            ) : (
                              <StatusDot tone="neutral">Not evaluated</StatusDot>
                            )}
                          </div>
                        </td>
                        <td>
                          <div className="tabular-nums">{fmtContext(m.context_window)}</div>
                          <div className="text-xs text-stone-500">{modeLabel(m.capabilities)}</div>
                        </td>
                        <td className="tabular-nums">{fmtUsd(blendedPrice(m))}</td>
                        <td onClick={(e) => e.stopPropagation()}>
                          <Link to={`/configs?model=${m.slug}`} className="text-sm font-medium text-brand-700 hover:underline">
                            {n ? `${n} config${n === 1 ? "" : "s"}` : "Add config"}
                          </Link>
                          <div className="text-xs text-stone-500">{m.family || m.slug}</div>
                        </td>
                        <td className="text-right">
                          <CompareButton runId={row?.run_id} />
                        </td>
                      </tr>
                    );
                  })}
                  {!sorted.length && (
                    <tr>
                      <td colSpan={7} className="py-12 text-center text-sm text-stone-500">
                        No models match these filters.{" "}
                        <button className="link" onClick={reset}>
                          Reset filters
                        </button>
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
