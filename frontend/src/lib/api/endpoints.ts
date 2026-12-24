/** One function per backend endpoint, grouped by resource. */

import { API_BASE, apiFetch } from "./client";
import type {
  ExternalBenchmark,
  ExternalBenchmarkPatch,
  ExternalCategory,
  ExternalLab,
  ExternalModel,
  ExternalSource,
  ExternalSyncRun,
  Ledger,
  ManualScoreIn,
  BenchmarkInfo,
  Dataset,
  DatasetImport,
  DatasetImportSummary,
  DatasetLoader,
  DatasetTarget,
  HfDescribe,
  HfSearchResult,
  ImportFile,
  ImportOptions,
  MappingSpec,
  PreviewResult,
  SamplingSpec,
  ValidationPolicy,
  DatasetSample,
  DatasetVersion,
  EvaluationRun,
  Evaluator,
  Experiment,
  ExperimentCreate,
  ExperimentProgress,
  ExperimentSummary,
  ConfigValidation,
  ConnectionTest,
  IntegrationCreate,
  ProviderConnection,
  ProviderInfo,
  ProviderModel,
  InferenceConfig,
  InferenceConfigDetail,
  Leaderboard,
  Model,
  ModelScore,
  Overview,
  Page,
  PromptTemplate,
  RunDetail,
  SampleDetail,
  SampleRow,
  ScoreOutcome,
  UUID,
} from "./types";

export const leaderboardApi = {
  overview: () => apiFetch<Overview>("/overview"),
  benchmarks: () => apiFetch<BenchmarkInfo[]>("/benchmarks"),
  leaderboard: (slug: string, allRuns = false) =>
    apiFetch<Leaderboard>(`/leaderboard/${slug}`, { query: { all_runs: allRuns } }),
  modelScores: (slug: string) => apiFetch<ModelScore[]>(`/models/${slug}/scores`),
};

export const datasetsApi = {
  list: () => apiFetch<Dataset[]>("/datasets"),
  get: (slug: string) => apiFetch<Dataset>(`/datasets/${slug}`),
  loaders: () => apiFetch<DatasetLoader[]>("/datasets/loaders"),
  import: (loader: string, options: Record<string, unknown> = {}) =>
    apiFetch<DatasetVersion>("/datasets/import", { method: "POST", body: { loader, options } }),
  samples: (slug: string, version: number, q: { split?: string; subset?: string; q?: string; limit?: number; offset?: number }) =>
    apiFetch<Page<DatasetSample>>(`/datasets/${slug}/versions/${version}/samples`, { query: q }),
};

export const assetUrl = (assetId: string) => `${API_BASE}/assets/${assetId}`;

type ImportConfig = {
  mapping?: Partial<MappingSpec>;
  sampling?: Partial<SamplingSpec>;
  validation?: Partial<ValidationPolicy>;
  target?: DatasetTarget;
};
export type ImportSourceIn =
  | { type: "upload"; name?: string }
  | { type: "url"; url: string; name?: string }
  | { type: "huggingface"; repo: string; config?: string | null; splits?: string[] | null; name?: string }
  | { type: "dataset_version"; dataset_slug: string; version: number; name?: string };

export const importsApi = {
  options: () => apiFetch<ImportOptions>("/imports/options"),
  list: (q: { q?: string; status?: string; limit?: number; offset?: number } = {}) =>
    apiFetch<Page<DatasetImportSummary>>("/imports", { query: q }),
  get: (id: UUID) => apiFetch<DatasetImport>(`/imports/${id}`),
  create: (source: ImportSourceIn, target?: DatasetTarget) =>
    apiFetch<DatasetImport>("/imports", { method: "POST", body: { source, target } }),
  remove: (id: UUID) => apiFetch<void>(`/imports/${id}`, { method: "DELETE" }),
  addFile: (id: UUID, file: { name: string; size: number; content_type?: string }) =>
    apiFetch<ImportFile>(`/imports/${id}/files`, { method: "POST", body: file }),
  completeFile: (id: UUID, fileId: string) =>
    apiFetch<ImportFile>(`/imports/${id}/files/${fileId}/complete`, { method: "POST" }),
  removeFile: (id: UUID, fileId: string) => apiFetch<void>(`/imports/${id}/files/${fileId}`, { method: "DELETE" }),
  inspect: (id: UUID) => apiFetch<DatasetImport>(`/imports/${id}/inspect`, { method: "POST" }),
  configure: (id: UUID, body: ImportConfig) => apiFetch<DatasetImport>(`/imports/${id}/config`, { method: "PUT", body }),
  preview: (id: UUID, mapping: Partial<MappingSpec>) =>
    apiFetch<PreviewResult>(`/imports/${id}/preview`, { method: "POST", body: { mapping } }),
  estimate: (id: UUID, sampling: Partial<SamplingSpec>) =>
    apiFetch<{ population: number | null; selected: number | null; seed: number | null }>(`/imports/${id}/estimate`, {
      method: "POST",
      body: { sampling },
    }),
  start: (id: UUID, body: ImportConfig) => apiFetch<DatasetImport>(`/imports/${id}/start`, { method: "POST", body }),
  retry: (id: UUID) => apiFetch<DatasetImport>(`/imports/${id}/retry`, { method: "POST" }),
  cancel: (id: UUID) => apiFetch<DatasetImport>(`/imports/${id}/cancel`, { method: "POST" }),
  hfSearch: (q: string) => apiFetch<HfSearchResult[]>("/imports/huggingface/search", { query: { q } }),
  hfDescribe: (repo: string) => apiFetch<HfDescribe>("/imports/huggingface/describe", { query: { repo } }),
};

export const promptsApi = {
  list: () => apiFetch<PromptTemplate[]>("/prompts"),
};

export const registryApi = {
  models: () => apiFetch<Model[]>("/models"),
  model: (slug: string) => apiFetch<Model>(`/models/${slug}`),
  providers: () => apiFetch<ProviderInfo[]>("/providers"),
  providerModels: (body: ProviderConnection) =>
    apiFetch<ProviderModel[]>("/providers/models", { method: "POST", body }),
  testConnection: (body: ProviderConnection) =>
    apiFetch<ConnectionTest>("/providers/test", { method: "POST", body }),
  createIntegration: (body: IntegrationCreate) =>
    apiFetch<Model>("/integrations", { method: "POST", body }),
};

export const externalApi = {
  ledger: (slug: string) => apiFetch<Ledger>(`/models/${slug}/ledger`),
  sources: () => apiFetch<ExternalSource[]>("/external/sources"),
  patchSource: (slug: string, body: { enabled?: boolean; schedule_hours?: number; clear_schedule?: boolean }) =>
    apiFetch<ExternalSource[]>(`/external/sources/${slug}`, { method: "PATCH", body }),
  saveKey: (slug: string, api_key: string) =>
    apiFetch<ExternalSource[]>(`/external/sources/${slug}/key`, { method: "PUT", body: { api_key } }),
  removeKey: (slug: string) => apiFetch<ExternalSource[]>(`/external/sources/${slug}/key`, { method: "DELETE" }),
  sync: (slug: string) => apiFetch<ExternalSyncRun>(`/external/sources/${slug}/sync`, { method: "POST" }),
  runs: (slug: string) => apiFetch<ExternalSyncRun[]>(`/external/sources/${slug}/runs`),
  categories: () => apiFetch<ExternalCategory[]>("/external/categories"),
  labs: () => apiFetch<ExternalLab[]>("/external/labs"),
  benchmarks: (q: { q?: string; category?: string } = {}) =>
    apiFetch<ExternalBenchmark[]>("/external/benchmarks", { query: q }),
  patchBenchmark: (key: string, body: ExternalBenchmarkPatch) =>
    apiFetch<ExternalBenchmark>(`/external/benchmarks/${encodeURIComponent(key)}`, { method: "PATCH", body }),
  models: (q: { state?: string; source?: string; q?: string; limit?: number; offset?: number }) =>
    apiFetch<Page<ExternalModel>>("/external/models", { query: q }),
  link: (id: UUID, body: { model_slug?: string | null; ignore?: boolean }) =>
    apiFetch<void>(`/external/models/${id}/link`, { method: "PUT", body }),
  addScore: (body: ManualScoreIn) => apiFetch<{ id: UUID }>("/external/scores", { method: "POST", body }),
  deleteScore: (id: UUID) => apiFetch<void>(`/external/scores/${id}`, { method: "DELETE" }),
};

export const configsApi = {
  list: (q: { model?: string; provider?: string } = {}) =>
    apiFetch<InferenceConfig[]>("/inference-configs", { query: q }),
  get: (key: string) => apiFetch<InferenceConfigDetail>(`/inference-configs/${key}`),
  validate: (yaml: string) =>
    apiFetch<ConfigValidation>("/inference-configs/validate", { method: "POST", body: { yaml } }),
  create: (yaml: string) => apiFetch<InferenceConfig>("/inference-configs", { method: "POST", body: { yaml } }),
};

export const experimentsApi = {
  list: () => apiFetch<ExperimentSummary[]>("/experiments"),
  get: (id: UUID) => apiFetch<Experiment>(`/experiments/${id}`),
  progress: (id: UUID) => apiFetch<ExperimentProgress>(`/experiments/${id}/progress`),
  create: (body: ExperimentCreate) => apiFetch<Experiment>("/experiments", { method: "POST", body }),
  action: (id: UUID, action: "start" | "pause" | "resume" | "cancel") =>
    apiFetch<Experiment>(`/experiments/${id}/${action}`, { method: "POST" }),
};

export const runsApi = {
  get: (id: UUID) => apiFetch<RunDetail>(`/runs/${id}`),
  samples: (
    id: UUID,
    q: { subset?: string; outcome?: ScoreOutcome | ""; search?: string; limit?: number; offset?: number },
  ) => apiFetch<Page<SampleRow>>(`/runs/${id}/samples`, { query: q }),
  sample: (id: UUID, jobId: UUID) => apiFetch<SampleDetail>(`/runs/${id}/samples/${jobId}`),
  evaluations: (id: UUID) => apiFetch<EvaluationRun[]>(`/runs/${id}/evaluations`),
  rescore: (id: UUID, evaluator?: string) =>
    apiFetch<EvaluationRun>(`/runs/${id}/evaluations`, { method: "POST", body: { evaluator } }),
};

export const evaluationApi = {
  evaluators: () => apiFetch<Evaluator[]>("/evaluators"),
};
