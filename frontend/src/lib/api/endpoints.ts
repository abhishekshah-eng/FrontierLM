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
  PromptTemplate,
  RunDetail,
  SampleDetail,
  SampleRow,
  ScoreOutcome,
  UUID,
  GpuMachine,
  GpuSettings,
  HostKey,
  MachineCheck,
  MachineCreate,
  InstallOptions,
  VllmInstallDetail,
  VllmInstallJob,
  FoundModelFolder,
  HfTokenStatus,
  HubLookup,
  HubSearchResult,
  MachineModel,
  MachineModelDetail,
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

export const gpuApi = {
  settings: () => apiFetch<GpuSettings>("/gpu/settings"),
  scan: (host: string, port: number) =>
    apiFetch<HostKey>("/gpu/machines/scan", { method: "POST", body: { host, port } }),
  machines: () => apiFetch<GpuMachine[]>("/gpu/machines"),
  machine: (id: UUID) => apiFetch<GpuMachine>(`/gpu/machines/${id}`),
  create: (body: MachineCreate) => apiFetch<GpuMachine>("/gpu/machines", { method: "POST", body }),
  update: (id: UUID, body: { name?: string; workspace?: string }) =>
    apiFetch<GpuMachine>(`/gpu/machines/${id}`, { method: "PATCH", body }),
  remove: (id: UUID) => apiFetch<void>(`/gpu/machines/${id}`, { method: "DELETE" }),
  recheck: (id: UUID) => apiFetch<MachineCheck>(`/gpu/machines/${id}/checks`, { method: "POST" }),
  trustHostKey: (id: UUID, host_key: string) =>
    apiFetch<GpuMachine>(`/gpu/machines/${id}/host-key`, { method: "POST", body: { host_key } }),
  installOptions: (id: UUID) => apiFetch<InstallOptions>(`/gpu/machines/${id}/install-options`),
  installs: (id: UUID) => apiFetch<VllmInstallJob[]>(`/gpu/machines/${id}/installs`),
  install: (id: UUID, method: string, version: string) =>
    apiFetch<VllmInstallJob>(`/gpu/machines/${id}/installs`, { method: "POST", body: { method, version } }),
  installDetail: (id: UUID) => apiFetch<VllmInstallDetail>(`/gpu/installs/${id}`),
  cancelInstall: (id: UUID) => apiFetch<VllmInstallJob>(`/gpu/installs/${id}/cancel`, { method: "POST" }),
  removeInstall: (id: UUID) => apiFetch<VllmInstallJob>(`/gpu/installs/${id}`, { method: "DELETE" }),
  hfToken: () => apiFetch<HfTokenStatus>("/gpu/huggingface/token"),
  saveHfToken: (token: string) => apiFetch<HfTokenStatus>("/gpu/huggingface/token", { method: "PUT", body: { token } }),
  deleteHfToken: () => apiFetch<void>("/gpu/huggingface/token", { method: "DELETE" }),
  hubSearch: (q: string) => apiFetch<HubSearchResult[]>(`/gpu/huggingface/search?q=${encodeURIComponent(q)}`),
  hubLookup: (id: UUID, repo_id: string, revision: string) =>
    apiFetch<HubLookup>(`/gpu/machines/${id}/models/lookup`, { method: "POST", body: { repo_id, revision } }),
  models: (id: UUID) => apiFetch<MachineModel[]>(`/gpu/machines/${id}/models`),
  downloadModel: (id: UUID, repo_id: string, revision: string) =>
    apiFetch<MachineModel>(`/gpu/machines/${id}/models`, { method: "POST", body: { repo_id, revision } }),
  scanModels: (id: UUID) => apiFetch<FoundModelFolder[]>(`/gpu/machines/${id}/models/scan`, { method: "POST" }),
  addModelFolder: (id: UUID, path: string) =>
    apiFetch<MachineModel>(`/gpu/machines/${id}/models/folder`, { method: "POST", body: { path } }),
  modelDetail: (id: UUID) => apiFetch<MachineModelDetail>(`/gpu/models/${id}`),
  cancelModel: (id: UUID) => apiFetch<MachineModel>(`/gpu/models/${id}/cancel`, { method: "POST" }),
  removeModel: (id: UUID, deleteFiles: boolean) =>
    apiFetch<MachineModel>(`/gpu/models/${id}?delete_files=${deleteFiles}`, { method: "DELETE" }),
};
