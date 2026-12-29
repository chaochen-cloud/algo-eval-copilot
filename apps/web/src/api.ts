import type { AgentHealth, AgentDiscovery, AgentProfile, AnnotationJob, CombinationComparison, Comparison, Dataset, DatasetImportPreview, DatasetPreview, EvalRun, Dimension, MetricSpec, Project, ProjectDeletionPreview, ProjectDeletionResult, ReportInfo, ResultSet, ResultSetPreview, RunBrief, SampleRow, SessionEvent, SessionInfo, TaskType, WorkflowDemoResult,  } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  let body = init.body;
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(`/api${path}`, { ...init, headers: { ...headers, ...(init.headers || {}) } });
  if (!resp.ok) {
    let detail = `${resp.status} ${resp.statusText}`;
    try {
      const data = await resp.json();
      if (data?.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore body parse failure
    }
    throw new ApiError(detail, resp.status);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  health: () => request<{ status: string }>("/health"),

  // agents
  agents: () => request<AgentProfile[]>("/agents"),
  discoverAgents: () => request<AgentDiscovery>("/agents/discovery"),
  createAgent: (payload: { name: string; description?: string; kind?: "acp" | "qoder"; command: string; args: string[]; env?: Record<string, string> }) =>
    request<AgentProfile>("/agents", { method: "POST", body: JSON.stringify(payload) }),
  updateAgent: (id: string, patch: Partial<Pick<AgentProfile, "name" | "description" | "command" | "args" | "env" | "permission_policy">>) =>
    request<AgentProfile>(`/agents/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  agentHealth: (id: string) => request<AgentHealth>(`/agents/${id}/health`),

  // projects
  projects: () => request<Project[]>("/projects"),
  project: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (payload: { name: string; description?: string; task_type: TaskType; metric_specs?: any[]; slice_fields?: string[] }) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify(payload) }),
  updateProject: (id: string, patch: Partial<Pick<Project, "name" | "description" | "task_type" | "metric_specs" | "slice_fields">>) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  updateProjectWorkflow: (id: string, workflow: Record<string, any>) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify({ workflow }) }),
  projectDeletionPreview: (id: string) => request<ProjectDeletionPreview>(`/projects/${id}/deletion-preview`),
  deleteProject: (id: string, confirmName: string, confirmationToken: string) =>
    request<ProjectDeletionResult>(`/projects/${id}`, {
      method: "DELETE",
      body: JSON.stringify({ confirmed: true, confirm_name: confirmName, confirmation_token: confirmationToken }),
    }),

  // sessions
  sessions: (projectId?: string) => request<SessionInfo[]>(`/sessions${qs({ project_id: projectId })}`),
  session: (id: string) => request<SessionInfo>(`/sessions/${id}`),
  createSession: (payload: { project_id: string; agent_profile_id: string; title?: string; trust_workspace?: boolean }) =>
    request<SessionInfo>("/sessions", { method: "POST", body: JSON.stringify(payload) }),
  trustSessionWorkspace: (id: string, workspacePath: string) =>
    request<SessionInfo>(`/sessions/${id}/trust-workspace`, { method: "POST", body: JSON.stringify({ confirmed: true, workspace_path: workspacePath }) }),
  renameSession: (id: string, title: string) =>
    request<SessionInfo>(`/sessions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  events: (id: string, after = 0) => request<SessionEvent[]>(`/sessions/${id}/events${qs({ after })}`),
  sendMessage: (id: string, text: string) =>
    request<{ ok: boolean }>(`/sessions/${id}/messages`, { method: "POST", body: JSON.stringify({ text }) }),
  cancelSession: (id: string) => request<{ ok: boolean }>(`/sessions/${id}/cancel`, { method: "POST" }),
  resolvePermission: (sessionId: string, permissionId: string, decision: "allow_once" | "allow_always" | "reject") =>
    request<{ request_id: string; decision: string; option_id: string | null }>(
      `/sessions/${sessionId}/permissions/${permissionId}`,
      { method: "POST", body: JSON.stringify({ decision }) },
    ),
  setMode: (id: string, modeId: string) =>
    request<{ ok: boolean; mode_id: string }>(`/sessions/${id}/mode`, { method: "POST", body: JSON.stringify({ mode_id: modeId }) }),

  // datasets
  datasets: (projectId?: string) => request<Dataset[]>(`/datasets${qs({ project_id: projectId })}`),
  dataset: (id: string) => request<Dataset>(`/datasets/${id}`),
  updateDataset: (id: string, payload: { name?: string }) => request<Dataset>(`/datasets/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  datasetPreview: (id: string, limit = 20, offset = 0) => request<DatasetPreview>(`/datasets/${id}/preview${qs({ limit, offset })}`),
  uploadDataset: (form: FormData) => request<Dataset>("/datasets", { method: "POST", body: form }),
  importDatasetHttp: (payload: { project_id: string; name: string; description?: string; source_config: Record<string, any>; field_mapping?: Record<string, any>; reference_policy?: "required" | "optional"; metadata_fields?: string[] }) =>
    request<Dataset>("/datasets/http", { method: "POST", body: JSON.stringify(payload) }),
  previewDataset: (body: FormData | { source_config: Record<string, any> }) =>
    request<DatasetImportPreview>("/datasets/preview", { method: "POST", body: body instanceof FormData ? body : JSON.stringify(body) }),

  // annotation jobs
  annotations: (params: { project_id?: string; dataset_id?: string; include_archived?: boolean } = {}) => request<AnnotationJob[]>(`/annotations${qs({ ...params, include_archived: params.include_archived ? "true" : undefined })}`),
  annotation: (id: string) => request<AnnotationJob>(`/annotations/${id}`),
  createAnnotation: (payload: { project_id: string; dataset_id: string; name: string; annotator_type: "agent" | "human"; mode?: "judge" | "generate"; rubric?: string; rule_version?: string; min_score?: number; max_score?: number; pass_threshold?: number | null; output_schema?: Record<string, any>; source_result_set_id?: string | null; session_id?: string | null }) =>
    request<AnnotationJob>("/annotations", { method: "POST", body: JSON.stringify(payload) }),
  updateAnnotation: (id: string, payload: { name?: string; rubric?: string; rule_version?: string; min_score?: number; max_score?: number; pass_threshold?: number | null; output_schema?: Record<string, any> }) =>
    request<AnnotationJob>(`/annotations/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAnnotation: (id: string) => request<{ deleted: boolean; archived: boolean; job?: AnnotationJob }>(`/annotations/${id}`, { method: "DELETE" }),
  runAnnotation: (id: string) => request<AnnotationJob>(`/annotations/${id}/run`, { method: "POST" }),
  importAnnotation: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ job: AnnotationJob; result_set: ResultSet }>(`/annotations/${id}/import`, { method: "POST", body: form });
  },

  // result sets
  results: (params: { project_id?: string; dataset_id?: string } = {}) => request<ResultSet[]>(`/results${qs(params)}`),
  result: (id: string) => request<ResultSet>(`/results/${id}`),
  updateResult: (id: string, payload: { name?: string }) => request<ResultSet>(`/results/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  resultPreview: (id: string, offset = 0, limit = 50) =>
    request<ResultSetPreview>(`/results/${id}/preview${qs({ offset, limit })}`),
  createResult: (payload: {
    project_id: string;
    dataset_id: string;
    name: string;
    task_type: TaskType;
    provider_type: "command" | "http";
    provider_config: Record<string, any>;
    sample_id_field: string;
    value_field: string;
    session_id?: string | null;
  }) => request<ResultSet>("/results", { method: "POST", body: JSON.stringify(payload) }),
  uploadResult: (form: FormData) => request<ResultSet>("/results/upload", { method: "POST", body: form }),

  // runs
  runs: (params: { project_id?: string; dataset_id?: string; limit?: number } = {}) => request<EvalRun[]>(`/runs${qs(params)}`),
  run: (id: string) => request<EvalRun>(`/runs/${id}`),
  runSamples: (id: string, limit = 100, offset = 0) =>
    request<{ items: SampleRow[]; total: number; limit: number; offset: number }>(`/runs/${id}/samples${qs({ limit, offset })}`),
  wideTableExportUrl: (runId: string, opts: { format: "csv" | "xlsx"; mode: "folded" | "expanded"; dimensions?: string[] | null }) =>
    `/api/runs/${runId}/wide-table/export${qs({ format: opts.format, mode: opts.mode, dimensions: opts.dimensions?.join(",") })}`,
  importHumanScores: (id: string, file: File, expectedRevision: number) => {
    const form = new FormData();
    form.append("file", file);
    form.append("expected_revision", String(expectedRevision));
    return request<EvalRun>(`/runs/${id}/human-scores`, { method: "POST", body: form });
  },
  runBriefs: async (projectId: string, datasetId: string): Promise<EvalRun[]> =>
    request<EvalRun[]>(`/runs${qs({ project_id: projectId, dataset_id: datasetId, limit: 100 })}`),
  createRun: (payload: {
    project_id: string;
    dataset_id: string;
    result_set_id: string;
    name?: string;
    metric_specs: MetricSpec[];
    annotation_jobs?: string[];
    slice_fields: string[];
    session_id?: string | null;
  }) => request<EvalRun>("/runs", { method: "POST", body: JSON.stringify(payload) }),
  compare: (runId: string, baselineId?: string) =>
    request<Comparison | CombinationComparison>(`/runs/${runId}/compare${qs({ baseline: baselineId })}`),
  setPromotion: (runId: string, payload: { approved: boolean; reviewer: string; note?: string }) =>
    request<EvalRun>(`/runs/${runId}/promotion`, { method: "POST", body: JSON.stringify(payload) }),

  // reports
  reports: (params: { project_id?: string; run_id?: string } = {}) => request<ReportInfo[]>(`/reports${qs(params)}`),
  report: (id: string) => request<ReportInfo>(`/reports/${id}`),
  createReport: (payload: {
    project_id: string;
    kind: "run" | "comparison";
    run_id: string;
    baseline_run_id?: string | null;
    title?: string | null;
    session_id?: string | null;
    config?: Record<string, any> | null;
  }) => request<ReportInfo>("/reports", { method: "POST", body: JSON.stringify(payload) }),

  // demo
  seedWorkflowDemo: () => request<WorkflowDemoResult>("/demo/workflow", { method: "POST" }),
};

export type { RunBrief };
