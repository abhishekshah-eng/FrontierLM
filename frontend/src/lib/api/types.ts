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
  task_type?: string | null;
  import_id?: UUID | null;
  parent_version_id?: UUID | null;
  import_options?: Record<string, unknown>;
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
  task_type?: string | null;
  assets?: SampleAsset[];
}

export interface SampleAsset {
  asset_id?: UUID;
  sha256?: string;
  kind: string;
  mime?: string;
  size?: number;
  name?: string;
  role?: string;
  url?: string;
}

// ---- dataset imports --------------------------------------------------------------------------
export type ImportStatus = "uploading" | "inspecting" | "configuring" | "queued" | "processing" | "completed" | "failed" | "cancelled";
export type ImportSourceType = "upload" | "url" | "huggingface" | "dataset_version";
export type TaskType = "multiple_choice" | "short_answer" | "math" | "classification" | "generation" | "multimodal_qa";

export interface TransformStep {
  op: string;
  args?: Record<string, unknown>;
}
export interface FieldSource {
  kind: "path" | "combine" | "template" | "constant";
  path?: string;
  paths?: string[];
  template?: string;
  value?: unknown;
}
export interface FieldMapping {
  target: string;
  source: FieldSource;
  transforms?: TransformStep[];
  default?: unknown;
}
export interface AssetMapping {
  path: string;
  kind?: "auto" | "image" | "audio" | "video" | "document";
  role?: string;
  resolve?: "auto" | "bytes" | "archive_path" | "url";
}
export interface MappingSpec {
  task_type: TaskType;
  fields: FieldMapping[];
  assets: AssetMapping[];
  unmapped: "metadata" | "drop";
  default_split: string;
}
export interface SamplingSpec {
  enabled: boolean;
  size_mode: "count" | "percent";
  size: number;
  method: "deterministic" | "random";
  seed?: number | null;
  stratify_by: ("split" | "category" | "subset")[];
  splits?: string[] | null;
  seed_used?: number;
}
export interface ValidationPolicy {
  on_invalid: "skip" | "fail";
  max_invalid_percent: number;
  dedupe: "skip_duplicates" | "keep" | "fail";
}
export interface DatasetTarget {
  name?: string | null;
  slug?: string | null;
  existing_slug?: string | null;
  description?: string;
  category?: string;
}
export interface SchemaField {
  path: string;
  role: string | null;
  type: string;
  depth: number;
  types: Record<string, number>;
  distinct: number;
  distinct_capped: boolean;
  examples: unknown[];
  item_type: string | null;
  avg_length: number | null;
  list_length: number | null;
  null_percent: number;
}
export interface DataFileInfo {
  name: string;
  format: string;
  size: number | null;
  split_hint: string | null;
  rows: number | null;
}
export interface Inspection {
  data_files: DataFileInfo[];
  schema: SchemaField[];
  total_rows: number | null;
  profiled_rows: number;
  split_hints: Record<string, number>;
  preview_rows: { file: string; split_hint: string | null; row: Record<string, unknown> }[];
  archive_assets?: number;
}
export interface ImportFile {
  file_id: string;
  name: string;
  size: number;
  status: "uploading" | "uploaded";
  part_size: number;
  parts_total: number;
  sha256?: string | null;
}
export interface IssueExample {
  file: string;
  row: number;
  field: string | null;
  message: string;
}
export interface IssueSummary {
  code: string;
  label: string;
  count: number;
  examples: IssueExample[];
}
export interface ImportReport {
  rows_read?: number;
  rows_valid?: number;
  rows_written?: number;
  invalid_records?: number;
  duplicates_skipped?: number;
  skipped_by_split?: number;
  issues?: IssueSummary[];
  sampling?: Partial<SamplingSpec> & { population?: number; selected?: number; strata?: Record<string, { selected: number; population: number }> };
  splits?: Record<string, number>;
  assets_bytes_written?: number;
  duration_s?: number;
  identical_to_version?: number;
}
export interface ImportProgress {
  stage?: string;
  rows_read?: number;
  rows_valid?: number;
  rows_invalid?: number;
  rows_selected?: number;
  rows_written?: number;
  rows_per_s?: number;
  elapsed_s?: number;
}
export interface DatasetImport {
  id: UUID;
  name: string;
  status: ImportStatus;
  source_type: ImportSourceType;
  source: Record<string, unknown>;
  files: ImportFile[];
  source_revision: string | null;
  inspection: Partial<Inspection>;
  suggestion: { mapping?: MappingSpec; notes?: string[] };
  mapping: Partial<MappingSpec>;
  sampling: Partial<SamplingSpec>;
  validation: Partial<ValidationPolicy>;
  target: DatasetTarget;
  progress: ImportProgress;
  report: ImportReport;
  error: string | null;
  error_code: string | null;
  attempts: number;
  cancel_requested: boolean;
  dataset_id: UUID | null;
  dataset_version_id: UUID | null;
  dataset_slug: string | null;
  dataset_version: number | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}
export interface DatasetImportSummary {
  id: UUID;
  name: string;
  status: ImportStatus;
  source_type: ImportSourceType;
  progress: ImportProgress;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  dataset_slug: string | null;
  dataset_version: number | null;
  total_rows: number | null;
  rows_written: number | null;
}
export interface ImportOptions {
  formats: string[];
  extensions: string[];
  max_file_bytes: number;
  part_bytes: number;
  transforms: { op: string; description: string }[];
  task_types: {
    value: TaskType;
    label: string;
    description: string;
    required_input: string[];
    required_reference: string[];
    requires_assets: boolean;
    evaluator: string | null;
  }[];
}
export interface PreviewResult {
  rows: number;
  valid: number;
  invalid: number;
  issues: { code: string; label: string; count: number }[];
  samples: {
    file: string;
    row: number;
    valid: boolean;
    issues: { code: string; label: string; field: string | null; message: string }[];
    sample: {
      external_id: string;
      split: string;
      subset: string | null;
      category: string | null;
      task_type: string;
      input: Record<string, unknown>;
      reference: Record<string, unknown>;
      metadata: Record<string, unknown>;
      assets: { path: string; kind: string; role: string }[];
    } | null;
  }[];
  splits: Record<string, number>;
  mapping_errors: string[];
}
export interface HfSearchResult {
  repo: string;
  downloads: number;
  likes: number;
  gated: boolean;
  tags: string[];
  last_modified: string | null;
}
export interface HfDescribe {
  repo: string;
  sha: string | null;
  license?: string | null;
  gated: boolean;
  description: string;
  downloads?: number | null;
  configs: { name: string; splits: { split: string; num_rows: number | null }[] }[];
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
  /** masked ending of the key in use, e.g. "••••a91f"; never the key */
  credential_hint: string | null;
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

// ---- provider integrations ("Add model") ----------------------------------------------------------
export type ProviderId = "gemini" | "vertex_ai" | "openai" | "anthropic" | "azure_openai";

export interface ProviderField {
  key:
    | "api_key"
    | "model_id"
    | "endpoint_url"
    | "api_version"
    | "organization"
    | "client_id"
    | "client_secret"
    | "refresh_token"
    | "project_id"
    | "location";
  label: string;
  kind: "text" | "secret" | "url" | "select" | "textarea";
  required: boolean;
  placeholder: string;
  help: string;
  default: string | null;
}

export interface ProviderInfo {
  id: ProviderId;
  name: string;
  vendor: string;
  adapter: string;
  description: string;
  docs_url: string;
  key_url: string;
  lists_models: boolean;
  fields: ProviderField[];
}

export interface ProviderConnection {
  provider: ProviderId;
  api_key?: string | null;
  credential_env?: string | null;
  model_id: string;
  endpoint_url?: string | null;
  api_version?: string | null;
  organization?: string | null;
  /** Vertex AI: OAuth user credentials and where to run */
  client_id?: string | null;
  client_secret?: string | null;
  refresh_token?: string | null;
  project_id?: string | null;
  location?: string | null;
}

export interface ProviderModel {
  id: string;
  label: string;
  context_window?: number | null;
  description?: string;
}

export interface ConnectionTest {
  ok: boolean;
  latency_ms: number;
  model_version?: string | null;
  reply?: string;
  finish_reason?: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  code?: string;
  message?: string;
  status_code?: number | null;
}

/** Saving a model: ``model_id`` is its identifier, the provider's full model id. */
export interface IntegrationCreate extends ProviderConnection {
  display_name: string;
  family?: string | null;
  description?: string;
  context_window?: number | null;
}

// ---- GPU machines ----

export type CheckStepStatus = "pass" | "warn" | "fail" | "skip";

export interface CheckStep {
  id: string;
  label: string;
  severity: "required" | "warning" | "info";
  status: CheckStepStatus;
  summary: string;
  fix: string;
  data: Record<string, unknown>;
}

export interface MachineCheck {
  id: UUID;
  machine_id: UUID;
  status: "queued" | "running" | "completed" | "failed";
  result: "ready" | "warning" | "unusable" | null;
  steps: CheckStep[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AcceleratorDevice {
  index: number;
  name: string;
  uuid?: string;
  memory_total?: number | null;
  memory_used?: number | null;
  memory_free?: number | null;
  driver?: string;
  compute_capability?: number | null;
  arch?: string | null;
  utilization?: number | null;
  features: string[];
}

export interface AcceleratorFamily {
  id: string;
  label: string;
  fallback: boolean;
  devices: AcceleratorDevice[];
}

export interface VllmInstall {
  method: "docker" | "python";
  version: string;
  tag?: string;
  image?: string;
  python?: string;
  size?: string | null;
}

export interface VllmServer {
  kind: "docker" | "process";
  id: string;
  image?: string;
  command?: string;
  ports: string;
  name?: string;
}

export interface InstallMethodFact {
  id: string;
  label: string;
  available: boolean;
  missing: string[];
}

export interface MachineFacts {
  accelerators?: AcceleratorFamily[];
  runtimes?: { accelerator: string; label: string; version: string | null; ok: boolean; text: string }[];
  device_count?: number;
  memory_per_device?: number | null;
  accelerator_memory_total?: number | null;
  accelerator_memory_free?: number | null;
  os?: string;
  kernel?: string;
  cpu_model?: string | null;
  cpu_threads?: number | null;
  memory_total?: number;
  memory_free?: number;
  disk_total?: number;
  disk_free?: number;
  disk_mount?: string;
  python?: string | null;
  uv?: string | null;
  version?: string;
  vllm_installs?: VllmInstall[];
  servers?: VllmServer[];
  install_methods?: InstallMethodFact[];
  recommended_install?: string | null;
}

export type MachineStatus = "new" | "checking" | "ready" | "warning" | "unusable" | "unreachable";

export interface GpuMachine {
  id: UUID;
  name: string;
  host: string;
  port: number;
  username: string;
  auth_method: "key" | "password";
  credential_hint: string | null;
  key_fingerprint: string | null;
  host_key_fingerprint: string;
  workspace: string;
  status: MachineStatus;
  facts: MachineFacts;
  last_checked_at: string | null;
  created_at: string;
  latest_check: MachineCheck | null;
}

export interface HostKey {
  public_key: string;
  fingerprint: string;
  algorithm: string;
}

export interface MachineCreate {
  name: string;
  host: string;
  port: number;
  username: string;
  auth_method: "key" | "password";
  private_key?: string;
  passphrase?: string;
  password?: string;
  host_key: string;
  workspace?: string;
}

export interface GpuSettings {
  ssh_port: number;
  username: string;
  workspace: string;
  auth_methods: ("key" | "password")[];
  accelerators: { id: string; label: string; fallback: boolean }[];
  install_methods: { id: string; label: string; requires: string[] }[];
}

export type InstallStatus = "queued" | "running" | "completed" | "failed" | "cancelling" | "cancelled" | "removed";

export interface VllmInstallJob {
  id: UUID;
  machine_id: UUID;
  method: "docker" | "python";
  accelerator: string;
  version: string;
  target: string;
  status: InstallStatus;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface VllmInstallDetail extends VllmInstallJob {
  log: string;
}

export interface InstallMethodOption {
  id: "docker" | "python";
  label: string;
  available: boolean;
  missing: string[];
  recommended: boolean;
  target: string | null;
  versions: { version: string; tag: string; published: string | null }[];
  versions_error: string | null;
}

export interface InstallOptions {
  accelerator: { id: string; label: string };
  methods: InstallMethodOption[];
}

export type ModelFileStatus = "queued" | "downloading" | "verifying" | "ready" | "failed" | "cancelling" | "cancelled" | "removed";

export interface MachineModel {
  id: UUID;
  machine_id: UUID;
  source: "huggingface" | "path";
  repo_id: string | null;
  revision: string | null;
  commit_sha: string | null;
  path: string;
  status: ModelFileStatus;
  total_bytes: number | null;
  done_bytes: number | null;
  info: {
    architectures?: string[];
    weight_format?: string;
    license?: string | null;
    gated?: boolean | string;
    parameters?: number | null;
    pipeline_tag?: string | null;
  };
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface MachineModelDetail extends MachineModel {
  files: { name: string; size: number; sha256?: string | null }[];
  config: Record<string, unknown> | null;
  log: string;
}

export interface HubSearchResult {
  repo_id: string;
  downloads: number | null;
  pipeline_tag: string | null;
}

export interface HubLookup {
  repo_id: string;
  revision: string;
  sha: string;
  gated: boolean | string;
  access: boolean;
  private: boolean;
  license: string | null;
  pipeline_tag: string | null;
  architectures: string[];
  parameters: number | null;
  files: { name: string; size: number; sha256: string | null }[];
  total_bytes: number;
  weight_format: string;
  warnings: string[];
  path: string;
  disk_free: number | null;
  fits_disk: boolean;
  already: string | null;
  last_modified: string | null;
}

export interface FoundModelFolder {
  path: string;
  size: number | null;
  weight_files: number;
  architecture: string | null;
  repo_id: string | null;
  commit: string | null;
  by_frontierlm: boolean;
  added: string | null;
}

export interface HfTokenStatus {
  source: "saved" | "environment" | null;
  hint: string | null;
  user?: string;
}
