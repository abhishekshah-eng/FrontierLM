/** One function per backend endpoint, grouped by resource. */

import { apiFetch } from "./client";
import type {
  BenchmarkInfo,
  Dataset,
  DatasetLoader,
  DatasetSample,
  DatasetVersion,
  EvaluationRun,
  Evaluator,
  Experiment,
  ExperimentCreate,
  ExperimentProgress,
  ExperimentSummary,
  ConfigValidation,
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
  samples: (slug: string, version: number, q: { split?: string; subset?: string; limit?: number; offset?: number }) =>
    apiFetch<Page<DatasetSample>>(`/datasets/${slug}/versions/${version}/samples`, { query: q }),
};

export const promptsApi = {
  list: () => apiFetch<PromptTemplate[]>("/prompts"),
};

export const registryApi = {
  models: () => apiFetch<Model[]>("/models"),
  model: (slug: string) => apiFetch<Model>(`/models/${slug}`),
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
