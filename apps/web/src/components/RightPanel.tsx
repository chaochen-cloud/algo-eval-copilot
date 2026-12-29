import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bot,
  Check,
  CheckCircle2,
  ChevronRight,
  Database,
  Eye,
  FileText,
  FlaskConical,
  History,
  Info,
  Play,
  Plus,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Sparkles,
  Upload,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import type { AgentHealth, AgentProfile, AnnotationJob, DataAsset, Dataset, EvalRun, Project, ResultSet, SessionInfo, TaskType } from "../types";
import {
  TASK_DATASET_HINT,
  TASK_DESCRIPTIONS,
  TASK_LABELS,
  fmtDate,
  fmtNumber,
  fmtShortDate,
  metricLabel,
  primaryMetricName,
  runStatusLabel,
  sessionStatusLabel,
} from "../format";
import {
  MetricFormFields,
  defaultMetricForm,
  metricFormFromSpecs,
  metricFormToSpecs,
  type MetricFormState,
} from "./MetricConfig";
import { ErrorBox, Field, InfoBox, Modal, Spinner, StatusDot, StatusPill } from "./ui";
import AssetWizardModal, { AssetStagePanel } from "./AssetWizardModal";
import ProjectCreateForm from "./ProjectCreateForm";
import Stage2Panel from "./Stage2Panel";
import Stage3Panel from "./Stage3Panel";
import Stage4ConfigPanel from "./Stage4ConfigPanel";
import { useWorkflow } from "../useWorkflow";

function FromAssetModal({ project, asset, onClose, onCreated }: { project: Project; asset: DataAsset; onClose: () => void; onCreated: (dataset: Dataset) => void }) {
  const [name, setName] = useState(asset.name);
  const [policy, setPolicy] = useState<"required" | "optional">("required");
  const [metadataText, setMetadataText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    if (!name.trim()) { setError("请填写数据集名称"); return; }
    setBusy(true);
    setError(null);
    try {
      const metadataFields = metadataText.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
      const dataset = await api.createDatasetFromAsset({
        project_id: project.id, asset_id: asset.id, name: name.trim(),
        reference_policy: policy, metadata_fields: metadataFields.length ? metadataFields : undefined,
      });
      onCreated(dataset);
    } catch (err: any) {
      setError(err?.message || "从资产创建数据集失败");
      setBusy(false);
    }
  };
  return (
    <Modal title="从资产引用数据集" subtitle={`资产 ${asset.name} · ${asset.row_count} 行 · 按项目任务类型做标注校验`} onClose={onClose} size="sm" ariaLabel="从资产引用数据集">
      <div className="form-stack">
        <Field label="数据集名称" required><input className="input" value={name} onChange={(e) => setName(e.target.value)} disabled={busy} /></Field>
        <Field label="参考值策略" hint={policy === "optional" ? "允许缺少参考值；此数据集须使用组合评估。" : "每条样本都需要标注（默认）。"}>
          <select className="select" value={policy} onChange={(e) => setPolicy(e.target.value === "optional" ? "optional" : "required")} disabled={busy}>
            <option value="required">每条样本都需要参考值（默认）</option>
            <option value="optional">允许缺少参考值</option>
          </select>
        </Field>
        <Field label="分桶字段（可选）" hint="逗号分隔，留空则使用除 ID/标注外的全部字段。"><input className="input mono-input" value={metadataText} onChange={(e) => setMetadataText(e.target.value)} placeholder="channel, difficulty" disabled={busy} /></Field>
        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose} disabled={busy}>取消</button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={busy}>{busy ? <Spinner size={15} /> : <Plus size={15} />} 创建数据集</button>
        </div>
      </div>
    </Modal>
  );
}

interface RightPanelProps {
  tab: "agent" | "business";
  onTabChange: (tab: "agent" | "business") => void;
  focusStage?: { stage: number; seq: number } | null;
  project: Project | null;
  agents: AgentProfile[];
  onAgentsChange: (agents: AgentProfile[]) => void;
  selectedAgentId: string;
  onSelectAgent: (id: string) => void;
  session: SessionInfo | null;
  datasets: Dataset[];
  runs: EvalRun[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  onUploadDataset: () => void;
  onPreviewDataset: (id: string) => void;
  onOpenResults: () => void;
  onNewRun: () => void;
  onOpenRun: (id: string) => void;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onProjectUpdated: (project: Project) => void;
  onSeedDemo: () => void;
  seedingDemo: boolean;
  onSetMode: (modeId: string) => Promise<void>;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onRefreshData: () => void;
  onRefreshProjectData: () => Promise<void>;
  onCreateProject?: (project: Project) => void;
  createProjectSignal?: number;
  sessionId?: string | null;
}

function AgentTab({
  agents,
  onAgentsChange,
  selectedAgentId,
  onSelectAgent,
  session,
  onSetMode,
  onToast,
}: {
  agents: AgentProfile[];
  onAgentsChange: (agents: AgentProfile[]) => void;
  selectedAgentId: string;
  onSelectAgent: (id: string) => void;
  session: SessionInfo | null;
  onSetMode: (modeId: string) => Promise<void>;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [health, setHealth] = useState<Record<string, AgentHealth | "loading">>({});
  const [command, setCommand] = useState("");
  const [argsText, setArgsText] = useState("[]");
  const [envText, setEnvText] = useState("{}");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [modeBusy, setModeBusy] = useState(false);

  const selected = useMemo(
    () => agents.find((a) => a.id === selectedAgentId) || agents[0] || null,
    [agents, selectedAgentId],
  );

  useEffect(() => {
    if (!selected) return;
    setCommand(selected.command);
    setArgsText(JSON.stringify(selected.args || [], null, 2));
    setEnvText(JSON.stringify(selected.env || {}, null, 2));
    setFormError(null);
  }, [selected?.id, selected?.updated_at]);

  const checkHealth = async (list: AgentProfile[]) => {
    const initial: Record<string, AgentHealth | "loading"> = {};
    list.forEach((a) => (initial[a.id] = "loading"));
    setHealth(initial);
    await Promise.all(
      list.map(async (agent) => {
        try {
          const result = await api.agentHealth(agent.id);
          setHealth((prev) => ({ ...prev, [agent.id]: result }));
        } catch (err: any) {
          setHealth((prev) => ({
            ...prev,
            [agent.id]: { ok: false, level: "error", message: err?.message || "检查失败" },
          }));
        }
      }),
    );
  };

  useEffect(() => {
    if (agents.length) void checkHealth(agents);
  }, [agents.length]);

  const saveAgent = async () => {
    if (!selected) return;
    setFormError(null);
    let args: string[];
    let env: Record<string, string>;
    try {
      const parsedArgs = JSON.parse(argsText || "[]");
      if (!Array.isArray(parsedArgs) || parsedArgs.some((a) => typeof a !== "string")) {
        throw new Error("args 必须是字符串数组，例如 [\"--acp\"]");
      }
      args = parsedArgs;
      const parsedEnv = JSON.parse(envText || "{}");
      if (!parsedEnv || typeof parsedEnv !== "object" || Array.isArray(parsedEnv)) {
        throw new Error("env 必须是 JSON 对象，例如 {\"KEY\": \"value\"}");
      }
      env = Object.fromEntries(Object.entries(parsedEnv).map(([k, v]) => [k, String(v)]));
    } catch (err: any) {
      setFormError(err?.message || "JSON 格式错误");
      return;
    }
    if (!command.trim()) {
      setFormError("启动命令不能为空");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateAgent(selected.id, { command: command.trim(), args, env });
      onAgentsChange(agents.map((a) => (a.id === updated.id ? updated : a)));
      onToast("success", `已保存 Agent「${updated.name}」配置，新会话生效`);
      void checkHealth([updated]);
    } catch (err: any) {
      setFormError(err?.message || "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const modes = session?.modes?.availableModes || [];
  const currentMode = session?.current_mode_id || session?.modes?.currentModeId || "";
  const modeInfo = modes.find((m) => m.id === currentMode);

  const changeMode = async (modeId: string) => {
    if (!modeId || modeId === currentMode) return;
    setModeBusy(true);
    try {
      await onSetMode(modeId);
    } finally {
      setModeBusy(false);
    }
  };

  const resetForm = () => {
    if (!selected) return;
    setCommand(selected.command);
    setArgsText(JSON.stringify(selected.args || [], null, 2));
    setEnvText(JSON.stringify(selected.env || {}, null, 2));
    setFormError(null);
  };

  return (
    <div className="panel-scroll">
      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">Agent 接入</div>
            <div className="section-desc">通过 ACP（stdio JSON-RPC）连接本地 Agent，选择新建会话默认使用的 Agent。</div>
          </div>
          <button className="icon-btn" title="重新检查健康状态" onClick={() => void checkHealth(agents)}>
            <RefreshCw size={15} />
          </button>
        </div>

        <div className="agent-list">
          {agents.map((agent) => {
            const active = selected?.id === agent.id;
            const h = health[agent.id];
            const level = h === "loading" || !h ? "loading" : h.ok ? "ok" : "error";
            return (
              <button
                key={agent.id}
                className={`agent-card ${active ? "active" : ""}`}
                onClick={() => onSelectAgent(agent.id)}
              >
                <div className="agent-card-top">
                  <div className="agent-card-icon">
                    <Bot size={17} />
                  </div>
                  <div className="agent-card-name">{agent.name}</div>
                  {active && <span className="mini-tag accent">新会话默认</span>}
                </div>
                <div className="agent-card-desc">{agent.description}</div>
                <div className={`agent-health level-${level}`}>
                  {h === "loading" || !h ? <Spinner size={12} /> : h.ok ? <CheckCircle2 size={13} /> : <XCircle size={13} />}
                  <span>{h === "loading" || !h ? "检查中…" : h.message}</span>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {session && (
        <section className="panel-section">
          <div className="section-title">当前会话</div>
          <div className="info-card">
            <div className="info-row">
              <span>会话状态</span>
              <StatusPill status={session.status} label={sessionStatusLabel(session.status)} pulse={session.status === "running" || session.status === "waiting_permission"} />
            </div>
            <div className="info-row">
              <span>使用 Agent</span>
              <strong>{session.agent_name || session.agent_profile_id}</strong>
            </div>
            {session.acp_session_id && (
              <div className="info-row">
                <span>ACP 会话</span>
                <code>{session.acp_session_id.slice(0, 18)}…</code>
              </div>
            )}
            <div className="info-row column">
              <span>工作目录</span>
              <code className="path-code">{session.workspace_path}</code>
            </div>
          </div>

          {modes.length > 0 && (
            <div className="mode-box">
              <label className="field">
                <span className="field-label">Agent 运行模式</span>
                <div className="mode-select-row">
                  <select
                    className="select"
                    value={currentMode}
                    disabled={modeBusy}
                    onChange={(e) => void changeMode(e.target.value)}
                  >
                    {modes.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                  </select>
                  {modeBusy && <Spinner size={15} />}
                </div>
              </label>
              <div className="field-hint">
                {modeInfo?.description || "模式由 Agent 提供。"} {modeInfo?.description?.includes("Prompts") ? "工具调用会通过 ACP 发起授权请求，显示为审批卡片。" : ""}
              </div>
            </div>
          )}

          {session.status === "error" && session.last_error && <ErrorBox>{session.last_error}</ErrorBox>}
        </section>
      )}

      {selected && (
        <section className="panel-section">
          <div className="section-head">
            <div>
              <div className="section-title">编辑「{selected.name}」</div>
              <div className="section-desc">修改在新建会话时生效；当前会话继续使用创建时的配置快照。</div>
            </div>
            <Settings2 size={16} className="muted-icon" />
          </div>
          {selected.kind === "qoder" && (
            <InfoBox>
              Qoder CLI 原生支持 <code>qoder --acp</code>，无需额外适配层。首次创建会话会自动执行 <code>qodercli-login</code> 认证，约需 10 秒。
            </InfoBox>
          )}
          <div className="permission-note">
            <ShieldCheck size={15} />
            <span>{selected.permission_policy?.note || "工具调用审批由 Agent 通过 ACP 发起，在对话中显示为审批卡片。"}</span>
          </div>
          <details className="advanced-box">
            <summary>高级参数（启动命令 / 参数 / 环境变量）</summary>
            <div className="advanced-body">
              <label className="field">
                <span className="field-label">启动命令</span>
                <input className="input mono-input" value={command} onChange={(e) => setCommand(e.target.value)} />
              </label>
              <label className="field">
                <span className="field-label">参数（JSON 数组）</span>
                <textarea
                  className="textarea mono-input"
                  rows={3}
                  value={argsText}
                  onChange={(e) => setArgsText(e.target.value)}
                  spellCheck={false}
                />
                <span className="field-hint">支持 {"${REPO_ROOT}"} 占位符。Qoder 默认使用 ["--acp"]。</span>
              </label>
              <label className="field">
                <span className="field-label">环境变量（JSON 对象）</span>
                <textarea
                  className="textarea mono-input"
                  rows={3}
                  value={envText}
                  onChange={(e) => setEnvText(e.target.value)}
                  spellCheck={false}
                />
                <span className="field-hint">平台会自动注入 EVAL_API_URL、EVAL_SESSION_ID、EVAL_PROJECT_ID 与 evalctl 的 PATH。</span>
              </label>
              {formError && <ErrorBox>{formError}</ErrorBox>}
              <div className="form-actions">
                <button className="btn btn-outline btn-sm" onClick={resetForm} disabled={saving}>
                  重置
                </button>
                <button className="btn btn-primary btn-sm" onClick={() => void saveAgent()} disabled={saving}>
                  {saving ? <Spinner size={13} /> : <Save size={14} />}
                  保存配置
                </button>
              </div>
            </div>
          </details>
        </section>
      )}
    </div>
  );
}

const STAGE_CONFIG_STAGES = [
  { n: 1, title: "评测种子" },
  { n: 2, title: "评测数据" },
  { n: 3, title: "评测配置" },
  { n: 4, title: "汇总报告" },
] as const;

function StageConfigSection({ project, datasets, resultSets, annotationJobs, runs, focusStage, onRefreshProjectData, onOpenReport, onToast, onCreateProject, createProjectSignal, sessionId }: {
  project: Project;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  focusStage?: { stage: number; seq: number } | null;
  onRefreshProjectData: () => Promise<void>;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onCreateProject?: (project: Project) => void;
  createProjectSignal?: number;
  sessionId?: string | null;
}) {
  const wf = useWorkflow({ project, datasets, resultSets, annotationJobs, runs, onRefresh: onRefreshProjectData, onToast });
  const { workflow, stale, busy, error } = wf;
  const [openStage, setOpenStage] = useState<number | null>(focusStage?.stage ?? null);
  const [showCreateProject, setShowCreateProject] = useState(false);
  const cardRefs = useRef<Record<number, HTMLDivElement | null>>({});
  const dataset = datasets.find((d) => d.id === workflow.datasetId) || null;

  useEffect(() => {
    if (!focusStage) return;
    setOpenStage(focusStage.stage);
    cardRefs.current[focusStage.stage]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [focusStage?.seq]);

  useEffect(() => {
    if (!createProjectSignal) return;
    setOpenStage(1);
    setShowCreateProject(true);
    cardRefs.current[1]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [createProjectSignal]);

  const configured = (n: number) =>
    n === 1 ? !!workflow.datasetId
      : n === 2 ? !!workflow.stage2
        : n === 3 ? !!workflow.stage3
          : !!workflow.stage4?.reportId;

  return (
    <section className="panel-section">
      <div className="section-head">
        <div>
          <div className="section-title">阶段配置</div>
          <div className="section-desc">回改引导工作流各阶段设置。保存只记录配置；与已执行配置不同时下游标记 stale，需手动重跑。</div>
        </div>
      </div>
      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="stage-config-list">
        {STAGE_CONFIG_STAGES.map((s) => (
          <div key={s.n} className={`stage-config-card ${stale[s.n as 1 | 2 | 3 | 4] ? "stale" : ""}`} ref={(el) => { cardRefs.current[s.n] = el; }}>
            <div className="stage-config-head">
              <button type="button" className="stage-config-toggle" onClick={() => setOpenStage(openStage === s.n ? null : s.n)}>
                <ChevronRight size={14} className={`stage-config-chevron ${openStage === s.n ? "open" : ""}`} />
                <span className="stage-config-name">阶段 {s.n} · {s.title}</span>
                {!!workflow.stage && workflow.stage >= s.n && <Check size={13} className="stage-config-done" />}
                {!configured(s.n) && <span className="mini-tag">未配置</span>}
                {stale[s.n as 1 | 2 | 3 | 4] && <span className="stage-config-stale-badge">stale</span>}
              </button>
              {stale[s.n as 1 | 2 | 3 | 4] && (
                <button className="mini-btn" onClick={() => void wf.rerun(s.n)} disabled={!!busy} title="按已保存配置重跑此阶段及下游">
                  {busy === `rerun-${s.n}` ? <Spinner size={12} /> : <RefreshCw size={12} />} 重跑此阶段及下游
                </button>
              )}
            </div>
            {openStage === s.n && (
              <div className="stage-config-body">
                {s.n === 1 && (
                  <div className="form-stack">
                    {onCreateProject && (
                      <div className="detail-card form-stack">
                        <button type="button" className="stage-config-toggle" onClick={() => setShowCreateProject((v) => !v)}>
                          <ChevronRight size={14} className={`stage-config-chevron ${showCreateProject ? "open" : ""}`} />
                          <span className="stage-config-name">新建项目</span>
                        </button>
                        {showCreateProject && (
                          <ProjectCreateForm onCreated={onCreateProject} onCancel={() => setShowCreateProject(false)} />
                        )}
                      </div>
                    )}
                    {dataset ? (
                      <InfoBox>当前数据集：{dataset.name}（{dataset.row_count} 行{workflow.assetId ? ` · 资产 ${workflow.assetId}` : ""}）。重新导入资产会创建新数据集并标记下游 stale。</InfoBox>
                    ) : (
                      <InfoBox>尚未配置：导入资产并引用为数据集，或在下方「数据资产 / 数据集」操作后到主视图工作流引用。</InfoBox>
                    )}
                    {busy === "stage1" ? <div className="loading-row"><Spinner size={16} /> 正在引用资产…</div> : <AssetStagePanel onCreated={(asset) => void wf.onAssetCreated(asset)} />}
                  </div>
                )}
                {s.n === 2 && (
                  dataset ? (
                    busy === "stage2" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> : (
                      <Stage2Panel
                        project={project} dataset={dataset} datasets={datasets} resultSets={resultSets} annotationJobs={annotationJobs}
                        initial={workflow.stage2} onSaveConfig={wf.saveStage2Config} sessionId={sessionId}
                        onPick={(s2) => void wf.onStage2(s2)} onRefresh={() => void onRefreshProjectData()}
                      />
                    )
                  ) : <InfoBox>未配置：请先在阶段 1 导入资产并引用为数据集。</InfoBox>
                )}
                {s.n === 3 && (
                  dataset && workflow.stage2?.resultSetId ? (
                    busy === "stage3" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> : (
                      <Stage3Panel
                        project={project} dataset={dataset} resultSets={resultSets} annotationJobs={annotationJobs}
                        resultSetId={workflow.stage2.resultSetId} initialStage3={workflow.stage3} initialStage2={workflow.stage2} onSaveConfig={wf.saveStage3Config} sessionId={sessionId}
                        onDone={(s3) => void wf.onStage3(s3)} onRefresh={() => void onRefreshProjectData()}
                      />
                    )
                  ) : <InfoBox>未配置：请先在阶段 2 产出待评结果集。</InfoBox>
                )}
                {s.n === 4 && (
                  workflow.stage3?.runId ? (
                    <div className="form-stack">
                      <div className="combination-toolbar">
                        <span className="detail-note">评测运行 {workflow.stage3.runId}{workflow.stage4?.reportId ? ` · 报告 ${workflow.stage4.reportId}` : " · 尚未生成报告"}</span>
                        <div className="report-toolbar-actions">
                          <button className="btn btn-primary btn-sm" onClick={() => void wf.generateReport()} disabled={!!busy}>
                            {busy === "stage4" ? <Spinner size={13} /> : <FileText size={13} />} 生成报告
                          </button>
                          {workflow.stage4?.reportId && (
                            <button className="btn btn-outline btn-sm" onClick={() => onOpenReport({ runId: workflow.stage3!.runId!, reportId: workflow.stage4!.reportId! })}>
                              <FileText size={13} /> 查看报告
                            </button>
                          )}
                        </div>
                      </div>
                      {stale[4] && <InfoBox>上游已变化（stale），建议重跑后重新生成报告。</InfoBox>}
                      <Stage4ConfigPanel run={runs.find((r) => r.id === workflow.stage3!.runId) ?? null} initial={workflow.stage4?.reportConfig} onSave={wf.saveStage4Config} saving={busy === "save-stage4"} />
                    </div>
                  ) : <InfoBox>未配置：请先在阶段 3 发起执行。</InfoBox>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function BusinessTab({
  project,
  datasets,
  runs,
  resultSets,
  annotationJobs,
  focusStage,
  onUploadDataset,
  onPreviewDataset,
  onOpenResults,
  onNewRun,
  onOpenRun,
  onOpenReport,
  onProjectUpdated,
  onSeedDemo,
  seedingDemo,
  onToast,
  onRefreshData,
  onRefreshProjectData,
  onCreateProject,
  createProjectSignal,
  sessionId,
}: {
  project: Project | null;
  datasets: Dataset[];
  runs: EvalRun[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  focusStage?: { stage: number; seq: number } | null;
  onUploadDataset: () => void;
  onPreviewDataset: (id: string) => void;
  onOpenResults: () => void;
  onNewRun: () => void;
  onOpenRun: (id: string) => void;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onProjectUpdated: (project: Project) => void;
  onSeedDemo: () => void;
  seedingDemo: boolean;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onRefreshData: () => void;
  onRefreshProjectData: () => Promise<void>;
  onCreateProject?: (project: Project) => void;
  createProjectSignal?: number;
  sessionId?: string | null;
}) {
  const [name, setName] = useState(project?.name || "");
  const [description, setDescription] = useState(project?.description || "");
  const [taskType, setTaskType] = useState<TaskType>(project?.task_type || "classification");
  const [metricForm, setMetricForm] = useState<MetricFormState>(() =>
    metricFormFromSpecs(project?.task_type || "classification", project?.metric_specs),
  );
  const [sliceText, setSliceText] = useState((project?.slice_fields || []).join(", "));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [assets, setAssets] = useState<DataAsset[]>([]);
  const [showAssetWizard, setShowAssetWizard] = useState(false);
  const [referAsset, setReferAsset] = useState<DataAsset | null>(null);

  const loadAssets = () => {
    api.assets().then(setAssets).catch(() => { /* assets are optional */ });
  };
  useEffect(() => { loadAssets(); }, [project?.id]);

  useEffect(() => {
    if (!project) return;
    setName(project.name);
    setDescription(project.description);
    setTaskType(project.task_type);
    setMetricForm(metricFormFromSpecs(project.task_type, project.metric_specs));
    setSliceText((project.slice_fields || []).join(", "));
    setError(null);
  }, [project?.id, project?.updated_at]);

  if (!project) {
    return (
      <div className="panel-scroll">
        <div className="panel-placeholder">请选择一个项目</div>
      </div>
    );
  }

  const changeTask = (next: TaskType) => {
    setTaskType(next);
    setMetricForm(defaultMetricForm(next));
  };

  const saveProject = async () => {
    setError(null);
    if (!name.trim()) {
      setError("项目名称不能为空");
      return;
    }
    let specs;
    try {
      specs = metricFormToSpecs(taskType, metricForm);
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    const sliceFields = Array.from(
      new Set(
        sliceText
          .split(/[,，\s]+/)
          .map((s) => s.trim())
          .filter(Boolean),
      ),
    );
    setSaving(true);
    try {
      const updated = await api.updateProject(project.id, {
        name: name.trim(),
        description,
        task_type: taskType,
        metric_specs: specs,
        slice_fields: sliceFields,
      });
      onProjectUpdated(updated);
      onToast("success", "业务配置已保存，新会话与新评测将使用最新配置");
    } catch (err: any) {
      setError(err?.message || "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const availableSlices = useMemo(() => {
    const set = new Set<string>();
    datasets.forEach((d) => (d.metadata_available || []).forEach((f) => set.add(f)));
    return Array.from(set);
  }, [datasets]);

  const selectedSlices = sliceText
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);

  const toggleSlice = (field: string) => {
    const next = selectedSlices.includes(field)
      ? selectedSlices.filter((f) => f !== field)
      : [...selectedSlices, field];
    setSliceText(next.join(", "));
  };

  return (
    <>
    <div className="panel-scroll">
      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">项目配置</div>
            <div className="section-desc">定义任务类型、默认指标与分桶字段。修改只影响新会话与新评测，已有会话保留配置快照。</div>
          </div>
          <button className="btn btn-outline btn-sm" onClick={onOpenResults}>
            <History size={14} /> 历史结果集
          </button>
        </div>
        <div className="form-stack">
          {metricForm.llm_judge.enabled && (
            <InfoBox>
              准备数据、编辑规则和保存配置不会调用 Agent。只有显式点击「开始评测」后才会启动本机 Qoder 的独立 ACP 裁判会话，可能消耗 Qoder 额度；请先在 Agent 页面确认 Qoder 配置与登录状态。
            </InfoBox>
          )}
          <label className="field">
            <span className="field-label">项目名称</span>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span className="field-label">描述</span>
            <textarea className="textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <label className="field">
            <span className="field-label">任务类型</span>
            <select className="select" value={taskType} onChange={(e) => changeTask(e.target.value as TaskType)}>
              {(Object.keys(TASK_LABELS) as TaskType[]).map((t) => (
                <option key={t} value={t}>
                  {TASK_LABELS[t]} · {TASK_DESCRIPTIONS[t]}
                </option>
              ))}
            </select>
            <span className="field-hint">切换任务类型会重置默认指标。{TASK_DATASET_HINT[taskType]}</span>
          </label>

          <div className="field">
            <span className="field-label">默认指标</span>
            {taskType === "structured" ? (
              <InfoBox>结构化任务没有参考指标插件。评测在「新建评测」中以组合评估进行，仅支持 Agent 规则评分与人工评分维度。</InfoBox>
            ) : (
              <MetricFormFields task={taskType} value={metricForm} onChange={setMetricForm} />
            )}
          </div>

          <div className="field">
            <span className="field-label">默认分桶字段</span>
            {availableSlices.length > 0 && (
              <div className="chip-select">
                {availableSlices.map((field) => (
                  <button
                    key={field}
                    type="button"
                    className={`select-chip ${selectedSlices.includes(field) ? "active" : ""}`}
                    onClick={() => toggleSlice(field)}
                  >
                    {field}
                  </button>
                ))}
              </div>
            )}
            <input
              className="input"
              value={sliceText}
              placeholder="例如 channel, difficulty（逗号分隔）"
              onChange={(e) => setSliceText(e.target.value)}
            />
            <span className="field-hint">来自数据集 metadata 字段，用于按桶查看指标与对比差异。</span>
          </div>

          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="form-actions">
            <button className="btn btn-primary btn-sm" onClick={() => void saveProject()} disabled={saving}>
              {saving ? <Spinner size={13} /> : <Save size={14} />}
              保存配置
            </button>
          </div>
        </div>
      </section>

      <StageConfigSection
        project={project}
        datasets={datasets}
        resultSets={resultSets}
        annotationJobs={annotationJobs}
        runs={runs}
        focusStage={focusStage}
        onRefreshProjectData={onRefreshProjectData}
        onOpenReport={onOpenReport}
        onToast={onToast}
        onCreateProject={onCreateProject}
        createProjectSignal={createProjectSignal}
        sessionId={sessionId}
      />

      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">
              数据资产 <span className="section-count">{assets.length}</span>
            </div>
            <div className="section-desc">工作区级种子数据（表格 / HTTP），可被多个项目引用为数据集。</div>
          </div>
          <button className="btn btn-outline btn-sm" onClick={() => setShowAssetWizard(true)}>
            <Upload size={14} />
            导入资产
          </button>
        </div>
        {assets.length === 0 ? (
          <div className="empty-card">
            <Database size={20} />
            <div>
              <strong>还没有数据资产</strong>
              <span>导入 csv / xlsx / json / jsonl 表格或 HTTP 拉取，再引用到本项目。</span>
            </div>
          </div>
        ) : (
          <div className="list-cards">
            {assets.map((a) => (
              <div key={a.id} className="list-card">
                <div className="list-card-icon"><Database size={16} /></div>
                <div className="list-card-body">
                  <div className="list-card-title">{a.name}</div>
                  <div className="list-card-sub">
                    {a.source_type === "http" ? "HTTP" : "上传"} <span className="dot-sep">·</span> {a.row_count} 行 <span className="dot-sep">·</span> {a.format} <span className="dot-sep">·</span> {runStatusLabel(a.status)}
                  </div>
                </div>
                <button className="mini-btn" disabled={a.status !== "ready" || !project} onClick={() => setReferAsset(a)} title="引用为本项目数据集">
                  <Plus size={14} />
                  引用
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">
              数据集 <span className="section-count">{datasets.length}</span>
            </div>
            <div className="section-desc">JSONL / CSV，按样本 ID 对齐标注与预测。</div>
          </div>
          <button className="btn btn-outline btn-sm" onClick={onUploadDataset}>
            <Upload size={14} />
            上传
          </button>
        </div>
        {datasets.length === 0 ? (
          <div className="empty-card">
            <Database size={20} />
            <div>
              <strong>还没有数据集</strong>
              <span>上传 JSONL、JSON 或 CSV 文件。组合评估允许导入缺少参考值的样本。</span>
            </div>
          </div>
        ) : (
          <div className="list-cards">
            {datasets.map((d) => (
              <div key={d.id} className="list-card">
                <div className="list-card-icon">
                  <Database size={16} />
                </div>
                <div className="list-card-body">
                  <div className="list-card-title">{d.name}</div>
                  <div className="list-card-sub">
                    {d.row_count} 条样本 <span className="dot-sep">·</span> {d.metadata_available.length} 个可用分桶字段{" "}
                    <span className="dot-sep">·</span> {fmtShortDate(d.created_at)}
                    {d.reference_policy === "optional" && <><span className="dot-sep">·</span> 参考值可选</>}
                    {d.asset_id && <><span className="dot-sep">·</span> 来自资产</>}
                  </div>
                </div>
                <button className="mini-btn" onClick={() => onPreviewDataset(d.id)} title="预览数据集">
                  <Eye size={14} />
                  预览
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">
              评测运行 <span className="section-count">{runs.length}</span>
            </div>
            <div className="section-desc">查看指标、分桶差异与版本对比。</div>
          </div>
          <div className="section-actions">
            <button className="icon-btn" title="刷新" onClick={onRefreshData}>
              <RefreshCw size={15} />
            </button>
            <button className="btn btn-primary btn-sm" onClick={onNewRun} disabled={datasets.length === 0}>
              <Play size={14} />
              新建评测
            </button>
          </div>
        </div>
        {datasets.length === 0 && <div className="field-hint standalone">请先上传数据集，再发起评测运行。</div>}
        {runs.length === 0 ? (
          <div className="empty-card">
            <FlaskConical size={20} />
            <div>
              <strong>还没有评测运行</strong>
              <span>上传数据集与结果集后发起评测，或直接和 Agent 对话让它帮你完成。</span>
            </div>
          </div>
        ) : (
          <div className="run-list">
            {runs.map((run) => {
              const combination = run.summary?.combination;
              const primary = combination ? null : primaryMetricName(run.task_type, run.metrics || {});
              const running = run.status === "queued" || run.status === "running";
              const extraMetrics = Object.entries(run.metrics || {})
                .filter(([k]) => k !== primary)
                .slice(0, 1);
              return (
                <button key={run.id} className="run-list-item" onClick={() => onOpenRun(run.id)}>
                  <div className="run-list-status">
                    <StatusDot status={run.status} />
                  </div>
                  <div className="run-list-body">
                    <div className="run-list-title-row">
                      <span className="run-list-title">{run.name}</span>
                      <span className={`run-status-chip tone-${run.status === "completed" ? "good" : run.status === "failed" ? "danger" : "active"}`}>
                        {runStatusLabel(run.status)}
                      </span>
                    </div>
                    <div className="run-list-sub">
                      {run.result_name} <span className="dot-sep">·</span> {fmtShortDate(run.created_at)}
                      {combination && <><span className="dot-sep">·</span> 组合评估 · {(combination.dimensions || []).length} 个维度</>}
                    </div>
                    {run.status === "completed" && primary && (
                      <div className="run-list-metrics">
                        <span className="run-mini-metric">
                          {metricLabel(primary)} <strong>{fmtNumber(run.metrics[primary])}</strong>
                        </span>
                        {extraMetrics.map(([k, v]) => (
                          <span key={k} className="run-mini-metric muted">
                            {metricLabel(k)} {fmtNumber(v)}
                          </span>
                        ))}
                      </div>
                    )}
                    {running && <div className="run-mini-running">正在计算指标…</div>}
                    {run.status === "failed" && run.error && <div className="run-mini-error">{run.error}</div>}
                  </div>
                  <ChevronRight size={16} className="run-list-arrow" />
                </button>
              );
            })}
          </div>
        )}
        {runs.length === 0 && datasets.length === 0 && (
          <button className="btn btn-outline btn-sm full-width" onClick={onSeedDemo} disabled={seedingDemo}>
            {seedingDemo ? <Spinner size={13} /> : <Sparkles size={14} />}
            {seedingDemo ? "正在生成示例…" : "载入示例评测项目"}
          </button>
        )}
      </section>

      <div className="panel-foot-note">
        <Info size={13} />
        <span>评测引擎在本地运行，数据与报告保存在项目 workspace 目录。</span>
      </div>
    </div>
    {showAssetWizard && (
      <AssetWizardModal
        onClose={() => setShowAssetWizard(false)}
        onCreated={(asset) => { setShowAssetWizard(false); setAssets((prev) => [asset, ...prev.filter((a) => a.id !== asset.id)]); onToast("success", `数据资产「${asset.name}」已就绪，可引用为数据集`); }}
      />
    )}
    {referAsset && project && (
      <FromAssetModal
        project={project}
        asset={referAsset}
        onClose={() => setReferAsset(null)}
        onCreated={(dataset) => { setReferAsset(null); onToast("success", `已从资产创建数据集「${dataset.name}」`); onRefreshData(); }}
      />
    )}
    </>
  );
}

export default function RightPanel(props: RightPanelProps) {
  const { tab, onTabChange, project, session } = props;
  return (
    <aside className="right-panel">
      <div className="right-tabs">
        <button className={`right-tab ${tab === "agent" ? "active" : ""}`} onClick={() => onTabChange("agent")}>
          <Bot size={15} />
          Agent
        </button>
        <button className={`right-tab ${tab === "business" ? "active" : ""}`} onClick={() => onTabChange("business")}>
          <Settings2 size={15} />
          业务配置
        </button>
      </div>
      {tab === "agent" ? (
        <AgentTab
          agents={props.agents}
          onAgentsChange={props.onAgentsChange}
          selectedAgentId={props.selectedAgentId}
          onSelectAgent={props.onSelectAgent}
          session={session}
          onSetMode={props.onSetMode}
          onToast={props.onToast}
        />
      ) : (
        <BusinessTab
          key={project?.id || "none"}
          project={project}
          datasets={props.datasets}
          runs={props.runs}
          resultSets={props.resultSets}
          annotationJobs={props.annotationJobs}
          focusStage={props.focusStage}
          onUploadDataset={props.onUploadDataset}
          onPreviewDataset={props.onPreviewDataset}
          onOpenResults={props.onOpenResults}
          onNewRun={props.onNewRun}
          onOpenRun={props.onOpenRun}
          onOpenReport={props.onOpenReport}
          onProjectUpdated={props.onProjectUpdated}
          onSeedDemo={props.onSeedDemo}
          seedingDemo={props.seedingDemo}
          onToast={props.onToast}
          onRefreshData={props.onRefreshData}
          onRefreshProjectData={props.onRefreshProjectData}
          onCreateProject={props.onCreateProject}
          createProjectSignal={props.createProjectSignal}
          sessionId={props.sessionId}
        />
      )}
    </aside>
  );
}
