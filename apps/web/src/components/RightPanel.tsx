import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Bot,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Database,
  FileText,
  FlaskConical,
  Info,
  Layers,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import type { AgentHealth, AgentProfile, EvalReport, EvalSpec, EvalTable, Execution, Project, SessionInfo } from "../types";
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
  onSetMode: (modeId: string) => Promise<void>;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onOpenStage: (stage: number) => void;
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

function BusinessTab({
  project,
  onProjectUpdated,
  onToast,
  onOpenStage,
}: {
  project: Project | null;
  onProjectUpdated: (project: Project) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onOpenStage: (stage: number) => void;
}) {
  const [name, setName] = useState(project?.name || "");
  const [description, setDescription] = useState(project?.description || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tables, setTables] = useState<EvalTable[]>([]);
  const [specs, setSpecs] = useState<EvalSpec[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [reports, setReports] = useState<EvalReport[]>([]);
  const [loading, setLoading] = useState(false);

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

  const sections: { stage: number; title: string; count: number; icon: JSX.Element; items: { id: string; title: string; sub: string }[] }[] = [
    {
      stage: 1,
      title: "评测表",
      count: tables.length,
      icon: <Database size={16} />,
      items: tables.map((t) => ({ id: t.id, title: t.name, sub: `${t.row_count} 行 · ${t.status === "ready" ? "就绪" : t.status === "pending" ? "准备中" : "失败"}` })),
    },
    {
      stage: 2,
      title: "标注规范",
      count: specs.length,
      icon: <Layers size={16} />,
      items: specs.map((s) => ({ id: s.id, title: s.name, sub: `v${s.version} · ${s.dimensions.length} 个维度 · ${s.annotation_columns.length} 个标注列` })),
    },
    {
      stage: 3,
      title: "评测执行",
      count: executions.length,
      icon: <FlaskConical size={16} />,
      items: executions.map((e) => ({ id: e.id, title: e.name, sub: `${e.processed}/${e.total} · ${EXEC_STATUS_LABELS[e.status] || e.status} · ${fmtShortDate(e.created_at)}` })),
    },
    {
      stage: 4,
      title: "评测抽检",
      count: executions.filter((e) => ["succeeded", "cancelled", "failed"].includes(e.status)).length,
      icon: <ClipboardCheck size={16} />,
      items: executions
        .filter((e) => ["succeeded", "cancelled", "failed"].includes(e.status))
        .map((e) => ({ id: e.id, title: e.name, sub: `人工抽检 · ${EXEC_STATUS_LABELS[e.status] || e.status}` })),
    },
    {
      stage: 5,
      title: "评测报告",
      count: reports.length,
      icon: <FileText size={16} />,
      items: reports.map((r) => ({ id: r.id, title: r.title, sub: fmtShortDate(r.created_at) })),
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

      {sections.map((section) => (
        <section key={section.stage} className="panel-section">
          <div className="section-head">
            <div>
              <div className="section-title">
                {section.title} <span className="section-count">{section.count}</span>
              </div>
            </div>
            <div className="section-actions">
              {section.stage === 1 && (
                <button className="icon-btn" title="刷新列表" onClick={() => void loadLists()} disabled={loading}>
                  {loading ? <Spinner size={14} /> : <RefreshCw size={15} />}
                </button>
              )}
              <button className="mini-btn" onClick={() => onOpenStage(section.stage)} title={`前往阶段 ${section.stage}`}>
                前往 <ChevronRight size={13} />
              </button>
            </div>
          </div>
          {section.items.length === 0 ? (
            <div className="field-hint standalone">暂无记录，在引导工作流阶段 {section.stage} 创建。</div>
          ) : (
            <div className="list-cards">
              {section.items.slice(0, 6).map((item) => (
                <button key={item.id} className="list-card list-card-main" onClick={() => onOpenStage(section.stage)}>
                  <div className="list-card-icon">{section.icon}</div>
                  <div className="list-card-body">
                    <div className="list-card-title">{item.title}</div>
                    <div className="list-card-sub">{item.sub}</div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      ))}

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
          onToast={props.onToast}
          onOpenStage={props.onOpenStage}
        />
      )}
    </aside>
  );
}