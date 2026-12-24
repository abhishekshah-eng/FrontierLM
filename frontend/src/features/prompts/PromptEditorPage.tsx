import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { FileUp, Lock } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  useBlocker,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, inputClass } from "@/components/ui/Field";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { MetaLine, PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState, Spinner } from "@/components/ui/States";
import { TASK_LABEL, taskLabel } from "@/features/datasets/taskTypes";
import { queryKeys, useModels, usePrompt } from "@/hooks/queries";
import { useDebounced } from "@/hooks/useDebounced";
import { promptsApi } from "@/lib/api/endpoints";
import type {
  PromptTemplate,
  PromptText,
  PromptVersion,
} from "@/lib/api/types";
import { fmtDateTime } from "@/lib/format";

import { PromptPreview } from "./PromptPreview";

interface Form {
  name: string;
  description: string;
  task_type: string;
  model_id: string; // "" = any model
  system: string;
  user: string;
  shots: number;
  notes: string;
}

const EMPTY: Form = {
  name: "",
  description: "",
  task_type: "multiple_choice",
  model_id: "",
  system: "",
  user: "",
  shots: 0,
  notes: "",
};

const fromPrompt = (p: PromptTemplate, v: PromptVersion | undefined): Form => ({
  name: p.name,
  description: p.description,
  task_type: p.task_type,
  model_id: p.model?.id ?? "",
  system: v?.system_prompt ?? "",
  user: v?.user_template ?? "",
  shots: v?.default_num_shots ?? 0,
  notes: v?.notes ?? "",
});

const text = (f: Form): PromptText => ({
  system_prompt: f.system.trim() ? f.system : null,
  user_template: f.user,
  default_num_shots: f.shots,
  notes: f.notes,
});

const ACCEPT = ".txt,.md,.pdf,text/plain,text/markdown,application/pdf";
const BUILT_IN = new Set(["letters", "examples", "input"]);

export function PromptEditorPage() {
  const { slug } = useParams();
  const isNew = !slug;
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const prompt = usePrompt(slug);
  const models = useModels();

  const p = prompt.data;
  const vNum = Number(params.get("v")) || p?.versions[0]?.version;
  const version = p?.versions.find((v) => v.version === vNum);

  const [form, setForm] = useState<Form>(EMPTY);
  const [base, setBase] = useState<Form>(EMPTY);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [importInfo, setImportInfo] = useState<string | null>(null);

  // Load the prompt / version into the form (and for a new prompt, take ?model= from the link).
  useEffect(() => {
    if (isNew) {
      const m = models.data?.find((x) => x.slug === params.get("model"));
      const f = { ...EMPTY, model_id: m?.id ?? "" };
      setForm(f);
      setBase(f);
    } else if (p) {
      const f = fromPrompt(p, version);
      setForm(f);
      setBase(f);
    }
  }, [isNew, p, version?.id, models.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setForm((f) => ({ ...f, [k]: v }));
    setSaved(null);
    setError(null);
  };
  const detailsDirty =
    form.name !== base.name ||
    form.description !== base.description ||
    form.task_type !== base.task_type ||
    form.model_id !== base.model_id;
  const textDirty =
    form.system !== base.system ||
    form.user !== base.user ||
    form.shots !== base.shots ||
    form.notes !== base.notes;
  const dirty = detailsDirty || textDirty;

  // Don't lose edits: confirm before leaving the page or switching versions.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && !busy && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state === "blocked") {
      if (window.confirm("You have unsaved changes. Leave without saving?"))
        blocker.proceed();
      else blocker.reset();
    }
  }, [blocker]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // Variables and syntax errors while typing (no record needed).
  const draftKey = useDebounced(JSON.stringify([form.system, form.user]), 300);
  const draft = useMemo(() => {
    const [system, user] = JSON.parse(draftKey) as [string, string];
    return { system, user };
  }, [draftKey]);
  const check = useQuery({
    queryKey: ["prompt-check", draft],
    queryFn: () =>
      promptsApi.render({
        system_prompt: draft.system || null,
        user_template: draft.user,
      }),
    enabled: !!(draft.user.trim() || draft.system.trim()),
    placeholderData: (prev) => prev,
  });
  const variables = (check.data?.variables ?? []).filter(
    (v) => !BUILT_IN.has(v),
  );
  const syntaxError = check.data?.error ?? null;

  const taskOptions = useMemo(() => {
    const keys = Object.keys(TASK_LABEL);
    return form.task_type && !keys.includes(form.task_type)
      ? [...keys, form.task_type]
      : keys;
  }, [form.task_type]);

  const used = version?.experiments ?? 0;
  const canUpdate = !isNew && !!version && used === 0;
  const valid = !!form.name.trim() && !!form.user.trim() && !syntaxError;

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    setSaved(null);
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: queryKeys.prompts });
  };

  const create = () =>
    run("create", async () => {
      const created = await promptsApi.create({
        name: form.name.trim(),
        description: form.description,
        task_type: form.task_type,
        model_id: form.model_id || null,
        ...text(form),
      });
      setBase(form); // so the unsaved-changes guard lets us navigate
      await refresh();
      navigate(`/prompts/${created.slug}`, { replace: true });
    });

  const saveDetails = () =>
    run("details", async () => {
      await promptsApi.update(slug!, {
        name: form.name.trim(),
        description: form.description,
        task_type: form.task_type,
        model_id: form.model_id || null,
      });
      setBase((b) => ({
        ...b,
        name: form.name.trim(),
        description: form.description,
        task_type: form.task_type,
        model_id: form.model_id,
      }));
      await refresh();
      setSaved("Details saved.");
    });

  const saveNewVersion = () =>
    run("new", async () => {
      if (detailsDirty) await saveDetailsSilently();
      const before = new Set(p!.versions.map((v) => v.version));
      const v = await promptsApi.addVersion(slug!, text(form));
      setBase(form);
      await refresh();
      setParams({ v: String(v.version) }, { replace: true });
      setSaved(
        before.has(v.version)
          ? `Nothing new: this text is already v${v.version}.`
          : `Saved as v${v.version}.`,
      );
    });

  const updateVersion = () =>
    run("update", async () => {
      if (detailsDirty) await saveDetailsSilently();
      await promptsApi.editVersion(slug!, version!.version, text(form));
      setBase(form);
      await refresh();
      setSaved(`Updated v${version!.version}.`);
    });

  const saveDetailsSilently = () =>
    promptsApi.update(slug!, {
      name: form.name.trim(),
      description: form.description,
      task_type: form.task_type,
      model_id: form.model_id || null,
    });

  const switchVersion = (n: number) => {
    if (
      textDirty &&
      !window.confirm("Discard your unsaved edits to this version?")
    )
      return;
    setParams({ v: String(n) }, { replace: true });
    setSaved(null);
    setError(null);
  };

  const importFile = async (field: "system" | "user", file: File) => {
    setImportInfo(null);
    setError(null);
    if (
      form[field].trim() &&
      !window.confirm(
        `Replace the current ${field === "system" ? "system prompt" : "user template"} with ${file.name}?`,
      )
    )
      return;
    await run("import", async () => {
      const out = await promptsApi.extract(file);
      set(field, out.text);
      if (isNew && !form.name.trim())
        set("name", file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "));
      setImportInfo(
        `Imported ${out.name}${out.pages ? ` (${out.pages} page${out.pages === 1 ? "" : "s"})` : ""}${out.truncated ? ", cut to 200,000 characters" : ""}. Review it, then save.`,
      );
    });
  };

  if (!isNew && prompt.isLoading) return <Spinner />;
  if (!isNew && prompt.error) return <ErrorState error={prompt.error} />;
  if (!isNew && !p) return <EmptyState title="Prompt not found" />;

  const model = models.data?.find((m) => m.id === form.model_id);
  const totalUsed = p?.versions.reduce((n, v) => n + v.experiments, 0) ?? 0;

  return (
    <>
      <PageHeader
        title={isNew ? "New prompt" : p!.name}
        meta={
          isNew ? undefined : (
            <MetaLine
              items={[
                p!.model ? (
                  <span className="flex items-center gap-1.5">
                    <ModelLogo
                      provider={p!.model.provider}
                      model={p!.model.slug}
                      size="sm"
                    />
                    {p!.model.display_name}
                  </span>
                ) : (
                  "Any model"
                ),
                taskLabel(p!.task_type),
                [
                  p!.versions.length,
                  p!.versions.length === 1 ? "version" : "versions",
                ],
                [totalUsed, totalUsed === 1 ? "experiment" : "experiments"],
                <span className="font-mono">{p!.slug}</span>,
              ]}
            />
          )
        }
        description={
          isNew
            ? "Write the prompt or import it from a .txt or .pdf file. Use {{ question }}, {{ choices }} and other record fields as variables."
            : p!.description || undefined
        }
      />

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_24rem] xl:grid-cols-[minmax(0,1fr)_28rem]">
        <div className="space-y-6">
          <Card>
            <CardHeader
              title="Details"
              subtitle={
                isNew
                  ? "The model is optional and can be changed later."
                  : "Changing these doesn't create a new version."
              }
              actions={
                !isNew &&
                detailsDirty && (
                  <Button
                    size="sm"
                    loading={busy === "details"}
                    disabled={!form.name.trim() || !!busy}
                    onClick={saveDetails}
                  >
                    Save details
                  </Button>
                )
              }
            />
            <div className="grid gap-4 p-5 sm:grid-cols-2">
              <Field label="Name">
                <input
                  className={`${inputClass} w-full`}
                  value={form.name}
                  onChange={(e) => set("name", e.target.value)}
                  placeholder="e.g. Gemini MCQ, strict letter"
                />
              </Field>
              <Field
                label="Model"
                hint={
                  model
                    ? `Written for ${model.display_name}`
                    : "Works with any model"
                }
              >
                <select
                  className={`${inputClass} w-full`}
                  value={form.model_id}
                  onChange={(e) => set("model_id", e.target.value)}
                >
                  <option value="">Any model</option>
                  {models.data?.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.display_name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field
                label="Task type"
                hint="Experiments offer this prompt for datasets of the same task type."
              >
                <select
                  className={`${inputClass} w-full`}
                  value={form.task_type}
                  onChange={(e) => set("task_type", e.target.value)}
                >
                  {taskOptions.map((t) => (
                    <option key={t} value={t}>
                      {taskLabel(t)}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Description">
                <input
                  className={`${inputClass} w-full`}
                  value={form.description}
                  onChange={(e) => set("description", e.target.value)}
                  placeholder="Optional"
                />
              </Field>
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Prompt"
              subtitle={
                isNew ? (
                  "Becomes v1 when you create the prompt."
                ) : version ? (
                  <>
                    Editing v{version.version} · saved{" "}
                    {fmtDateTime(version.edited_at ?? version.created_at)}
                    {version.edited_at && " (updated in place)"}
                  </>
                ) : undefined
              }
              actions={
                !isNew &&
                p!.versions.length > 1 && (
                  <select
                    aria-label="Version"
                    className="h-8 rounded-md border border-stone-300 bg-white px-2 pr-7 text-sm text-stone-800"
                    value={vNum}
                    onChange={(e) => switchVersion(Number(e.target.value))}
                  >
                    {p!.versions.map((v, i) => (
                      <option key={v.id} value={v.version}>
                        v{v.version}
                        {i === 0 ? " (latest)" : ""}
                      </option>
                    ))}
                  </select>
                )
              }
            />
            <div className="space-y-5 p-5">
              <TextArea
                label="System prompt"
                hint="Optional. Sent as the system message."
                value={form.system}
                onChange={(v) => set("system", v)}
                onFile={(f) => importFile("system", f)}
                rows={4}
                placeholder="You are an expert. Answer with a single letter."
                disabled={busy === "import"}
              />
              <TextArea
                label="User template"
                hint={
                  <>
                    Jinja template rendered for every record:{" "}
                    <code>{"{{ question }}"}</code>,{" "}
                    <code>
                      {
                        "{% for c in choices %}{{ letters[loop.index0] }}. {{ c }}{% endfor %}"
                      }
                    </code>
                    , few-shot <code>{"{{ examples }}"}</code>.
                  </>
                }
                value={form.user}
                onChange={(v) => set("user", v)}
                onFile={(f) => importFile("user", f)}
                rows={12}
                placeholder={
                  "{{ question }}\n\n{% for c in choices %}{{ letters[loop.index0] }}. {{ c }}\n{% endfor %}\nAnswer:"
                }
                disabled={busy === "import"}
              />
              {importInfo && (
                <p className="text-sm text-emerald-700">{importInfo}</p>
              )}

              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-stone-500">Variables:</span>
                {syntaxError ? (
                  <span className="text-rose-700">{syntaxError}</span>
                ) : variables.length ? (
                  variables.map((v) => (
                    <code
                      key={v}
                      className="rounded border border-line bg-subtle px-1.5 py-0.5 text-xs text-stone-800"
                    >
                      {v}
                    </code>
                  ))
                ) : (
                  <span className="text-stone-400">none</span>
                )}
              </div>

              <div className="grid gap-4 sm:grid-cols-[10rem_minmax(0,1fr)]">
                <Field label="Few-shot examples" hint="Default per run">
                  <input
                    type="number"
                    min={0}
                    max={25}
                    className={`${inputClass} w-full`}
                    value={form.shots}
                    onChange={(e) =>
                      set(
                        "shots",
                        Math.max(0, Math.min(25, Number(e.target.value) || 0)),
                      )
                    }
                  />
                </Field>
                <Field
                  label="Version note"
                  hint="What changed, e.g. “stricter answer format”"
                >
                  <input
                    className={`${inputClass} w-full`}
                    value={form.notes}
                    onChange={(e) => set("notes", e.target.value)}
                    placeholder="Optional"
                  />
                </Field>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line bg-subtle px-5 py-4">
              <div className="min-w-0 text-sm">
                {error ? (
                  <span className="text-rose-700">{error}</span>
                ) : saved ? (
                  <span className="text-emerald-700">{saved}</span>
                ) : !isNew && used > 0 ? (
                  <span className="flex items-center gap-1.5 text-stone-600">
                    <Lock className="h-3.5 w-3.5" />v{version!.version} was used
                    by {used} experiment{used === 1 ? "" : "s"}, so it is
                    frozen. Save your edits as a new version.
                  </span>
                ) : dirty ? (
                  <span className="text-stone-600">Unsaved changes</span>
                ) : null}
              </div>
              <div className="flex flex-wrap gap-2">
                {dirty && (
                  <Button
                    variant="ghost"
                    disabled={!!busy}
                    onClick={() => {
                      setForm(base);
                      setError(null);
                      setImportInfo(null);
                    }}
                  >
                    Discard
                  </Button>
                )}
                {isNew ? (
                  <Button
                    loading={busy === "create"}
                    disabled={!valid || !!busy}
                    onClick={create}
                  >
                    Create prompt
                  </Button>
                ) : (
                  <>
                    <Button
                      variant="secondary"
                      loading={busy === "update"}
                      disabled={!canUpdate || !textDirty || !valid || !!busy}
                      title={
                        used
                          ? "Used by an experiment: save as a new version"
                          : `Overwrite v${version?.version}`
                      }
                      onClick={updateVersion}
                    >
                      Update v{version?.version}
                    </Button>
                    <Button
                      loading={busy === "new"}
                      disabled={!textDirty || !valid || !!busy}
                      onClick={saveNewVersion}
                    >
                      Save as new version
                    </Button>
                  </>
                )}
              </div>
            </div>
          </Card>

          {!isNew && (
            <VersionsTable prompt={p!} current={vNum} onPick={switchVersion} />
          )}
        </div>

        <div className="lg:sticky lg:top-6">
          <PromptPreview
            system={form.system}
            user={form.user}
            shots={form.shots}
            taskType={form.task_type}
          />
        </div>
      </div>
    </>
  );
}

function TextArea({
  label,
  hint,
  value,
  onChange,
  onFile,
  rows,
  placeholder,
  disabled,
}: {
  label: string;
  hint: React.ReactNode;
  value: string;
  onChange: (v: string) => void;
  onFile: (f: File) => void;
  rows: number;
  placeholder: string;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between gap-3">
        <span className="text-sm font-medium text-stone-800">{label}</span>
        <button
          type="button"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:text-brand-800 disabled:opacity-50"
          onClick={() => input.current?.click()}
          disabled={disabled}
        >
          <FileUp className="h-3.5 w-3.5" />
          Import .txt or .pdf
        </button>
        <input
          ref={input}
          type="file"
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) onFile(f);
          }}
        />
      </div>
      <textarea
        className={clsx(
          "block w-full resize-y rounded-md border border-stone-300 bg-white px-3 py-2.5 font-mono text-[13px] leading-relaxed text-stone-900",
          "placeholder:text-stone-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20",
        )}
        rows={rows}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        spellCheck={false}
      />
      <span className="mt-1 block text-xs text-stone-500">{hint}</span>
    </div>
  );
}

function VersionsTable({
  prompt,
  current,
  onPick,
}: {
  prompt: PromptTemplate;
  current: number | undefined;
  onPick: (v: number) => void;
}) {
  return (
    <Card>
      <CardHeader
        title="Versions"
        subtitle="A version used by an experiment is frozen, so results keep the exact text they ran with."
      />
      <div className="overflow-x-auto">
        <table className="table-base">
          <thead>
            <tr>
              <th>Version</th>
              <th>Saved</th>
              <th>Note</th>
              <th className="text-right">Shots</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {prompt.versions.map((v) => (
              <tr
                key={v.id}
                className={clsx(
                  "cursor-pointer",
                  v.version === current && "bg-subtle",
                )}
                onClick={() => onPick(v.version)}
              >
                <td>
                  <span className="font-medium text-stone-900">
                    v{v.version}
                  </span>
                  {v.version === prompt.versions[0].version && (
                    <Badge tone="brand" className="ml-2">
                      Latest
                    </Badge>
                  )}
                </td>
                <td className="text-stone-600">
                  {fmtDateTime(v.edited_at ?? v.created_at)}
                  {v.edited_at && (
                    <span className="ml-1 text-xs text-stone-500">
                      (updated)
                    </span>
                  )}
                </td>
                <td className="max-w-[18rem] truncate text-stone-700">
                  {v.notes || <span className="text-stone-400">—</span>}
                </td>
                <td className="text-right tabular-nums">
                  {v.default_num_shots}
                </td>
                <td className="whitespace-normal text-xs">
                  {v.experiments ? (
                    <span className="inline-flex items-center gap-1 text-stone-600">
                      <Lock className="h-3 w-3" /> Frozen · used by{" "}
                      {v.experiments} experiment{v.experiments === 1 ? "" : "s"}
                    </span>
                  ) : (
                    <span className="text-stone-500">Editable</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
