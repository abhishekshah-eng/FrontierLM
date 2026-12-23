import clsx from "clsx";
import { ArrowRight, Pin, PinOff, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { inputClass } from "@/components/ui/Field";
import { Notice } from "@/components/ui/Notice";
import { SelectControl, TableToolbar } from "@/components/ui/TableToolbar";
import { Tabs } from "@/components/ui/Tabs";
import { isImagePath, Thumb } from "@/components/ui/Thumb";
import { archiveFileUrl } from "@/lib/api/endpoints";
import type { CollectionInspection, CollectionPlan, MatchStatus, RefIssue, ResolverSettings } from "@/lib/api/types";
import { fmtInt, matchesQuery } from "@/lib/format";

import { countProblems, isProblem, MATCH, STATUS_ORDER } from "./matchStatus";
import { included, updateDataset } from "./plan";

function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 py-2.5">
      <input type="checkbox" className="mt-0.5 h-4 w-4" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="block text-sm font-medium text-stone-800">{label}</span>
        <span className="block text-xs text-stone-500">{hint}</span>
      </span>
    </label>
  );
}

/** The original reference next to the archive file it resolves to (or the files it could be). */
function FileCell({ importId, path, size = 56, action }: { importId: string; path: string; size?: number; action?: React.ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <Thumb
        src={isImagePath(path) ? archiveFileUrl(importId, path, size > 96 ? 320 : 160) : null}
        href={archiveFileUrl(importId, path)}
        alt={path}
        size={size}
      />
      <div className="min-w-0">
        <div className="max-w-[22rem] truncate font-mono text-xs text-stone-800" title={path}>
          {path}
        </div>
        {action}
      </div>
    </div>
  );
}

type Problem = { reference: string; status: MatchStatus; hint: string | null; candidates: string[]; occurrences: RefIssue[] };

/** Step 2: how each asset reference in the records was matched to a file, with fixes for the ones that weren't. */
export function ReferencesStep({
  importId,
  active,
  onActive,
  plan,
  onPlan,
  inspection,
  stale,
  onRecheck,
  rechecking,
}: {
  importId: string;
  active: string;
  onActive: (key: string) => void;
  plan: CollectionPlan;
  onPlan: (p: CollectionPlan) => void;
  inspection: CollectionInspection;
  stale: boolean;
  onRecheck: () => void;
  rechecking: boolean;
}) {
  const datasets = included(plan);
  const d = datasets.find((x) => x.key === active) ?? datasets[0];
  const check = d ? inspection.checks[d.key] : undefined;
  const [q, setQ] = useState("");
  const [show, setShow] = useState<"problems" | "resolved">("problems");
  const [statusFilter, setStatusFilter] = useState("");
  const [manualRef, setManualRef] = useState("");
  const [manualPath, setManualPath] = useState("");

  const setResolver = (patch: Partial<ResolverSettings>) => onPlan({ ...plan, resolver: { ...plan.resolver, ...patch } });
  const pin = (ref: string, path: string | null) => {
    if (!d) return;
    const manual = { ...d.manual };
    if (path) manual[ref] = path;
    else delete manual[ref];
    onPlan(updateDataset(plan, d.key, { manual }));
  };

  const problems = useMemo(() => {
    const by = new Map<string, Problem>();
    for (const i of check?.issues ?? []) {
      const p = by.get(i.reference) ?? { reference: i.reference, status: i.status, hint: i.hint, candidates: i.candidates, occurrences: [] };
      p.occurrences.push(i);
      by.set(i.reference, p);
    }
    return [...by.values()];
  }, [check]);
  const resolved = useMemo(
    () => (check?.preview ?? []).flatMap((r) => r.refs.map((ref) => ({ ...ref, file: r.file, line: r.line, split: r.split }))),
    [check],
  );

  if (!d || !check) return <div className="rounded-lg border border-line bg-white p-8 text-center text-sm text-stone-500">No dataset is selected for import.</div>;

  const shownProblems = problems.filter((p) => (!statusFilter || p.status === statusFilter) && matchesQuery(q, p.reference, p.hint, ...p.candidates));
  const shownResolved = resolved.filter((r) => (!statusFilter || r.status === statusFilter) && matchesQuery(q, r.reference, r.path, r.field));
  const statuses = STATUS_ORDER.filter((s) => check.by_status[s]);
  const pinned = Object.entries(d.manual);
  const rules = check.prefix_rules ?? [];

  return (
    <div className="space-y-5">
      {datasets.length > 1 && (
        <Tabs
          tabs={datasets.map((x) => ({ value: x.key, label: x.name, count: countProblems(inspection.checks[x.key]?.by_status ?? {}) || undefined }))}
          value={d.key}
          onChange={onActive}
        />
      )}

      {stale && (
        <Notice
          tone="brand"
          label="Not applied yet"
          icon={<RefreshCw className="h-4 w-4" />}
          action={
            <Button size="sm" onClick={onRecheck} loading={rechecking}>
              <RefreshCw className="h-3.5 w-3.5" /> Re-check references
            </Button>
          }
        >
          You changed the structure, pins or matching rules. Re-check to see the new results — nothing is uploaded yet.
        </Notice>
      )}

      <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-4">
        {[
          ["Records", fmtInt(check.records)],
          ["References", `${fmtInt(check.references)}`, `${fmtInt(check.unique_references)} unique`],
          ["Resolved", fmtInt(check.references - countProblems(check.by_status)), undefined, "text-emerald-700"],
          ["Need attention", fmtInt(countProblems(check.by_status)), `${fmtInt(check.rows_with_problems)} rows affected`, countProblems(check.by_status) ? "text-rose-700" : undefined],
        ].map(([label, v, sub, tone]) => (
          <div key={label} className="bg-white px-5 py-4">
            <div className="text-xs text-stone-500">{label}</div>
            <div className={clsx("mt-1 text-2xl font-semibold tabular-nums", tone ?? "text-stone-900")}>{v}</div>
            {sub && <div className="text-xs text-stone-500">{sub}</div>}
          </div>
        ))}
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight">Asset references</h2>
              <p className="mt-0.5 flex flex-wrap gap-1.5 text-xs text-stone-500">
                {statuses.map((s) => (
                  <Badge key={s} tone={MATCH[s].tone} title={MATCH[s].hint}>
                    {MATCH[s].label} {fmtInt(check.by_status[s])}
                  </Badge>
                ))}
              </p>
            </div>
            <Tabs<"problems" | "resolved">
              tabs={[
                { value: "problems", label: "Problems", count: problems.length },
                { value: "resolved", label: "Resolved sample", count: resolved.length },
              ]}
              value={show}
              onChange={(v) => {
                setShow(v);
                setStatusFilter("");
              }}
            />
          </div>
          <TableToolbar q={q} onQ={setQ} placeholder="Search references, paths or hints">
            <SelectControl
              label="Match"
              value={statusFilter}
              onChange={setStatusFilter}
              options={[
                { value: "", label: "All matches" },
                ...statuses.filter((s) => (show === "problems" ? isProblem(s) : !isProblem(s))).map((s) => ({ value: s, label: MATCH[s].label })),
              ]}
            />
          </TableToolbar>

          {show === "problems" ? (
            shownProblems.length ? (
              <div className="max-h-[40rem] overflow-auto">
                <table className="table-base">
                  <thead>
                    <tr>
                      <th>Reference in the record</th>
                      <th>Match</th>
                      <th>Files it could be</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shownProblems.map((p) => {
                      const chosen = d.manual[p.reference];
                      return (
                        <tr key={p.reference}>
                          <td className="align-top">
                            <div className="max-w-[16rem] break-all font-mono text-xs text-stone-900">{p.reference}</div>
                            <div className="mt-1 text-xs text-stone-500">
                              {p.occurrences[0].field} · {p.occurrences[0].file.split("/").pop()}:{p.occurrences[0].line}
                              {p.occurrences.length > 1 && ` +${p.occurrences.length - 1} more`}
                            </div>
                          </td>
                          <td className="whitespace-normal align-top">
                            <Badge tone={MATCH[p.status].tone}>{MATCH[p.status].label}</Badge>
                            <div className="mt-1 max-w-[16rem] text-xs text-stone-600">{p.hint ?? MATCH[p.status].hint}</div>
                          </td>
                          <td className="align-top">
                            <div className="space-y-2">
                              {chosen ? (
                                <FileCell
                                  importId={importId}
                                  path={chosen}
                                  action={
                                    <button className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-stone-600 hover:text-rose-700" onClick={() => pin(p.reference, null)}>
                                      <PinOff className="h-3 w-3" /> Unpin
                                    </button>
                                  }
                                />
                              ) : p.candidates.length ? (
                                p.candidates.slice(0, 6).map((c) => (
                                  <FileCell
                                    key={c}
                                    importId={importId}
                                    path={c}
                                    action={
                                      <button className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:underline" onClick={() => pin(p.reference, c)}>
                                        <Pin className="h-3 w-3" /> Use this file
                                      </button>
                                    }
                                  />
                                ))
                              ) : (
                                <button
                                  className="text-xs font-medium text-brand-700 hover:underline"
                                  onClick={() => {
                                    setManualRef(p.reference);
                                    setManualPath("");
                                  }}
                                >
                                  Pin a path manually →
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="px-5 py-12 text-center text-sm text-stone-500">
                {problems.length ? "No problems match the search." : "Every reference resolved to a file in this dataset."}
              </div>
            )
          ) : (
            <div className="max-h-[40rem] overflow-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>Reference in the record</th>
                    <th className="w-8" />
                    <th>File in the archive</th>
                    <th>Match</th>
                  </tr>
                </thead>
                <tbody>
                  {shownResolved.map((r, i) => (
                    <tr key={`${r.file}:${r.line}:${i}`}>
                      <td className="align-middle">
                        <div className="max-w-[18rem] break-all font-mono text-xs text-stone-900">{r.reference}</div>
                        <div className="mt-1 text-xs text-stone-500">
                          {r.split} · line {r.line} · {r.field}
                        </div>
                      </td>
                      <td>
                        <ArrowRight className="h-4 w-4 text-stone-400" />
                      </td>
                      <td>{r.path ? <FileCell importId={importId} path={r.path} size={72} /> : <span className="text-xs text-stone-400">—</span>}</td>
                      <td className="whitespace-normal">
                        <Badge tone={MATCH[r.status]?.tone ?? "neutral"} title={r.method}>
                          {MATCH[r.status]?.label ?? r.status}
                        </Badge>
                        {r.method && <div className="mt-1 max-w-[12rem] text-xs text-stone-500">{r.method}</div>}
                      </td>
                    </tr>
                  ))}
                  {!shownResolved.length && (
                    <tr>
                      <td colSpan={4} className="py-12 text-center text-sm text-stone-500">
                        No references match.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
          {check.issues.length >= 500 && <p className="border-t border-line px-5 py-2 text-xs text-stone-500">The first 500 problem rows are listed; fixing a rule usually fixes many at once.</p>}
        </div>

        <aside className="space-y-5">
          <div className="rounded-lg border border-line bg-white">
            <div className="border-b border-line px-5 py-4">
              <h2 className="text-base font-semibold tracking-tight">Matching rules</h2>
              <p className="mt-0.5 text-xs text-stone-500">Applies to every dataset in this archive. A file only matches inside its own dataset.</p>
            </div>
            <div className="divide-y divide-line px-5">
              <Toggle
                checked={plan.resolver.auto_prefix}
                onChange={(v) => setResolver({ auto_prefix: v })}
                label="Learn folder rules"
                hint="Map absolute paths like /home/me/data/… onto the archive when most references agree."
              />
              <Toggle
                checked={plan.resolver.case_sensitive}
                onChange={(v) => setResolver({ case_sensitive: v })}
                label="Case-sensitive paths"
                hint="Img.PNG and img.png are different files."
              />
              <Toggle
                checked={plan.resolver.allow_filename}
                onChange={(v) => setResolver({ allow_filename: v })}
                label="Match by file name alone"
                hint="Off by default: a same-named file in another folder may be a different image."
              />
            </div>
            {rules.length > 0 && (
              <div className="border-t border-line px-5 py-3">
                <div className="mb-1.5 text-xs font-medium text-stone-600">Learned rules</div>
                {rules.map((r) => (
                  <div key={r.source} className="flex items-center gap-1.5 py-0.5 font-mono text-xs text-stone-700">
                    <span className="truncate" title={r.source}>
                      {r.source}
                    </span>
                    <ArrowRight className="h-3 w-3 shrink-0 text-stone-400" />
                    <span className="truncate" title={r.target}>
                      {r.target || "(root)"}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-lg border border-line bg-white">
            <div className="border-b border-line px-5 py-4">
              <h2 className="text-base font-semibold tracking-tight">Path aliases</h2>
              <p className="mt-0.5 text-xs text-stone-500">Rewrite a path prefix before matching, e.g. /mnt/old/ → images/.</p>
            </div>
            <div className="space-y-2 px-5 py-3">
              {plan.resolver.aliases.map((a, i) => (
                <div key={i} className="flex items-center gap-1.5">
                  <input
                    className={`${inputClass} h-8 min-w-0 flex-1 font-mono text-xs`}
                    placeholder="/old/prefix/"
                    value={a.source}
                    onChange={(e) => setResolver({ aliases: plan.resolver.aliases.map((x, j) => (j === i ? { ...x, source: e.target.value } : x)) })}
                  />
                  <ArrowRight className="h-3.5 w-3.5 shrink-0 text-stone-400" />
                  <input
                    className={`${inputClass} h-8 min-w-0 flex-1 font-mono text-xs`}
                    placeholder="folder/in/zip/"
                    value={a.target}
                    onChange={(e) => setResolver({ aliases: plan.resolver.aliases.map((x, j) => (j === i ? { ...x, target: e.target.value } : x)) })}
                  />
                  <button className="p-1 text-stone-400 hover:text-rose-700" aria-label="Remove alias" onClick={() => setResolver({ aliases: plan.resolver.aliases.filter((_, j) => j !== i) })}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              <Button size="sm" variant="secondary" onClick={() => setResolver({ aliases: [...plan.resolver.aliases, { source: "", target: "" }] })}>
                <Plus className="h-3.5 w-3.5" /> Add alias
              </Button>
            </div>
          </div>

          <div className="rounded-lg border border-line bg-white">
            <div className="border-b border-line px-5 py-4">
              <h2 className="text-base font-semibold tracking-tight">Pinned files · {d.name}</h2>
              <p className="mt-0.5 text-xs text-stone-500">Kept with the dataset, so later versions resolve the same way.</p>
            </div>
            <div className="space-y-2 px-5 py-3">
              {pinned.map(([ref, path]) => (
                <div key={ref} className="flex items-center gap-2 text-xs">
                  <span className="min-w-0 flex-1 truncate font-mono" title={`${ref} → ${path}`}>
                    {ref} <span className="text-stone-400">→</span> {path}
                  </span>
                  <button className="p-1 text-stone-400 hover:text-rose-700" aria-label={`Unpin ${ref}`} onClick={() => pin(ref, null)}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              <div className="space-y-1.5 pt-1">
                <input className={`${inputClass} h-8 w-full font-mono text-xs`} placeholder="reference as written" value={manualRef} onChange={(e) => setManualRef(e.target.value)} />
                <input className={`${inputClass} h-8 w-full font-mono text-xs`} placeholder="path inside the archive" value={manualPath} onChange={(e) => setManualPath(e.target.value)} />
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={!manualRef.trim() || !manualPath.trim()}
                  onClick={() => {
                    pin(manualRef.trim(), manualPath.trim().replace(/^\/+/, ""));
                    setManualRef("");
                    setManualPath("");
                  }}
                >
                  <Pin className="h-3.5 w-3.5" /> Pin
                </Button>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
