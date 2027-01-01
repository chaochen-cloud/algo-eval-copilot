import type {
  AgentDiscovery,
  AgentHealth,
  AgentProfile,
  EvalDemoResult,
  EvalReport,
  EvalSpec,
  EvalTable,
  EvalTableRows,
  Execution,
  ExecutionWideRows,
  InspectionItems,
  InspectionState,
  MetricConfig,
  PipelineRun,
  Project,
  ProjectDeletionPreview,
  ProjectDeletionResult,
  ProjectExportPreview,
  ProjectImportPreview,
  ProjectImportResult,
  SampleProcess,
  SampleEntry,
  SessionEvent,
  SessionInfo,
  SpecDimension,
  SpecWidePreview,
} from "./types";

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

export interface EvalSpecPayload {
  name: string;
  description?: string;
  rules?: string;
  dimensions: SpecDimension[];
  input_columns?: string[];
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
  qoderModels: () => request<{ models: string[]; error?: string }>("/agents/qoder/models"),
  agentModels: (agentId: string) => request<{ models: string[]; error?: string }>(`/agents/${agentId}/models`),

  // projects
  projects: () => request<Project[]>("/projects"),
  project: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (payload: { name: string; description?: string }) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify(payload) }),
  updateProject: (id: string, patch: Partial<Pick<Project, "name" | "description">>) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  updateProjectWorkflow: (id: string, workflow: Record<string, any>) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify({ workflow }) }),
  projectDeletionPreview: (id: string) => request<ProjectDeletionPreview>(`/projects/${id}/deletion-preview`),
  deleteProject: (id: string, confirmName: string, confirmationToken: string) =>
    request<ProjectDeletionResult>(`/projects/${id}`, {
      method: "DELETE",
      body: JSON.stringify({ confirmed: true, confirm_name: confirmName, confirmation_token: confirmationToken }),
    }),
  projectExportPreview: (id: string) => request<ProjectExportPreview>(`/projects/${id}/export-preview`),
  exportProjectArchive: async (id: string, fallbackName: string) => {
    const resp = await fetch(`/api/projects/${id}/export`, { method: "POST" });
    if (!resp.ok) {
      let detail = `${resp.status} ${resp.statusText}`;
      try {
        const data = await resp.json();
        if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      } catch {
        // ignore
      }
      throw new ApiError(detail, resp.status);
    }
    const blob = await resp.blob();
    const disposition = resp.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    const filename = match?.[1] || `${fallbackName}.aecproj.zip`;
    return { blob, filename };
  },
  previewProjectImport: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ProjectImportPreview>("/projects/import/preview", { method: "POST", body: form });
  },
  importProjectArchive: (file: File, name?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (name?.trim()) form.append("name", name.trim());
    return request<ProjectImportResult>("/projects/import", { method: "POST", body: form });
  },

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

  // stage 1 · 评测数据（eval tables）
  evalTables: (projectId: string) => request<EvalTable[]>(`/projects/${projectId}/eval-tables`),
  evalTable: (id: string) => request<EvalTable>(`/eval-tables/${id}`),
  createEvalTable: (projectId: string, form: FormData) =>
    request<EvalTable>(`/projects/${projectId}/eval-tables`, { method: "POST", body: form }),
  evalTableRows: (id: string, offset = 0, limit = 20) =>
    request<EvalTableRows>(`/eval-tables/${id}/rows${qs({ offset, limit })}`),
  deleteEvalTable: (id: string) => request<{ deleted: boolean }>(`/eval-tables/${id}`, { method: "DELETE" }),

  // stage 2 · 评测配置（eval specs）
  evalSpecs: (projectId: string) => request<EvalSpec[]>(`/projects/${projectId}/eval-specs`),
  evalSpec: (id: string) => request<EvalSpec>(`/eval-specs/${id}`),
  createEvalSpec: (projectId: string, payload: EvalSpecPayload) =>
    request<EvalSpec>(`/projects/${projectId}/eval-specs`, { method: "POST", body: JSON.stringify(payload) }),
  generateSpec: (payload: { project_id: string; description: string; eval_table_id?: string; model?: string; agent_profile_id?: string }) =>
    request<EvalSpecPayload>("/eval-specs/generate", { method: "POST", body: JSON.stringify(payload) }),
  updateEvalSpec: (id: string, patch: Partial<EvalSpecPayload>) =>
    request<EvalSpec>(`/eval-specs/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteEvalSpec: (id: string) => request<{ deleted: boolean }>(`/eval-specs/${id}`, { method: "DELETE" }),
  specWidePreview: (specId: string, evalTableId: string) =>
    request<SpecWidePreview>(`/eval-specs/${specId}/wide-preview${qs({ eval_table_id: evalTableId })}`),

  // stage 3 · 评测执行（executions）
  createExecution: (payload: {
    project_id: string;
    eval_table_id: string;
    eval_spec_id: string;
    name?: string;
    agent_profile_id?: string;
    model?: string | null;
    model_args?: Record<string, any>;
    simulated?: boolean;
    concurrency?: number;
    timeout_seconds?: number;
  }) => request<Execution>("/executions", { method: "POST", body: JSON.stringify(payload) }),
  executions: (projectId: string) => request<Execution[]>(`/projects/${projectId}/executions`),
  execution: (id: string) => request<Execution>(`/executions/${id}`),
  cancelExecution: (id: string) => request<Execution>(`/executions/${id}/cancel`, { method: "POST" }),
  retryFailedExecution: (id: string) => request<Execution>(`/executions/${id}/retry-failed`, { method: "POST" }),
  deleteExecution: (id: string) => request<{ deleted: boolean; reports_deleted: number }>(`/executions/${id}`, { method: "DELETE" }),
  executionSamples: (id: string, params: { offset?: number; limit?: number; status?: string } = {}) =>
    request<{ items: SampleEntry[]; total: number; offset: number; limit: number; counts: Record<string, number> }>(`/executions/${id}/samples${qs(params)}`),
  executionWideRows: (id: string, offset = 0, limit = 50) =>
    request<ExecutionWideRows>(`/executions/${id}/wide-rows${qs({ offset, limit })}`),
  sampleProcess: (executionId: string, sampleId: string) =>
    request<SampleProcess>(`/executions/${executionId}/samples/${encodeURIComponent(sampleId)}/process`),

  // stage 4 · 评测抽检（人工打标，写入宽表 inspection.* 列）
  inspection: (executionId: string) => request<InspectionState>(`/executions/${executionId}/inspection`),
  createInspection: (executionId: string, payload: { ratio: number; name?: string; seed?: number }) =>
    request<InspectionState>(`/executions/${executionId}/inspection`, { method: "POST", body: JSON.stringify(payload) }),
  inspectionItems: (executionId: string, params: { offset?: number; limit?: number; verdict?: string } = {}) =>
    request<InspectionItems>(`/executions/${executionId}/inspection/items${qs(params)}`),
  scoreInspectionItem: (executionId: string, sampleId: string, payload: { verdict: string; note?: string }) =>
    request<InspectionState>(`/executions/${executionId}/inspection/items/${encodeURIComponent(sampleId)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteInspection: (executionId: string) => request<{ deleted: boolean }>(`/executions/${executionId}/inspection`, { method: "DELETE" }),

  // stage 5 · 评测报告（eval reports）
  createEvalReport: (executionId: string, payload: { title?: string; metric_config: MetricConfig }) =>
    request<EvalReport>(`/executions/${executionId}/reports`, { method: "POST", body: JSON.stringify(payload) }),
  createAiReport: (executionId: string, payload: { template?: string; custom_prompt?: string; model?: string; title?: string; agent_profile_id?: string }) =>
    request<EvalReport>(`/executions/${executionId}/ai-report`, { method: "POST", body: JSON.stringify(payload) }),
  reportTemplates: () => request<{ templates: Record<string, string> }>("/report-templates"),
  evalReports: (projectId: string) => request<EvalReport[]>(`/projects/${projectId}/eval-reports`),
  evalReport: (id: string) => request<EvalReport>(`/eval-reports/${id}`),
  deleteEvalReport: (id: string) => request<{ deleted: boolean }>(`/eval-reports/${id}`, { method: "DELETE" }),
  evalReportDownloadUrl: (id: string, format: "md" | "json" | "csv") =>
    `/api/eval-reports/${id}/download${qs({ format })}`,

  // pipeline（配置驱动一键流水线）
  createPipelineRun: (projectId: string, form: FormData) =>
    request<PipelineRun>(`/projects/${projectId}/pipeline-runs`, { method: "POST", body: form }),
  pipelineRuns: (projectId: string) => request<PipelineRun[]>(`/projects/${projectId}/pipeline-runs`),
  pipelineRun: (id: string) => request<PipelineRun>(`/pipeline-runs/${id}`),
  continuePipelineRun: (id: string) => request<PipelineRun>(`/pipeline-runs/${id}/continue`, { method: "POST" }),
  cancelPipelineRun: (id: string) => request<PipelineRun>(`/pipeline-runs/${id}/cancel`, { method: "POST" }),
  deletePipelineRun: (id: string) => request<{ deleted: boolean }>(`/pipeline-runs/${id}`, { method: "DELETE" }),

  // demo
  demoEval: () => request<EvalDemoResult>("/demo/eval", { method: "POST" }),
};