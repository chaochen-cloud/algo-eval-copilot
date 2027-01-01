export type TaskType = "classification" | "ranking" | "generation" | "regression" | "rag" | "agent" | "structured";

export interface MetricSpec {
  type: string;
  params?: Record<string, any>;
}

// ---------------------------------------------------------------------------
// 五阶段评测流程：评测数据 → 评测配置 → 评测执行 → 评测抽检 → 评测报告
// ---------------------------------------------------------------------------

export interface TableColumn {
  key: string;
  type: string;
}

export type EvalTableStatus = "pending" | "ready" | "failed" | string;

export interface EvalTable {
  id: string;
  project_id: string;
  name: string;
  description: string;
  source_type: "upload" | "http" | string;
  source_config: Record<string, any>;
  format: string;
  columns: TableColumn[];
  row_count: number;
  sample_id_field: string;
  status: EvalTableStatus;
  error: string | null;
  checksum: string;
  created_at: string;
  updated_at: string;
}

export interface EvalTableRows {
  items: Record<string, any>[];
  total: number;
  offset: number;
  limit: number;
  columns: TableColumn[];
}

export type SpecFieldType = "number" | "integer" | "boolean" | "string" | "enum" | "array";

export interface SpecField {
  key: string;
  type: SpecFieldType;
  score_range?: [number, number];
  enum?: string[];
  description?: string;
}

export interface SpecDimension {
  id: string;
  name: string;
  rules: string;
  fields: SpecField[];
}

export interface EvalSpec {
  id: string;
  project_id: string;
  name: string;
  description: string;
  version: number;
  rules: string;
  dimensions: SpecDimension[];
  input_columns: string[];
  annotation_columns: string[];
  status: string;
  created_at: string;
  updated_at: string;
}

export interface SpecWidePreview {
  raw_columns: TableColumn[];
  annotation_columns: string[];
  rows: Record<string, any>[];
}

export type ExecutionStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | string;

export interface Execution {
  id: string;
  project_id: string;
  eval_table_id: string;
  eval_spec_id: string;
  name: string;
  spec_snapshot: { rules?: string; dimensions?: SpecDimension[]; input_columns?: string[] };
  agent_profile_id: string | null;
  model: string | null;
  model_args: Record<string, any>;
  simulated: boolean;
  concurrency: number;
  timeout_seconds: number;
  status: ExecutionStatus;
  total: number;
  processed: number;
  succeeded: number;
  warnings: number;
  failed: number;
  session_id: string | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ExecutionWideRows {
  items: Record<string, any>[];
  total: number;
  offset: number;
  limit: number;
}

export type SampleStatus = "succeeded" | "succeeded_with_errors" | "failed" | "pending" | string;

export interface SampleProcess {
  sample_id: string;
  status: SampleStatus;
  prompt: string;
  raw_output: string;
  acp_session_id: string | null;
  parsed: Record<string, any>;
  field_errors: Record<string, string>;
  error: string | null;
  duration_ms: number;
}

export interface ExecutionProgressPayload {
  execution_id: string;
  total: number;
  processed: number;
  succeeded: number;
  warnings: number;
  failed: number;
}

export interface ExecutionSamplePayload {
  execution_id: string;
  sample_id: string;
  status: SampleStatus;
  field_errors?: Record<string, string>;
  error?: string | null;
}

export interface SampleEntry {
  sample_id: string;
  status: string;
  error?: string | null;
}

export type MetricAgg = "mean" | "pass_rate" | "distribution" | "count";

export interface MetricDefinition {
  id?: string;
  field: string;
  agg: MetricAgg;
  params?: { threshold?: number };
}

export type FilterOp = "eq" | "ne" | "in" | "gt" | "lt" | "contains";

export interface MetricFilter {
  column: string;
  op: FilterOp;
  value: any;
}

export interface MetricConfig {
  metrics: MetricDefinition[];
  group_by?: string[];
  filters?: MetricFilter[];
}

export interface MetricValue {
  id: string;
  field: string;
  agg: MetricAgg | string;
  value: number | Record<string, number> | null;
  denominator: number;
  threshold?: number;
}

export interface MetricsResult {
  total_rows: number;
  filtered_rows: number;
  overall: MetricValue[];
  groups: {
    column?: string;
    values?: { value: string; count: number; metrics: MetricValue[] }[];
  };
}

export interface EvalReport {
  id: string;
  project_id: string;
  execution_id: string;
  title: string;
  metric_config: MetricConfig;
  metrics: MetricsResult;
  status: string;
  created_at: string;
  download_url: string;
  markdown?: string;
}

export interface ExecutionConfig {
  agent_profile_id?: string | null;
  model?: string | null;
  concurrency?: number;
  simulated?: boolean;
  timeout_seconds?: number;
  name?: string | null;
}

export interface ReportConfig {
  template?: string;
  custom_prompt?: string;
  agent_profile_id?: string | null;
  model?: string | null;
  preset_id?: string | null;
}

export interface PipelineRun {
  id: string;
  project_id: string;
  status: "queued" | "running" | "awaiting_inspection" | "succeeded" | "failed" | "cancelled";
  stage: "table" | "execution" | "inspection" | "report";
  eval_table_id: string | null;
  execution_id: string | null;
  report_id: string | null;
  inspection_enabled: boolean;
  options: Record<string, any>;
  error: string | null;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface ReportPreset extends ReportConfig {
  id: string;
  name: string;
  created_at: string;
}

export type InspectionVerdict = "pending" | "correct" | "partial" | "wrong";

export interface InspectionMeta {
  execution_id: string;
  name: string;
  ratio: number;
  seed: number;
  sample_size: number;
  sampled_ids: string[];
  status: "in_progress" | "completed";
  created_at: string;
  finished_at: string | null;
}

export interface InspectionCounters {
  sample_size: number;
  reviewed: number;
  correct: number;
  partial: number;
  wrong: number;
  pending: number;
}

export interface InspectionSummary extends InspectionCounters {
  correct_rate: number | null;
  weighted_rate: number | null;
  distribution: Record<string, number>;
}

export interface InspectionState {
  exists: boolean;
  meta?: InspectionMeta;
  counters?: InspectionCounters;
  summary?: InspectionSummary;
}

export interface InspectionItems {
  items: Record<string, any>[];
  total: number;
  offset: number;
  limit: number;
  counts: InspectionCounters | Record<string, never>;
}

export interface ProjectWorkflow {
  stage?: number;
  evalTableId?: string | null;
  specId?: string | null;
  executionId?: string | null;
  reportId?: string | null;
  executionConfig?: ExecutionConfig | null;
  reportConfig?: ReportConfig | null;
  reportPresets?: ReportPreset[] | null;
  inspectionConfig?: { ratio: number; name?: string } | null;
  updatedAt?: string | null;
  [key: string]: any;
}

export interface EvalDemoResult {
  project: Project;
  created: boolean;
  eval_table: EvalTable;
  spec: EvalSpec;
  execution: Execution;
  report: EvalReport;
}

// ---------------------------------------------------------------------------
// 项目 / Agent / 会话（对话视图继续使用）
// ---------------------------------------------------------------------------

export interface Project {
  id: string;
  name: string;
  description: string;
  task_type: TaskType;
  metric_specs: MetricSpec[];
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

export interface ProjectExportPreview {
  project_id: string;
  name: string;
  scope: string;
  counts: { eval_tables: number; eval_specs: number; executions: number; eval_reports: number };
  file_count: number;
  estimated_bytes: number;
  can_export: boolean;
  blockers: string[];
  warnings: string[];
}

export interface ProjectImportPreview {
  scope: string;
  source_project_id?: string;
  source_name: string;
  exported_at?: string;
  counts: { eval_tables: number; eval_specs: number; executions: number; eval_reports: number };
  file_count: number;
  agent_profile_refs: { id: string; name: string }[];
  warnings: string[];
  suggested_name: string;
}

export interface ProjectImportResult {
  imported: boolean;
  project_id: string;
  name: string;
  warnings: string[];
  counts: { eval_tables: number; eval_specs: number; executions: number; eval_reports: number };
  project: Project;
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

// 旧版 Agent 编排仍可能通过 evalctl 触发 eval.run 事件；时间线以宽松形状渲染。
export interface EvalRun {
  id: string;
  name: string;
  status: string;
  task_type?: TaskType;
  dataset_name?: string;
  result_name?: string;
  metrics?: Record<string, number | null>;
  summary?: {
    paired?: number;
    total_samples?: number;
    missing?: number;
    invalid?: number;
    warnings?: string[];
    combination?: { dimensions?: { id: string; name: string }[] } | null;
  };
  error?: string | null;
  created_at: string;
  finished_at?: string | null;
}