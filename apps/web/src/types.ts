export type TaskType = "classification" | "ranking" | "generation" | "regression" | "rag" | "agent" | "structured";

export interface MetricSpec {
  type: string;
  params?: Record<string, any>;
}

export type ReferencePolicy = "required" | "optional";
export type DimensionMethod = "reference" | "agent" | "human";
export type DimensionScope =
  | { kind: "all" | "has_reference" | "no_reference" }
  | { kind: "metadata"; field: string; value: string | number | boolean | null };

export interface Dimension {
  id: string;
  name: string;
  method: DimensionMethod;
  scope: DimensionScope;
  metric?: MetricSpec;
  rubric?: string;
  rule_version?: string;
  min_score?: number;
  max_score?: number;
  pass_threshold?: number | null;
  prediction_source?: string | null;
  reference_source?: string | null;
  annotation_source?: string | null;
}

export type DimensionStatus = "scored" | "pending" | "failed" | "not_applicable";

export interface DimensionCounts extends Record<DimensionStatus, number> {
  total: number;
  applicable: number;
}

export interface SampleDimension {
  status: DimensionStatus;
  reason?: string;
  reason_code?: string;
  score?: number;
  scores?: Record<string, number>;
  reviewer?: string;
  rule_version?: string;
  source?: string;
  provenance?: Record<string, any> | null;
}

export interface AnnotationProvenance {
  annotator: "agent" | "human" | string;
  mode?: "judge" | "generate" | string;
  job_id: string;
  job_name?: string;
  rubric_sha256?: string;
  rule_version?: string;
  revision?: number;
  simulated?: boolean;
  judge_identity?: string | null;
  agent_info?: Record<string, any>;
}

export interface AnnotationRevision {
  revision: number;
  result_set_id: string;
  provenance: AnnotationProvenance;
  created_at: string;
}

export interface AnnotationJob {
  id: string;
  project_id: string;
  dataset_id: string;
  name: string;
  annotator_type: "agent" | "human";
  mode: "judge" | "generate" | string;
  rubric: string;
  rule_version: string;
  min_score: number;
  max_score: number;
  pass_threshold: number | null;
  output_schema: Record<string, any>;
  source_result_set_id: string | null;
  agent_profile_id: string;
  status: "pending" | "running" | "ready" | "failed" | string;
  revision: number;
  revisions: AnnotationRevision[];
  error: string | null;
  session_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface DataAsset {
  id: string;
  name: string;
  description: string;
  source_type: "upload" | "http" | string;
  source_config: Record<string, any>;
  field_mapping: Record<string, any>;
  fields: string[];
  row_count: number;
  format: string;
  checksum: string;
  status: "pending" | "running" | "ready" | "failed" | string;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface AssetPreview {
  fields: string[];
  sample_rows: Record<string, any>[];
  row_count: number;
  format: string;
}

export const DIMENSION_METHOD_LABELS: Record<DimensionMethod, string> = {
  reference: "参考值比对",
  agent: "Agent 规则评分",
  human: "人工评分",
};

export const DIMENSION_SCOPE_LABELS: Record<DimensionScope["kind"], string> = {
  all: "全部样本",
  has_reference: "有参考值",
  no_reference: "无参考值",
  metadata: "元数据字段等于",
};

export const DIMENSION_STATUS_LABELS: Record<DimensionStatus, string> = {
  scored: "已评分",
  pending: "待评",
  failed: "失败",
  not_applicable: "不适用",
};

export interface ProjectWorkflowStage2 {
  kind: "http" | "upload" | "generate" | "judge" | string;
  resultSetId?: string | null;
  jobId?: string | null;
  annotationRevision?: number | null;
  name?: string | null;
  config?: Record<string, any> | null;
  configFingerprint?: string | null;
  appliedFingerprint?: string | null;
}

export interface ReportConfig {
  sections?: {
    basic?: boolean;
    quality?: boolean;
    metrics?: boolean;
    perClass?: boolean;
    confusion?: boolean;
    samples?: boolean;
    slices?: boolean;
    warnings?: boolean;
    scoreStatus?: boolean;
    perDimension?: boolean;
    rubricConfig?: boolean;
    gate?: boolean;
  };
  metrics?: string[] | null;
  sliceFields?: string[] | null;
  sampleLimit?: number;
}

export interface Stage3JudgeJob {
  jobId: string;
  resultSetId?: string | null;
}

export interface ProjectWorkflow {
  version?: number;
  stage?: number;
  assetId?: string | null;
  datasetId?: string | null;
  datasetChecksum?: string | null;
  stage2?: ProjectWorkflowStage2 | null;
  stage3?: {
    runId?: string | null;
    name?: string | null;
    combination?: any;
    revisionSnapshot?: Record<string, number> | null;
    sliceFields?: string[] | null;
    metricSpecs?: any[] | null;
    judgeJobs?: Stage3JudgeJob[] | null;
    configFingerprint?: string | null;
    appliedFingerprint?: string | null;
  } | null;
  stage4?: {
    reportId?: string | null;
    reportConfig?: ReportConfig | null;
    configFingerprint?: string | null;
    appliedFingerprint?: string | null;
  } | null;
  updatedAt?: string | null;
  [key: string]: any;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  task_type: TaskType;
  metric_specs: MetricSpec[];
  combination_defaults?: Dimension[] | null;
  workflow?: ProjectWorkflow | null;
  slice_fields: string[];
  created_at: string;
  updated_at: string;
  counts?: { sessions: number; datasets: number; runs: number };
}

export interface ProjectDeletionPreview {
  project_id: string;
  name: string;
  counts: { datasets: number; results: number; runs: number; reports: number; sessions: number; events: number; permissions: number };
  can_delete: boolean;
  blockers: string[];
  confirmation_token: string;
}

export interface ProjectDeletionResult {
  deleted: boolean;
  project_id: string;
  warnings: string[];
}

export interface AgentProfile {
  id: string;
  name: string;
  description: string;
  kind: string;
  command: string;
  args: string[];
  env: Record<string, string>;
  permission_policy: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface AgentHealth {
  ok: boolean;
  level: "ok" | "warn" | "error";
  message: string;
  command?: string;
  version?: string | null;
  resolved_command?: string | null;
  acp_verified?: boolean;
  supports_workspace_trust?: boolean;
}

export interface AgentDiscovery {
  profiles: { agent: AgentProfile; health: AgentHealth }[];
  candidates: {
    id: string;
    name: string;
    description: string;
    kind: "acp" | "qoder";
    command: string;
    args: string[];
    env: Record<string, string>;
    profile_id: string | null;
    health: AgentHealth;
  }[];
  message: string;
}

export interface ModeInfo {
  id: string;
  name: string;
  description?: string;
}

export interface SessionModes {
  availableModes?: ModeInfo[];
  currentModeId?: string;
}

export type SessionStatus = "starting" | "idle" | "running" | "waiting_permission" | "error" | string;

export interface SessionInfo {
  id: string;
  project_id: string;
  project_name?: string | null;
  agent_profile_id: string;
  agent_name?: string | null;
  title: string;
  status: SessionStatus;
  acp_session_id: string | null;
  workspace_path: string;
  config_snapshot: Record<string, any>;
  modes: SessionModes | null;
  current_mode_id: string | null;
  last_error: string | null;
  last_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SessionEvent {
  seq: number;
  type: string;
  payload: any;
  created_at: string;
}

export interface Dataset {
  id: string;
  project_id: string;
  asset_id?: string | null;
  name: string;
  description: string;
  filename: string;
  format: string;
  row_count: number;
  sample_id_field: string;
  label_field: string;
  reference_policy?: ReferencePolicy;
  metadata_fields: string[];
  fields: string[];
  metadata_available: string[];
  checksum: string;
  created_at: string;
}

export interface DatasetPreview {
  dataset: Dataset;
  rows: { sample_id: string; label: any; metadata: any; record: Record<string, any> }[];
}

export interface ResultSet {
  id: string;
  project_id: string;
  dataset_id: string;
  name: string;
  task_type: TaskType;
  provider_type: string;
  provider_config: Record<string, any>;
  sample_id_field: string;
  value_field: string;
  annotation_job_id?: string | null;
  annotation_revision?: number | null;
  status: "pending" | "running" | "ready" | "failed" | string;
  row_count: number;
  summary: { matched?: number; extra?: number; missing?: number; dataset_count?: number; result_count?: number };
  error: string | null;
  session_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ResultSetPreview {
  result_set: ResultSet;
  dataset_name: string | null;
  view: "original" | "normalized";
  fields: string[];
  items: Record<string, any>[];
  total: number;
  offset: number;
  limit: number;
}

export interface MetricResult {
  type: string;
  task_type?: string;
  params?: Record<string, any>;
  metrics: Record<string, number | null>;
  details?: Record<string, any>;
  error?: string | null;
  id?: string;
  name?: string;
  method?: DimensionMethod;
  counts?: DimensionCounts;
  denominators?: Record<string, number>;
  unavailable_reasons?: Record<string, string>;
}

export interface SliceValue {
  value: string;
  count: number;
  metrics?: Record<string, number | null>;
  dimensions?: MetricResult[];
  error?: string | null;
}

export interface SliceBlock {
  values: SliceValue[];
  truncated: boolean;
  total_values: number;
}

export interface RunSummary {
  total_samples?: number;
  paired?: number;
  evaluated?: number;
  missing?: number;
  invalid?: number;
  extra?: number;
  warnings?: string[];
  primary_metric?: string;
  combination?: { version: 1; dimensions: Dimension[]; revision: number; report_id?: string | null };
  promotion?: PromotionInfo | null;
  invalid_examples?: { sample_id: string; reason: string; label?: any; prediction?: string }[];
}

export interface EvalRun {
  id: string;
  project_id: string;
  dataset_id: string;
  dataset_name: string;
  result_set_id: string;
  result_name: string;
  name: string;
  task_type: TaskType;
  metric_specs: MetricSpec[];
  slice_fields: string[];
  status: "queued" | "running" | "completed" | "failed" | string;
  progress: number;
  metrics: Record<string, number | null>;
  metric_results: MetricResult[];
  slices: Record<string, SliceBlock>;
  summary: RunSummary;
  error: string | null;
  session_id: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface SampleRow {
  sample_id: string;
  label: any;
  prediction: any;
  metadata: Record<string, any>;
  scores: Record<string, number>;
  dimensions?: Record<string, SampleDimension>;
  input?: Record<string, any>;
  error?: string | null;
  details?: Record<string, any>;
}

export interface RunBrief {
  id: string;
  name: string;
  task_type: TaskType;
  dataset_id: string;
  dataset_name: string;
  status: string;
  metrics: Record<string, number | null>;
  created_at: string;
  finished_at: string | null;
}

export interface ComparisonMetric {
  name: string;
  baseline: number | null;
  candidate: number | null;
  delta: number | null;
  pct_delta: number | null;
  direction: "higher" | "lower";
  verdict: "better" | "worse" | "same" | "unknown";
  improved: boolean | null;
}

export interface SampleOutcomeExample {
  sample_id: string;
  label: any;
  baseline_prediction: any;
  candidate_prediction: any;
  baseline_score: number;
  candidate_score: number;
  delta: number;
}

export interface Comparison {
  baseline_run: RunBrief;
  candidate_run: RunBrief;
  dataset_id: string;
  task_type: TaskType;
  metrics: ComparisonMetric[];
  slices: Record<string, { value: string; count: number; metrics: ComparisonMetric[] }[]>;
  sample_outcomes: {
    total: number;
    wins: number;
    losses: number;
    ties: number;
    primary_metric: string | null;
    higher_is_better: boolean;
    wins_examples: SampleOutcomeExample[];
    losses_examples: SampleOutcomeExample[];
  };
  warnings: string[];
}

export interface PromotionInfo {
  approved: boolean;
  reviewer: string;
  note: string;
  revision: number;
  approved_at: string;
}

export interface CombinationChangeCell {
  sample_id: string;
  dimension_id?: string;
  dimension_name?: string;
  baseline_status?: DimensionStatus;
  candidate_status?: DimensionStatus;
  baseline_scores?: Record<string, number>;
  candidate_scores?: Record<string, number>;
  deltas?: Record<string, number>;
  reason?: string;
  baseline_prediction?: string;
  candidate_prediction?: string;
}

export interface CombinationDimensionDiff {
  id: string;
  name: string;
  method?: DimensionMethod;
  in_baseline: boolean;
  in_candidate: boolean;
  baseline_counts?: DimensionCounts | null;
  candidate_counts?: DimensionCounts | null;
  metrics: ComparisonMetric[];
}

export interface CombinationComparison {
  kind: "combination";
  baseline_run: RunBrief;
  candidate_run: RunBrief;
  dataset_id: string;
  task_type: TaskType;
  dimensions: CombinationDimensionDiff[];
  changes: {
    regression: CombinationChangeCell[];
    fix: CombinationChangeCell[];
    changed_output: CombinationChangeCell[];
    new: CombinationChangeCell[];
    removed: CombinationChangeCell[];
  };
  counts: { regression: number; fix: number; changed_output: number; new: number; removed: number };
  gate: {
    passed: boolean;
    regressions: number | null;
    approved: boolean;
    promotion: PromotionInfo | null;
    revision: number;
    sample_data_available: boolean;
    reasons: string[];
  };
  warnings: string[];
}

export interface ReportInfo {
  id: string;
  project_id: string;
  kind: "run" | "comparison" | string;
  run_id: string;
  baseline_run_id: string | null;
  title: string;
  session_id: string | null;
  download_url: string;
  created_at: string;
  markdown?: string;
}

export interface LLMJudgeDemoResult {
  project: Project;
  dataset: Dataset;
  results: ResultSet[];
  created: boolean;
}

export interface CombinationDemoResult {
  project: Project;
  dataset: Dataset;
  results: ResultSet[];
  run: EvalRun;
  report_id: string | null;
  created: boolean;
}

export interface WorkflowDemoResult {
  project: Project;
  dataset: Dataset;
  asset: DataAsset;
  jobs: AnnotationJob[];
  run: EvalRun;
  report_id: string;
  created: boolean;
}

export interface DemoSeedResult {
  projects: {
    project_id: string;
    project: Project;
    baseline_run: EvalRun;
    candidate_run: EvalRun;
    report_id: string;
    created: boolean;
  }[];
}
