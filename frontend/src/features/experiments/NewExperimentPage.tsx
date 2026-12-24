import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Field, inputClass } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState, Spinner } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { ModelLogo } from "@/components/ui/ModelLogo";
import { ConfigSummary } from "@/features/configs/ConfigSummary";
import { CollectionPicker, latestReady, type Selection } from "@/features/experiments/CollectionPicker";
import { experimentsApi } from "@/lib/api/endpoints";
import {
  useCollections,
  useCreateExperiment,
  useDatasets,
  useEvaluators,
  useInferenceConfigs,
  useModels,
  usePrompts,
} from "@/hooks/queries";
import type { InferenceConfig } from "@/lib/api/types";
import { fmtInt, humanize } from "@/lib/format";

type Scope = "smoke" | "per_subject" | "full";

// Default scoring per canonical task type (mirrors backend dataset_imports.domain.TASKS).
const EVALUATOR_FOR_TASK: Record<string, string> = {
  multiple_choice: "mcq_letter",
  math: "numeric_match",
  short_answer: "exact_match",
  classification: "exact_match",
  multimodal_qa: "exact_match",
  generation: "exact_match",
  chat: "exact_match",
};

type Source = "dataset" | "collection";

export function NewExperimentPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const datasets = useDatasets();
  const prompts = usePrompts();
  const models = useModels();
  const configs = useInferenceConfigs();
  const evaluators = useEvaluators();
  const create = useCreateExperiment();

  const [name, setName] = useState("");
  const [datasetSlug, setDatasetSlug] = useState(params.get("dataset") ?? "");
  const [split, setSplit] = useState("");
  const [promptVersionId, setPromptVersionId] = useState("");
  const [scope, setScope] = useState<Scope>("per_subject");
  const [perSubject, setPerSubject] = useState(10);
  const [seed, setSeed] = useState(0);
  const [evaluator, setEvaluator] = useState("mcq_letter");
  const [targets, setTargets] = useState<Record<string, string>>({}); // deployment_id → config_id
  const [provider, setProvider] = useState("all");
  const collections = useCollections();
  const usableCollections = useMemo(
    () => (collections.data ?? []).filter((c) => c.datasets.some((d) => (latestReady(d)?.num_samples ?? 0) > 0)),
    [collections.data],
  );
  const [source, setSource] = useState<Source>(params.get("collection") ? "collection" : "dataset");
  const [collectionSlug, setCollectionSlug] = useState(params.get("collection") ?? "");
  const collection = usableCollections.find((c) => c.slug === collectionSlug) ?? usableCollections[0];
  const [selection, setSelection] = useState<Selection>({});
  const [creating, setCreating] = useState<{ done: number; total: number; error?: string } | null>(null);
  const picked = useMemo(
    () =>
      (collection?.datasets ?? [])
        .map((d) => ({ d, splits: [...(selection[d.id] ?? [])] }))
        .filter((x) => x.splits.length > 0),
    [collection, selection],
  );
  const pickedSamples = picked.reduce(
    (n, { d, splits }) => n + splits.reduce((m, sp) => m + (latestReady(d)?.splits?.[sp] ?? 0), 0),
    0,
  );

  const readyDatasets = useMemo(() => (datasets.data ?? []).filter((d) => d.versions.some((v) => v.status === "ready")), [datasets.data]);
  const dataset = readyDatasets.find((d) => d.slug === datasetSlug);
  const version = dataset?.versions.filter((v) => v.status === "ready").sort((a, b) => b.version - a.version)[0];
  const splits = useMemo(() => Object.keys(version?.splits ?? {}), [version]);
  const prompt = prompts.data?.find((p) => p.versions.some((v) => v.id === promptVersionId));
  const promptVersion = prompt?.versions.find((v) => v.id === promptVersionId);
  // Few-shot exemplars come from another split (dev for MMLU); without one the prompt runs zero-shot.
  const fewshotSplit = splits.includes("dev") && split !== "dev" ? "dev" : (splits.find((s) => s !== split && s !== "test") ?? null);
  const wantedShots = promptVersion?.default_num_shots ?? 0;
  const numShots = fewshotSplit ? wantedShots : 0;
  const matchingPrompts = useMemo(
    () => (prompts.data ?? []).filter((p) => !dataset || p.task_type === dataset.task_type),
    [prompts.data, dataset],
  );

  useEffect(() => {
    if (!dataset && readyDatasets.length) setDatasetSlug(readyDatasets[0].slug);
  }, [readyDatasets, dataset]);
  // When the dataset changes: pick its eval split, a prompt for its task type and the default evaluator.
  useEffect(() => {
    if (!dataset) return;
    setSplit((cur) => (splits.includes(cur) ? cur : splits.includes("test") ? "test" : (splits[0] ?? "test")));
    setEvaluator(EVALUATOR_FOR_TASK[dataset.task_type] ?? "exact_match");
    const own = matchingPrompts.find((p) => p.slug.startsWith(`${dataset.slug}-`));
    const generic = matchingPrompts.find((p) => p.slug.startsWith("generic-"));
    const chosen = own ?? generic ?? matchingPrompts[0] ?? prompts.data?.[0];
    setPromptVersionId(chosen?.versions[0]?.id ?? "");
  }, [dataset?.slug]); // eslint-disable-line react-hooks/exhaustive-deps

  const numSubjects = source === "dataset" && version ? Object.keys(version.subsets).length : 0;
  const hasSubjects = numSubjects > 0;
  const testSize = source === "collection" ? pickedSamples : (version?.splits?.[split] ?? 0);
  const smokeSize = hasSubjects ? numSubjects * 2 : 10;
  const samplesPerRun =
    scope === "full" ? testSize : scope === "smoke" ? Math.min(smokeSize, testSize) : Math.min(hasSubjects ? numSubjects * perSubject : perSubject, testSize);

  const deployments = useMemo(
    () => (models.data ?? []).flatMap((m) => m.deployments.filter((d) => d.is_active).map((d) => ({ model: m, d }))),
    [models.data],
  );
  const providers = useMemo(() => [...new Set(deployments.map(({ model }) => model.provider))].sort(), [deployments]);
  const configsByModel = useMemo(() => {
    const map = new Map<string, InferenceConfig[]>();
    (configs.data ?? []).forEach((c) => c.model && map.set(c.model.id, [...(map.get(c.model.id) ?? []), c]));
    return map;
  }, [configs.data]);
  const configById = useMemo(() => new Map((configs.data ?? []).map((c) => [c.id, c])), [configs.data]);
  const visible = deployments.filter(({ model }) => provider === "all" || model.provider === provider);

  const toggleTarget = (depId: string, modelId: string) =>
    setTargets((t) => {
      const next = { ...t };
      if (next[depId]) delete next[depId];
      else {
        const options = configsByModel.get(modelId) ?? [];
        const preferred = options.find((c) => c.config_key.endsWith("--default")) ?? options[0];
        if (preferred) next[depId] = preferred.id;
      }
      return next;
    });

  const promptFor = (taskType: string, slug: string) => {
    const list = (prompts.data ?? []).filter((p) => p.task_type === taskType);
    const chosen = list.find((p) => p.slug.startsWith(`${slug}-`)) ?? list.find((p) => p.slug.startsWith("generic-")) ?? list[0];
    return chosen;
  };
  const targetList = () => Object.entries(targets).map(([deployment_id, inference_config_id]) => ({ deployment_id, inference_config_id }));

  /** One experiment per selected dataset, each on the JSONL files (splits) picked for it. */
  const submitCollection = async () => {
    setCreating({ done: 0, total: picked.length });
    const ids: string[] = [];
    try {
      for (const { d, splits } of picked) {
        const p = promptFor(d.task_type, d.slug);
        if (!p) throw new Error(`No prompt for ${humanize(d.task_type)} tasks (${d.name})`);
        const exp = await experimentsApi.create({
          name: `${name || collection!.name} · ${d.name}`,
          dataset_slug: d.slug,
          dataset_version: latestReady(d)?.version,
          prompt_version_id: p.versions[0].id,
          protocol: {
            split: splits[0],
            splits,
            num_shots: 0,
            fewshot_split: null,
            max_samples_per_subset: null,
            max_samples: scope === "full" ? null : scope === "smoke" ? 10 : perSubject,
            sample_seed: seed,
            evaluator: EVALUATOR_FOR_TASK[d.task_type] ?? "exact_match",
          },
          targets: targetList(),
          start: true,
        });
        ids.push(exp.id);
        setCreating({ done: ids.length, total: picked.length });
      }
      navigate(ids.length === 1 ? `/experiments/${ids[0]}` : "/experiments");
    } catch (e) {
      setCreating({ done: ids.length, total: picked.length, error: (e as Error).message });
    }
  };

  const submit = () => {
    if (source === "collection") {
      void submitCollection();
      return;
    }
    create.mutate(
      {
        name: name || `${dataset?.name ?? datasetSlug} · ${new Date().toLocaleString()}`,
        dataset_slug: datasetSlug,
        prompt_version_id: promptVersionId,
        protocol: {
          split,
          num_shots: numShots,
          fewshot_split: numShots ? fewshotSplit : null,
          max_samples_per_subset: !hasSubjects || scope === "full" ? null : scope === "smoke" ? 2 : perSubject,
          max_samples: hasSubjects || scope === "full" ? null : scope === "smoke" ? smokeSize : perSubject,
          sample_seed: seed,
          evaluator,
        },
        targets: Object.entries(targets).map(([deployment_id, inference_config_id]) => ({ deployment_id, inference_config_id })),
        start: true,
      },
      { onSuccess: (exp) => navigate(`/experiments/${exp.id}`) },
    );
  };

  if (datasets.isLoading || prompts.isLoading || models.isLoading || configs.isLoading || collections.isLoading) return <Spinner />;
  if (!readyDatasets.length) {
    return (
      <Card className="p-8 text-center text-sm text-stone-600">
        No dataset is ready yet. <Link className="link" to="/datasets/import">Import a dataset first →</Link>
      </Card>
    );
  }

  const selectedTargets = Object.keys(targets).length;
  const missingCreds = deployments.filter(({ d }) => targets[d.id] && !d.credential_configured);

  return (
    <>
      <PageHeader title="Run a benchmark" description="Everything you choose here is frozen into the experiment manifest, so the result is reproducible." />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <CardHeader
              title="1 · Benchmark & prompt"
              actions={
                usableCollections.length > 0 && (
                  <Tabs
                    tabs={[
                      { value: "dataset", label: "Dataset" },
                      { value: "collection", label: "Collection" },
                    ]}
                    value={source}
                    onChange={setSource}
                  />
                )
              }
            />
            {source === "collection" && collection ? (
              <div className="space-y-4 p-5">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Experiment name" hint="Each dataset's name is added to it.">
                    <input className={`${inputClass} w-full`} placeholder={collection.name} value={name} onChange={(e) => setName(e.target.value)} />
                  </Field>
                  <Field label="Collection" hint="Pick datasets or single JSONL files below; referenced assets come along automatically.">
                    <select
                      className={`${inputClass} w-full`}
                      value={collection.slug}
                      onChange={(e) => {
                        setCollectionSlug(e.target.value);
                        setSelection({});
                      }}
                    >
                      {usableCollections.map((c) => (
                        <option key={c.slug} value={c.slug}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <CollectionPicker collection={collection} selection={selection} onSelection={setSelection} />
                <p className="text-xs text-stone-500">
                  Prompt and evaluator are chosen per dataset from its task type. Each selected dataset becomes its own experiment.
                </p>
              </div>
            ) : (
            <div className="grid gap-4 p-5 sm:grid-cols-2">
              <Field label="Experiment name">
                <input className={`${inputClass} w-full`} placeholder="e.g. MMLU baseline — Gemini 2.5" value={name} onChange={(e) => setName(e.target.value)} />
              </Field>
              <Field
                label="Dataset"
                hint={version && `v${version.version} · ${humanize(dataset?.task_type ?? "")} · ${fmtInt(version.num_samples)} samples${hasSubjects ? ` · ${numSubjects} subjects` : ""}`}
              >
                <select className={`${inputClass} w-full`} value={datasetSlug} onChange={(e) => setDatasetSlug(e.target.value)}>
                  {readyDatasets.map((d) => <option key={d.slug} value={d.slug}>{d.name}</option>)}
                </select>
              </Field>
              <Field label="Evaluation split" hint={`${fmtInt(testSize)} samples`}>
                <select className={`${inputClass} w-full`} value={split} onChange={(e) => setSplit(e.target.value)}>
                  {splits.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </Field>
              <Field
                label="Prompt"
                hint={
                  promptVersion &&
                  (wantedShots && !fewshotSplit
                    ? `Needs ${wantedShots} exemplars but the dataset has no second split — runs 0-shot`
                    : `${numShots}-shot${numShots ? ` (exemplars from the ${fewshotSplit} split)` : ""}`)
                }
              >
                <select className={`${inputClass} w-full`} value={promptVersionId} onChange={(e) => setPromptVersionId(e.target.value)}>
                  {(matchingPrompts.length ? matchingPrompts : prompts.data!).flatMap((p) =>
                    p.versions.map((v) => <option key={v.id} value={v.id}>{p.name} · v{v.version}</option>),
                  )}
                </select>
              </Field>
              <Field label="Evaluator">
                <select className={`${inputClass} w-full`} value={evaluator} onChange={(e) => setEvaluator(e.target.value)}>
                  {evaluators.data?.map((ev) => <option key={ev.name} value={ev.name}>{ev.name} v{ev.version}</option>)}
                </select>
              </Field>
            </div>
            )}
          </Card>

          <Card>
            <CardHeader title="2 · Sample scope" subtitle="Free-tier API keys have low rate limits — start small, then run the full set." />
            <div className="space-y-3 p-5">
              {([
                ["smoke", "Smoke test", hasSubjects ? `2 per subject (~${smokeSize} questions)` : `${smokeSize} samples`],
                ["per_subject", hasSubjects ? "Stratified sample" : "Sample", hasSubjects ? "N questions per subject, seeded and reproducible" : "N samples, seeded and reproducible"],
                ["full", source === "collection" ? "Everything selected" : `Full ${split} split`, `All ${fmtInt(testSize)} samples`],
              ] as [Scope, string, string][]).map(([value, label, hint]) => (
                <label key={value} className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${scope === value ? "border-brand-400 bg-brand-50/50" : "border-stone-200"}`}>
                  <input type="radio" className="mt-1" checked={scope === value} onChange={() => setScope(value)} />
                  <div className="flex-1">
                    <div className="text-sm font-medium text-stone-900">{label}</div>
                    <div className="text-xs text-stone-500">{hint}</div>
                    {value === "per_subject" && scope === "per_subject" && (
                      <div className="mt-2 flex gap-3">
                        <Field label={hasSubjects ? "Per subject" : "Samples"}>
                          <input type="number" min={1} max={500} className={`${inputClass} w-28`} value={perSubject} onChange={(e) => setPerSubject(Math.max(1, Number(e.target.value)))} />
                        </Field>
                        <Field label="Seed">
                          <input type="number" className={`${inputClass} w-28`} value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
                        </Field>
                      </div>
                    )}
                  </div>
                </label>
              ))}
            </div>
          </Card>

          <Card>
            <CardHeader
              title="3 · Models & inference configs"
              subtitle="Each selected deployment becomes one run. Configs are the YAML files for that model."
              actions={
                providers.length > 1 && (
                  <Tabs
                    tabs={[{ value: "all", label: "All" }, ...providers.map((p) => ({ value: p, label: p }))]}
                    value={provider}
                    onChange={setProvider}
                  />
                )
              }
            />
            <div className="divide-y divide-stone-100">
              {visible.map(({ model, d }) => {
                const options = configsByModel.get(model.id) ?? [];
                const selected = targets[d.id] ? configById.get(targets[d.id]) : undefined;
                return (
                  <div key={d.id} className="px-5 py-3">
                    <div className="flex flex-wrap items-center gap-3">
                      <label className={`flex min-w-[14rem] flex-1 items-center gap-3 ${options.length ? "cursor-pointer" : "opacity-60"}`}>
                        <input type="checkbox" disabled={!options.length} checked={!!targets[d.id]} onChange={() => toggleTarget(d.id, model.id)} />
                        <ModelLogo provider={model.provider} model={`${model.slug} ${model.display_name}`} />
                        <div>
                          <div className="text-sm font-medium text-stone-900">{model.display_name}</div>
                          <div className="text-xs text-stone-500">
                            {model.provider} · {d.adapter} · {d.rate_limit_rpm ? `${d.rate_limit_rpm} RPM` : "no rate limit"}
                            {!d.credential_configured && <span className="ml-1 text-amber-700">· {d.credential_ref} not set</span>}
                          </div>
                        </div>
                      </label>
                      {!options.length ? (
                        <Link to={`/configs?model=${model.slug}`} className="link text-xs">No configs — add one →</Link>
                      ) : (
                        targets[d.id] !== undefined && (
                          <select className={`${inputClass} w-80`} value={targets[d.id]} onChange={(e) => setTargets((t) => ({ ...t, [d.id]: e.target.value }))}>
                            {options.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name} · {c.config_key.slice(model.slug.length + 2)}@v{c.version}
                              </option>
                            ))}
                          </select>
                        )
                      )}
                    </div>
                    {selected && (
                      <div className="mt-2 pl-7">
                        <ConfigSummary params={selected.params} options={selected.provider_options} />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </Card>
        </div>

        <div>
          <Card className="sticky top-20">
            <CardHeader title="Summary" />
            <dl className="space-y-2 p-5 text-sm">
              {source === "collection" ? (
                <>
                  <div className="flex justify-between"><dt className="text-stone-500">Collection</dt><dd className="font-medium">{collection?.name}</dd></div>
                  <div className="flex justify-between"><dt className="text-stone-500">Datasets</dt><dd className="font-medium">{picked.length}</dd></div>
                  {picked.map(({ d, splits }) => (
                    <div key={d.id} className="flex justify-between gap-3 text-xs text-stone-500">
                      <dt className="truncate">{d.name}</dt>
                      <dd className="truncate text-right font-mono">{splits.join(", ")}</dd>
                    </div>
                  ))}
                </>
              ) : (
                <>
                  <div className="flex justify-between"><dt className="text-stone-500">Benchmark</dt><dd className="font-medium">{dataset?.name}</dd></div>
                  <div className="flex justify-between"><dt className="text-stone-500">Prompt</dt><dd className="font-medium">{prompt?.slug}@v{promptVersion?.version}</dd></div>
                </>
              )}
              <div className="flex justify-between"><dt className="text-stone-500">Shots</dt><dd className="font-medium">{numShots}</dd></div>
              <div className="flex justify-between"><dt className="text-stone-500">Questions / run</dt><dd className="font-medium tabular-nums">{fmtInt(samplesPerRun)}</dd></div>
              <div className="flex justify-between"><dt className="text-stone-500">Runs</dt><dd className="font-medium">{selectedTargets * (source === "collection" ? picked.length : 1)}</dd></div>
              <div className="flex justify-between border-t border-stone-100 pt-2"><dt className="text-stone-500">Total API calls</dt><dd className="font-semibold tabular-nums">{fmtInt(samplesPerRun * selectedTargets)}</dd></div>
              {deployments.filter(({ d }) => targets[d.id] && d.rate_limit_rpm).map(({ model, d }) => (
                <div key={d.id} className="flex justify-between text-xs text-stone-500">
                  <dt>~time for {model.display_name}</dt>
                  <dd>{Math.ceil(samplesPerRun / d.rate_limit_rpm!)} min</dd>
                </div>
              ))}
            </dl>
            {missingCreds.length > 0 && (
              <div className="mx-5 mb-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
                {missingCreds.map(({ d }) => d.credential_ref).filter((v, i, a) => a.indexOf(v) === i).join(", ")} not set — those runs will
                auto-pause until you add the key to <code>.env</code> and restart the workers, then press Resume.
              </div>
            )}
            {create.error && <ErrorState error={create.error} />}
            {creating?.error && (
              <div className="mx-5 mb-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-800">
                Created {creating.done} of {creating.total}: {creating.error}
              </div>
            )}
            <div className="p-5 pt-0">
              <Button
                className="w-full"
                disabled={!selectedTargets || (source === "collection" ? !picked.length : !promptVersionId)}
                loading={create.isPending || (!!creating && !creating.error)}
                onClick={submit}
              >
                Start benchmark
              </Button>
              <p className="mt-2 text-center text-xs text-stone-500">{source === "collection" ? `${picked.length} ${picked.length === 1 ? "experiment" : "experiments"} · ` : ""}{scope === "full" ? (source === "collection" ? "Everything selected" : `Full ${split} split`) : scope === "smoke" ? "Smoke test" : hasSubjects ? `${perSubject} per subject` : `${perSubject} samples`} · seed {seed}</p>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
