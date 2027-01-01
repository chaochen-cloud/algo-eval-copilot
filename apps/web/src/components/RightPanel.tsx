import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bot,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Database,
  Download,
  FileText,
  FlaskConical,
  Info,
  Layers,
  PanelRightClose,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Upload,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import PipelinePanel from "./PipelinePanel";
import type { AgentHealth, AgentProfile, EvalReport, EvalSpec, EvalTable, Execution, Project, ProjectImportPreview, SessionInfo } from "../types";
import { fmtShortDate, sessionStatusLabel } from "../format";
import { ErrorBox, InfoBox, Spinner, StatusPill } from "./ui";

interface RightPanelProps {
  tab: "agent" | "business";
  onTabChange: (tab: "agent" | "business") => void;
  project: Project | null;
  agents: AgentProfile[];
  onAgentsChange: (agents: AgentProfile[]) => void;
  selectedAgentId: string;
  onSelectAgent: (id: string) => void;
  session: SessionInfo | null;
  onProjectUpdated: (project: Project) => void;
  onProjectImported: (project: Project) => void;
  onSetMode: (modeId: string) => Promise<void>;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onOpenStage: (stage: number) => void;
  onCollapse: () => void;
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

const EXEC_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function BusinessTab({
  project,
  onProjectUpdated,
  onProjectImported,
  onToast,
  onOpenStage,
}: {
  project: Project | null;
  onProjectUpdated: (project: Project) => void;
  onProjectImported: (project: Project) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onOpenStage: (stage: number) => void;
}) {
  const importInputRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(project?.name || "");
  const [description, setDescription] = useState(project?.description || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tables, setTables] = useState<EvalTable[]>([]);
  const [specs, setSpecs] = useState<EvalSpec[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [reports, setReports] = useState<EvalReport[]>([]);
  const [loading, setLoading] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importPreview, setImportPreview] = useState<ProjectImportPreview | null>(null);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importName, setImportName] = useState("");

  useEffect(() => {
    if (!project) return;
    setName(project.name);
    setDescription(project.description);
    setError(null);
  }, [project?.id, project?.updated_at]);

  const loadLists = useCallback(async () => {
    if (!project) return;
    setLoading(true);
    try {
      const [t, s, e, r] = await Promise.all([
        api.evalTables(project.id),
        api.evalSpecs(project.id),
        api.executions(project.id),
        api.evalReports(project.id),
      ]);
      setTables(t);
      setSpecs(s);
      setExecutions(e);
      setReports(r);
    } catch {
      // 列表加载失败不打断项目配置
    } finally {
      setLoading(false);
    }
  }, [project?.id]);

  useEffect(() => {
    void loadLists();
  }, [loadLists]);

  if (!project) {
    return (
      <div className="panel-scroll">
        <div className="panel-placeholder">请选择一个项目</div>
      </div>
    );
  }

  const exportProject = async () => {
    if (!project) return;
    setExportBusy(true);
    try {
      const preview = await api.projectExportPreview(project.id);
      if (!preview.can_export) {
        onToast("error", preview.blockers[0] || "当前无法导出");
        return;
      }
      const { blob, filename } = await api.exportProjectArchive(project.id, project.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      preview.warnings.forEach((w) => onToast("info", w));
      onToast("success", `已下载评测域归档（${preview.file_count} 个文件，约 ${formatBytes(preview.estimated_bytes)}）`);
    } catch (err: any) {
      onToast("error", err?.message || "导出失败");
    } finally {
      setExportBusy(false);
    }
  };

  const handleImportFile = async (file: File | null) => {
    if (!file) return;
    setImportBusy(true);
    setImportPreview(null);
    try {
      const preview = await api.previewProjectImport(file);
      setImportFile(file);
      setImportPreview(preview);
      setImportName(preview.suggested_name);
    } catch (err: any) {
      onToast("error", err?.message || "无法解析归档");
      setImportFile(null);
    } finally {
      setImportBusy(false);
    }
  };

  const confirmImport = async () => {
    if (!importFile || !importPreview) return;
    setImportBusy(true);
    try {
      const result = await api.importProjectArchive(importFile, importName);
      onProjectImported(result.project);
      result.warnings.forEach((w) => onToast("info", w));
      onToast("success", `已导入项目「${result.name}」`);
      setImportPreview(null);
      setImportFile(null);
    } catch (err: any) {
      onToast("error", err?.message || "导入失败");
    } finally {
      setImportBusy(false);
    }
  };

  const saveProject = async () => {
    setError(null);
    if (!name.trim()) {
      setError("项目名称不能为空");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateProject(project.id, { name: name.trim(), description });
      onProjectUpdated(updated);
      onToast("success", "项目信息已保存");
    } catch (err: any) {
      setError(err?.message || "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const wf = project.workflow || {};
  const currentTable = tables.find((t) => t.id === wf.evalTableId) || null;
  const currentSpec = specs.find((s) => s.id === wf.specId) || null;
  const currentExecution = executions.find((e) => e.id === wf.executionId) || null;
  const currentReport = reports.find((r) => r.id === wf.reportId) || null;

  const stageRows: { stage: number; title: string; count: number | null; icon: JSX.Element; sub: string; done: boolean }[] = [
    {
      stage: 1,
      title: "评测数据",
      count: tables.length,
      icon: <Database size={15} />,
      sub: currentTable ? `当前：${currentTable.name} · ${currentTable.row_count} 行` : "尚未选定评测表",
      done: !!currentTable && currentTable.status === "ready",
    },
    {
      stage: 2,
      title: "评测配置",
      count: specs.length,
      icon: <Layers size={15} />,
      sub: currentSpec ? `当前：${currentSpec.name} · v${currentSpec.version} · ${currentSpec.annotation_columns.length} 个标注列` : "尚未选定规范",
      done: !!currentSpec,
    },
    {
      stage: 3,
      title: "评测执行",
      count: executions.length,
      icon: <FlaskConical size={15} />,
      sub: currentExecution
        ? `当前：${currentExecution.name} · ${currentExecution.processed}/${currentExecution.total} · ${EXEC_STATUS_LABELS[currentExecution.status] || currentExecution.status}`
        : "尚未发起执行",
      done: !!currentExecution && currentExecution.status === "succeeded",
    },
    {
      stage: 4,
      title: "评测抽检",
      count: null,
      icon: <ClipboardCheck size={15} />,
      sub: "可选：随机抽样人工判定正确率",
      done: false,
    },
    {
      stage: 5,
      title: "评测报告",
      count: reports.length,
      icon: <FileText size={15} />,
      sub: currentReport ? `当前：${currentReport.title} · ${fmtShortDate(currentReport.created_at)}` : "尚未生成报告",
      done: !!currentReport,
    },
  ];

  return (
    <div className="panel-scroll">
      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">项目信息</div>
            <div className="section-desc">项目代表一类算法评测任务，承载五阶段工作流：评测数据 → 评测配置 → 评测执行 → 评测抽检 → 评测报告。</div>
          </div>
        </div>
        <div className="form-stack">
          <label className="field">
            <span className="field-label">项目名称</span>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span className="field-label">描述</span>
            <textarea className="textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="form-actions">
            <button className="btn btn-primary btn-sm" onClick={() => void saveProject()} disabled={saving}>
              {saving ? <Spinner size={13} /> : <Save size={14} />}
              保存
            </button>
          </div>
        </div>
      </section>

      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">评测域归档</div>
            <div className="section-desc">导出或导入项目的评测数据、规范、执行宽表/过程与报告（不含 Agent 对话会话）。运行中执行或未就绪评测表时无法导出。</div>
          </div>
        </div>
        <div className="form-actions" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
          <button type="button" className="btn btn-secondary btn-sm" disabled={exportBusy} onClick={() => void exportProject()}>
            {exportBusy ? <Spinner size={13} /> : <Download size={14} />}
            导出项目
          </button>
          <button type="button" className="btn btn-secondary btn-sm" disabled={importBusy} onClick={() => importInputRef.current?.click()}>
            {importBusy && !importPreview ? <Spinner size={13} /> : <Upload size={14} />}
            选择归档导入
          </button>
          <input
            ref={importInputRef}
            type="file"
            accept=".zip,.aecproj,.aecproj.zip,application/zip"
            style={{ display: "none" }}
            onChange={(e) => {
              const file = e.target.files?.[0] || null;
              e.target.value = "";
              void handleImportFile(file);
            }}
          />
        </div>
        {importPreview && (
          <div className="form-stack" style={{ marginTop: "0.75rem" }}>
            <InfoBox>
              来源「{importPreview.source_name}」· 评测表 {importPreview.counts.eval_tables} · 规范 {importPreview.counts.eval_specs} · 执行{" "}
              {importPreview.counts.executions} · 报告 {importPreview.counts.eval_reports}
            </InfoBox>
            <label className="field">
              <span className="field-label">导入后的项目名称</span>
              <input className="input" value={importName} onChange={(e) => setImportName(e.target.value)} />
            </label>
            <div className="form-actions">
              <button type="button" className="btn btn-primary btn-sm" disabled={importBusy || !importName.trim()} onClick={() => void confirmImport()}>
                {importBusy ? <Spinner size={13} /> : <Upload size={14} />}
                确认导入
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={importBusy}
                onClick={() => {
                  setImportPreview(null);
                  setImportFile(null);
                }}
              >
                取消
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="panel-section">
        <div className="section-head">
          <div>
            <div className="section-title">工作流概览</div>
            <div className="section-desc">各阶段的记录数与当前选用；创建与修改在中间的工作流面板进行。</div>
          </div>
          <button className="icon-btn" title="刷新概览" onClick={() => void loadLists()} disabled={loading}>
            {loading ? <Spinner size={14} /> : <RefreshCw size={15} />}
          </button>
        </div>
        <div className="stage-summary">
          {stageRows.map((row) => (
            <button key={row.stage} type="button" className="stage-summary-row" onClick={() => onOpenStage(row.stage)} title={`前往阶段 ${row.stage} ${row.title}`}>
              <span className="stage-summary-icon">{row.icon}</span>
              <span className="stage-summary-body">
                <span className="stage-summary-title">
                  {row.stage} · {row.title}
                  {row.count !== null && <span className="section-count">{row.count}</span>}
                  {row.stage === 4 && <span className="mini-tag">可选</span>}
                </span>
                <span className="stage-summary-sub">{row.sub}</span>
              </span>
              {row.done ? <CheckCircle2 size={15} className="stage-summary-check" /> : <ChevronRight size={14} className="stage-summary-go" />}
            </button>
          ))}
        </div>
      </section>

      {project && <PipelinePanel project={project} onToast={onToast} onOpenStage={onOpenStage} onProjectUpdated={onProjectUpdated} />}

      <div className="panel-foot-note">
        <Info size={13} />
        <span>评测引擎在本地运行，数据与报告保存在项目 workspace 目录。</span>
      </div>
    </div>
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
        <button className="right-collapse" onClick={props.onCollapse} title="收起右侧配置" aria-label="收起右侧配置">
          <PanelRightClose size={16} />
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
          onProjectUpdated={props.onProjectUpdated}
          onProjectImported={props.onProjectImported}
          onToast={props.onToast}
          onOpenStage={props.onOpenStage}
        />
      )}
    </aside>
  );
}