/** One function per backend endpoint, grouped by resource. */

import { API_BASE, apiFetch } from "./client";
import type {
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
  PromptCreate,
  PromptDetails,
  PromptDraft,
  PromptFileText,
  PromptTemplate,
  ResponseDetail,
  ResponseQuery,
  ResponseRow,
  RunUsage,
  PromptText,
  PromptVersion,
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
  list: (model?: string) => apiFetch<PromptTemplate[]>("/prompts", { query: { model } }),
  get: (slug: string) => apiFetch<PromptTemplate>(`/prompts/${slug}`),
  create: (body: PromptCreate) => apiFetch<PromptTemplate>("/prompts", { method: "POST", body }),
  update: (slug: string, body: PromptDetails) => apiFetch<PromptTemplate>(`/prompts/${slug}`, { method: "PATCH", body }),
  addVersion: (slug: string, body: PromptText) =>
    apiFetch<PromptVersion>(`/prompts/${slug}/versions`, { method: "POST", body }),
  editVersion: (slug: string, version: number, body: PromptText) =>
    apiFetch<PromptVersion>(`/prompts/${slug}/versions/${version}`, { method: "PUT", body }),
  render: (body: { system_prompt: string | null; user_template: string; sample_id?: UUID; num_shots?: number }) =>
    apiFetch<PromptDraft>("/prompts/render", { method: "POST", body }),
  extract: (file: File) => apiFetch<PromptFileText>("/prompts/extract", { method: "POST", body: file, query: { name: file.name } }),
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
  responses: (id: UUID, q: ResponseQuery) =>
    apiFetch<Page<ResponseRow>>(`/runs/${id}/responses`, { query: { ...q, differs: q.differs || undefined } }),
  response: (id: UUID, jobId: UUID) => apiFetch<ResponseDetail>(`/runs/${id}/responses/${jobId}`),
  usage: (id: UUID) => apiFetch<RunUsage>(`/runs/${id}/usage`),
  exportUrl: (id: UUID, fmt: "csv" | "jsonl") => `${API_BASE}/runs/${id}/responses.${fmt}`,
};

export const assetUrl = (assetId: string) => `${API_BASE}/assets/${assetId}`;

export const evaluationApi = {
  evaluators: () => apiFetch<Evaluator[]>("/evaluators"),
};
