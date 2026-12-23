/** Types mirroring the backend Pydantic schemas (frontierlm/modules/<module>/schemas.py). */

export type UUID = string;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// ---- datasets ------------------------------------------------------------------------------
export type DatasetVersionStatus = "importing" | "ready" | "failed";

export interface SubsetInfo {
  name: string;
  category: string;
  subcategory?: string;
}

export interface DatasetVersion {
  id: UUID;
  version: number;
  status: DatasetVersionStatus;
  source_revision: string | null;
  checksum: string | null;
  storage_uri: string | null;
  num_samples: number;
  splits: Record<string, number>;
  subsets: Record<string, SubsetInfo>;
  error: string | null;
  created_at: string;
}

export interface Dataset {
  id: UUID;
  slug: string;
  name: string;
  description: string;
  task_type: string;
  modality: string;
  category: string;
  source: Record<string, string>;
  loader: string;
  created_at: string;
  versions: DatasetVersion[];
}

export interface DatasetLoader {
  slug: string;
  name: string;
  description: string;
  task_type: string;
  category: string;
  default_eval_split: string;
  default_fewshot_split: string | null;
  default_evaluator: string;
}

export interface DatasetSample {
  id: UUID;
  split: string;
  ordinal: number;
  external_id: string;
  subset: string | null;
  category: string | null;
  input: { question?: string; choices?: string[]; subject_name?: string; [k: string]: unknown };
  reference: { answer?: string; [k: string]: unknown };
  metadata: Record<string, unknown>;
}

// ---- prompts --------------------------------------------------------------------------------
export interface PromptVersion {
  id: UUID;
  version: number;
  system_prompt: string | null;
  user_template: string;
  default_num_shots: number;
  variables: string[];
  notes: string;
  checksum: string;
  created_at: string;
}

export interface PromptTemplate {
  id: UUID;
  slug: string;
  name: string;
  description: string;
  task_type: string;
  versions: PromptVersion[];
}

// ---- registry --------------------------------------------------------------------------------
export type ModelType = "proprietary" | "open_weight";

export interface Deployment {
  id: UUID;
  model_id: UUID;
  name: string;
  pathway: "api" | "gpu";
  adapter: string;
  provider_model_id: string;
  endpoint_url: string | null;
  credential_ref: string | null;
  credential_configured: boolean;
  rate_limit_rpm: number | null;
  max_concurrency: number;
  is_active: boolean;
  settings: Record<string, unknown>;
}

export interface ModelCapabilities {
  thinking?: "none" | "optional" | "required";
  thinking_control?: "budget" | "level" | null;
  thinking_budget_range?: [number, number] | null;
  thinking_levels?: string[] | null;
  max_output_tokens?: number | null;
  supports_temperature?: boolean;
  supports_seed?: boolean;
}

export interface Model {
  id: UUID;
  slug: string;
  display_name: string;
  provider: string;
  family: string | null;
  model_type: ModelType;
  context_window: number | null;
  input_price_per_mtok: string | null;
  output_price_per_mtok: string | null;
  release_date: string | null;
  description: string;
  capabilities: ModelCapabilities;
  deployments: Deployment[];
}

/** Common generation settings of a YAML inference config (`generation:` block). */
export interface GenerationParams {
  temperature?: number | null;
  top_p?: number | null;
  top_k?: number | null;
  max_output_tokens: number;
  stop_sequences?: string[];
  seed?: number | null;
  thinking_budget?: number | null; // legacy configs only
}

export type ProviderOptions = Record<string, Record<string, unknown>>;

/** One version of a YAML inference config, id `<model-id>--<variant>`. */
export interface InferenceConfig {
  id: UUID;
  config_key: string;
  version: number;
  name: string;
  description: string;
  tags: string[];
  model: { id: UUID; slug: string; display_name: string; provider: string } | null;
  params: GenerationParams;
  provider_options: ProviderOptions;
  yaml_source: string;
  source: string;
  checksum: string;
  created_at: string;
  num_versions: number;
}

export interface InferenceConfigDetail {
  latest: InferenceConfig;
  versions: InferenceConfig[];
}

export interface ConfigValidation {
  valid: boolean;
  errors: string[];
  config_key: string | null;
  model: string | null;
  normalized: Record<string, unknown> | null;
  current_version: number | null;
  changed: boolean | null;
}

// ---- experiments ------------------------------------------------------------------------------
export type ExperimentStatus = "draft" | "running" | "paused" | "completed" | "failed" | "cancelled";
export type RunStatus = "pending" | "running" | "paused" | "evaluating" | "completed" | "failed" | "cancelled";

export interface BenchmarkProtocol {
  split: string;
  num_shots: number;
  fewshot_split: string | null;
  generations_per_sample: number;
  subsets: string[] | null;
  max_samples_per_subset: number | null;
  max_samples: number | null;
  sample_seed: number;
  evaluator: string;
  max_attempts: number;
}

export interface ExperimentCreate {
  name: string;
  description?: string;
  dataset_slug: string;
  dataset_version?: number | null;
  prompt_version_id: UUID;
  protocol: Partial<BenchmarkProtocol>;
  targets: { deployment_id: UUID; inference_config_id: UUID }[];
  start?: boolean;
}

export interface ModelBrief {
  id: UUID;
  slug: string;
  display_name: string;
  provider: string;
}

export interface Run {
  id: UUID;
  experiment_id: UUID;
  status: RunStatus;
  total_jobs: number;
  paused_reason: string | null;
  error: string | null;
  model: ModelBrief;
  deployment_id: UUID;
  inference_config_id: UUID;
  created_at: string;
  started_at: string | null;
  inference_finished_at: string | null;
  finished_at: string | null;
}

export interface ManifestRunEntry {
  model: { slug: string; display_name: string; provider: string; model_type: string };
  deployment: { name: string; adapter: string; provider_model_id: string; pathway: string; rate_limit_rpm: number | null };
  inference_config: {
    name: string;
    config_key?: string;
    version?: number;
    params: GenerationParams;
    provider_options?: ProviderOptions;
    checksum: string;
    source?: string;
    yaml?: string;
  };
}

export interface Manifest {
  schema_version: number;
  platform_version: string;
  dataset: { slug: string; name: string; version: number; checksum: string; source_revision: string };
  prompt: { slug: string; version: number; checksum: string; system_prompt: string | null; user_template: string };
  protocol: BenchmarkProtocol;
  evaluator: { name: string; version: string };
  runs: Record<UUID, ManifestRunEntry>;
}

export interface Experiment {
  id: UUID;
  name: string;
  description: string;
  status: ExperimentStatus;
  protocol: BenchmarkProtocol;
  manifest: Manifest;
  manifest_checksum: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  runs: Run[];
}

export interface ExperimentSummary {
  id: UUID;
  name: string;
  status: ExperimentStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  dataset: string;
  num_runs: number;
  models: string[];
}

export interface RunProgress {
  run_id: UUID;
  status: RunStatus;
  total: number;
  by_status: Record<string, number>;
  completed: number;
  failed: number;
  errors_by_code: Record<string, number>;
  failed_attempts_by_code: Record<string, number>;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  cost_usd: number;
  avg_latency_ms: number | null;
  p95_latency_ms: number | null;
  paused_reason: string | null;
}

export interface ExperimentProgress {
  experiment_id: UUID;
  status: ExperimentStatus;
  runs: RunProgress[];
}

// ---- evaluation / results ----------------------------------------------------------------------
export interface GroupMetrics {
  accuracy: number | null;
  ci95: [number, number] | null;
  correct: number;
  answered: number;
  planned: number;
  invalid: number;
}

export interface EvaluationMetrics extends GroupMetrics {
  primary_metric: string;
  macro_accuracy: number | null;
  coverage: number;
  inference_failed: number;
  invalid_rate: number | null;
  by_category: Record<string, GroupMetrics>;
  by_subset: Record<string, GroupMetrics>;
  usage?: {
    results: number;
    input_tokens: number;
    output_tokens: number;
    reasoning_tokens: number;
    cost_usd: number | null;
    avg_latency_ms: number | null;
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
  };
}

export interface EvaluationRun {
  id: UUID;
  run_id: UUID;
  evaluator: string;
  evaluator_version: string;
  status: "pending" | "running" | "completed" | "failed";
  metrics: EvaluationMetrics;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface Evaluator {
  name: string;
  version: string;
  description: string;
  task_types: string[];
}

export interface RunDetail {
  run: Run;
  manifest_entry: ManifestRunEntry;
  experiment_name: string;
  dataset: Manifest["dataset"];
  prompt: Manifest["prompt"];
  protocol: BenchmarkProtocol;
  evaluation: EvaluationRun | null;
}

export type ScoreOutcome = "correct" | "incorrect" | "invalid" | "inference_failed";

export interface SampleRow {
  job_id: UUID;
  sample_id: UUID;
  external_id: string;
  subset: string | null;
  category: string | null;
  question: string | null;
  expected_answer: string | null;
  extracted_answer: string | null;
  outcome: ScoreOutcome | null;
  job_status: string;
  output_text: string | null;
  finish_reason: string | null;
  latency_ms: number | null;
  output_tokens: number | null;
  error_code: string | null;
}

export interface SampleDetail extends SampleRow {
  input: DatasetSample["input"];
  reference: DatasetSample["reference"];
  request: { messages: { role: string; content: string }[]; params: GenerationParams } | null;
  raw_response: Record<string, unknown> | null;
  attempts: { attempt: number; error_code: string; error_message: string; status_code: number | null; created_at: string }[];
  score_details: Record<string, unknown> | null;
}

// ---- leaderboard ---------------------------------------------------------------------------------
export interface Conditions {
  dataset_version: number;
  split: string;
  prompt: string;
  num_shots: number;
  sample_scope: string;
  evaluator: string;
  generation: Partial<GenerationParams>;
  key: string;
}

export interface LeaderboardRow {
  rank: number;
  model: {
    slug: string;
    display_name: string;
    provider: string;
    model_type: ModelType;
    context_window: number | null;
    input_price_per_mtok: number | null;
    output_price_per_mtok: number | null;
  };
  run_id: UUID;
  experiment_id: UUID;
  experiment_name: string;
  score: number | null;
  ci95: [number, number] | null;
  macro_score: number | null;
  coverage: number;
  answered: number;
  planned: number;
  by_category: Record<string, number | null>;
  conditions: Conditions;
  comparable: boolean;
  cost_usd: number | null;
  avg_latency_ms: number | null;
  evaluated_at: string;
}

export interface BenchmarkInfo {
  slug: string;
  name: string;
  description: string;
  category: string;
  task_type: string;
  num_models: number;
  top_score: number | null;
  top_model: string | null;
}

export interface Leaderboard {
  benchmark: BenchmarkInfo;
  rows: LeaderboardRow[];
  reference_conditions: string | null;
}

export interface ModelScore {
  benchmark: string;
  benchmark_name: string;
  category: string;
  score: number | null;
  ci95: [number, number] | null;
  coverage: number;
  run_id: UUID;
  experiment_name: string;
  conditions: Conditions;
  evaluated_at: string;
}

export interface Overview {
  models: number;
  benchmarks: number;
  experiments: number;
  evaluated_runs: number;
  samples_scored: number;
}
