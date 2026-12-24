import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { buttonClass } from "@/components/ui/Button";
import { CheckRow, FilterPanel, FilterSection } from "@/components/ui/Filters";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { SearchInput } from "@/components/ui/SearchInput";
import { SortSelect } from "@/components/ui/SortSelect";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { taskLabel } from "@/features/datasets/taskTypes";
import { usePrompts } from "@/hooks/queries";
import { fmtAgo, matchesQuery } from "@/lib/format";
import type { PromptTemplate } from "@/lib/api/types";

type Sort = "updated" | "name" | "used";
const NO_MODEL = "none";

const usedBy = (p: PromptTemplate) =>
  p.versions.reduce((n, v) => n + v.experiments, 0);
const updated = (p: PromptTemplate) => p.updated_at ?? p.created_at;
const toggle = (l: string[], v: string) =>
  l.includes(v) ? l.filter((x) => x !== v) : [...l, v];

export function PromptsPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const prompts = usePrompts();
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("updated");
  const [models, setModels] = useState<string[]>(
    params.get("model") ? [params.get("model")!] : [],
  );
  const [tasks, setTasks] = useState<string[]>([]);

  const all = prompts.data ?? [];
  const modelCounts = useMemo(() => {
    const m = new Map<string, { label: string; provider: string; n: number }>();
    all.forEach((p) => {
      const key = p.model?.slug ?? NO_MODEL;
      const cur = m.get(key) ?? {
        label: p.model?.display_name ?? "Any model",
        provider: p.model?.provider ?? "",
        n: 0,
      };
      m.set(key, { ...cur, n: cur.n + 1 });
    });
    return [...m.entries()].sort((a, b) =>
      a[0] === NO_MODEL
        ? 1
        : b[0] === NO_MODEL
          ? -1
          : a[1].label.localeCompare(b[1].label),
    );
  }, [all]);
  const taskCounts = useMemo(() => {
    const m = new Map<string, number>();
    all.forEach((p) => m.set(p.task_type, (m.get(p.task_type) ?? 0) + 1));
    return [...m.entries()].sort();
  }, [all]);

  const rows = useMemo(() => {
    const list = all.filter(
      (p) =>
        (!models.length || models.includes(p.model?.slug ?? NO_MODEL)) &&
        (!tasks.length || tasks.includes(p.task_type)) &&
        matchesQuery(
          q,
          p.name,
          p.slug,
          p.description,
          p.model?.display_name,
          p.versions[0]?.user_template,
        ),
    );
    return list.sort((a, b) =>
      sort === "name"
        ? a.name.localeCompare(b.name)
        : sort === "used"
          ? usedBy(b) - usedBy(a)
          : updated(b).localeCompare(updated(a)),
    );
  }, [all, models, tasks, q, sort]);

  return (
    <>
      <PageHeader
        title="Prompts"
        meta={
          <MetaLine
            items={[
              [all.length, "prompts"],
              [all.reduce((n, p) => n + p.versions.length, 0), "versions"],
              [all.filter((p) => p.model).length, "tied to a model"],
            ]}
          />
        }
        description="Prompt templates used by experiments. Each prompt can belong to one model or work with any model. Saving creates a new version; a version that no experiment has used yet can also be updated in place."
        actions={
          <Link
            className={buttonClass("primary")}
            to={
              models.length === 1 && models[0] !== NO_MODEL
                ? `/prompts/new?model=${models[0]}`
                : "/prompts/new"
            }
          >
            New prompt
          </Link>
        }
      />

      <div className="grid items-start gap-6 lg:grid-cols-[16rem_minmax(0,1fr)] lg:gap-5">
        <FilterPanel
          onReset={() => {
            setModels([]);
            setTasks([]);
          }}
        >
          <FilterSection title="Model">
            {modelCounts.map(([slug, m]) => (
              <CheckRow
                key={slug}
                checked={models.includes(slug)}
                onChange={() => setModels((l) => toggle(l, slug))}
                label={m.label}
                count={m.n}
                icon={
                  slug === NO_MODEL ? undefined : (
                    <ModelLogo provider={m.provider} model={slug} size="sm" />
                  )
                }
              />
            ))}
          </FilterSection>
          <FilterSection title="Task type">
            {taskCounts.map(([t, n]) => (
              <CheckRow
                key={t}
                checked={tasks.includes(t)}
                onChange={() => setTasks((l) => toggle(l, t))}
                label={taskLabel(t)}
                count={n}
              />
            ))}
          </FilterSection>
        </FilterPanel>

        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="flex flex-wrap gap-3 p-5 pb-4">
            <SearchInput
              className="min-w-[16rem] flex-1"
              value={q}
              onChange={setQ}
              placeholder="Search names, models or prompt text"
            />
            <SortSelect<Sort>
              value={sort}
              onChange={setSort}
              options={[
                { value: "updated", label: "Recently updated" },
                { value: "name", label: "Name" },
                { value: "used", label: "Most used" },
              ]}
            />
          </div>
          <div className="px-5 pb-3 text-sm text-stone-600">
            <span className="font-semibold text-stone-900">{rows.length}</span>{" "}
            of{" "}
            <span className="font-semibold text-stone-900">{all.length}</span>{" "}
            prompts
          </div>
          {prompts.isLoading ? (
            <Spinner />
          ) : prompts.error ? (
            <ErrorState error={prompts.error} />
          ) : !rows.length ? (
            <EmptyState
              title={all.length ? "No prompts match" : "No prompts yet"}
              description={
                all.length
                  ? "Try another search or clear the filters."
                  : "Write one, or import a .txt or .pdf file."
              }
              action={
                <Link className="link" to="/prompts/new">
                  New prompt →
                </Link>
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th className="w-10">#</th>
                    <th>Prompt</th>
                    <th>Model</th>
                    <th>Task</th>
                    <th className="text-right">Version</th>
                    <th className="text-right">Experiments</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p, i) => {
                    const latest = p.versions[0];
                    return (
                      <tr
                        key={p.id}
                        className="cursor-pointer"
                        onClick={() => navigate(`/prompts/${p.slug}`)}
                      >
                        <td className="text-stone-500 tabular-nums">{i + 1}</td>
                        <td className="max-w-[20rem]">
                          <Link
                            to={`/prompts/${p.slug}`}
                            className="block truncate font-medium text-stone-900 hover:text-brand-700"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {p.name}
                          </Link>
                          <div className="truncate font-mono text-xs text-stone-500">
                            {p.slug}
                          </div>
                        </td>
                        <td>
                          {p.model ? (
                            <span className="flex items-center gap-2">
                              <ModelLogo
                                provider={p.model.provider}
                                model={p.model.slug}
                                size="sm"
                              />
                              {p.model.display_name}
                            </span>
                          ) : (
                            <span className="text-stone-500">Any model</span>
                          )}
                        </td>
                        <td>
                          <Badge tone="brand">{taskLabel(p.task_type)}</Badge>
                        </td>
                        <td className="text-right tabular-nums">
                          v{latest?.version ?? 0}
                          {p.versions.length > 1 && (
                            <span className="ml-1 text-xs text-stone-500">
                              of {p.versions.length}
                            </span>
                          )}
                        </td>
                        <td className="text-right tabular-nums">
                          {usedBy(p) || (
                            <span className="text-stone-400">—</span>
                          )}
                        </td>
                        <td className="text-stone-600">{fmtAgo(updated(p))}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
