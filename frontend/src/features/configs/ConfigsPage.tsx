import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { SearchInput } from "@/components/ui/SearchInput";
import { matchesQuery } from "@/lib/format";
import { Tabs } from "@/components/ui/Tabs";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { useInferenceConfigs, useModels } from "@/hooks/queries";
import type { InferenceConfig } from "@/lib/api/types";

import { ConfigDetailDrawer } from "./ConfigDetailDrawer";
import { ConfigEditorDrawer } from "./ConfigEditorDrawer";
import { ConfigSummary } from "./ConfigSummary";
import { configTemplate } from "./template";

export function ConfigsPage() {
  const [params, setParams] = useSearchParams();
  const provider = params.get("provider") ?? "all";
  const modelFilter = params.get("model") ?? "";
  const [search, setSearch] = useState("");
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [editorYaml, setEditorYaml] = useState<string | null>(null);

  const configs = useInferenceConfigs();
  const models = useModels();

  const providers = useMemo(
    () => [...new Set((configs.data ?? []).map((c) => c.model?.provider).filter(Boolean) as string[])].sort(),
    [configs.data],
  );

  const grouped = useMemo(() => {
    const list = (configs.data ?? []).filter(
      (c) =>
        (provider === "all" || c.model?.provider === provider) &&
        (!modelFilter || c.model?.slug === modelFilter) &&
        matchesQuery(search, c.config_key, c.name, c.tags.join(" "), c.model?.slug, c.model?.display_name, c.description),
    );
    const byModel = new Map<string, InferenceConfig[]>();
    list.forEach((c) => {
      const k = c.model?.slug ?? "unknown";
      byModel.set(k, [...(byModel.get(k) ?? []), c]);
    });
    return [...byModel.entries()];
  }, [configs.data, provider, modelFilter, search]);

  const setFilter = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value && value !== "all") next.set(key, value);
    else next.delete(key);
    if (key === "provider") next.delete("model");
    setParams(next);
  };

  const newConfig = (slug?: string) => setEditorYaml(configTemplate(models.data?.find((m) => m.slug === slug) ?? models.data?.[0]));

  return (
    <>
      <PageHeader
        title="Inference configs"
        description={
          <>
            Each config is a versioned YAML document named <code className="rounded bg-stone-100 px-1">&lt;model-id&gt;--&lt;variant&gt;</code>,
            holding common generation settings plus model-specific options (thinking budget/level, reasoning effort…). Files in{" "}
            <code className="rounded bg-stone-100 px-1">configs/inference/</code> are synced on startup; you can also add versions here.
          </>
        }
        actions={<Button onClick={() => newConfig(modelFilter || undefined)}>New config</Button>}
      />

      <SearchInput className="mb-4" value={search} onChange={setSearch} placeholder="Search configs by key, name, model or tag" />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs
          tabs={[{ value: "all", label: "All providers" }, ...providers.map((p) => ({ value: p, label: p, count: configs.data?.filter((c) => c.model?.provider === p).length }))]}
          value={provider}
          onChange={(v) => setFilter("provider", v)}
        />
        {modelFilter && (
          <Badge tone="brand">
            model: {modelFilter}
            <button className="ml-1" onClick={() => setFilter("model", "")} aria-label="Clear model filter">✕</button>
          </Badge>
        )}
      </div>

      {configs.isLoading ? (
        <Spinner />
      ) : configs.error ? (
        <ErrorState error={configs.error} />
      ) : !grouped.length ? (
        <Card>
          <EmptyState title="No configs match" description="Add a YAML file to configs/inference/ or create one here." />
        </Card>
      ) : (
        <div className="space-y-6">
          {grouped.map(([slug, items]) => (
            <Card key={slug}>
              <CardHeader
                title={
                  <Link to={`/models/${slug}`} className="hover:text-brand-700">
                    <span className="flex items-center gap-2.5">
                      <ModelLogo provider={items[0].model?.provider ?? ""} model={slug} size="sm" />
                      {items[0].model?.display_name ?? slug}
                    </span>
                  </Link>
                }
                subtitle={`${items[0].model?.provider} · ${items.length} config${items.length === 1 ? "" : "s"}`}
                actions={
                  <Button size="sm" variant="ghost" onClick={() => newConfig(slug)}>
                    + Add config
                  </Button>
                }
              />
              <ul className="divide-y divide-stone-100">
                {items.map((c) => (
                  <li key={c.id} className="flex cursor-pointer flex-wrap items-start justify-between gap-3 px-5 py-3 hover:bg-stone-50" onClick={() => setOpenKey(c.config_key)}>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-stone-900">{c.name}</span>
                        <Badge tone="brand">v{c.version}</Badge>
                        {c.num_versions > 1 && <span className="text-xs text-stone-400">{c.num_versions} versions</span>}
                        {c.tags.map((t) => <Badge key={t}>{t}</Badge>)}
                      </div>
                      <div className="mt-0.5 font-mono text-xs text-stone-500">{c.config_key}</div>
                      {c.description && <div className="mt-0.5 text-xs text-stone-500">{c.description}</div>}
                    </div>
                    <div className="max-w-md">
                      <ConfigSummary params={c.params} options={c.provider_options} />
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}

      <ConfigDetailDrawer configKey={openKey} onClose={() => setOpenKey(null)} onEdit={(y) => { setOpenKey(null); setEditorYaml(y); }} />
      <ConfigEditorDrawer initialYaml={editorYaml} onClose={() => setEditorYaml(null)} onSaved={(key) => { setEditorYaml(null); setOpenKey(key); }} />
    </>
  );
}
