import { useEffect, useRef, useState } from "react";
import { Bot, CheckCircle2, Info, Plus, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { AgentDiscovery, AgentHealth, AgentProfile, Project, SessionInfo } from "../types";
import { ErrorBox, Modal, Spinner } from "./ui";

interface AgentChoice {
  id: string;
  profileId: string | null;
  name: string;
  description: string;
  kind: string;
  command: string;
  args: string[];
  env: Record<string, string>;
  health?: AgentHealth;
}

export default function NewSessionModal({
  projects, initialProjectId, agents, initialAgentId, onAgentsChange, onClose, onCreated,
}: {
  projects: Project[];
  initialProjectId: string;
  agents: AgentProfile[];
  initialAgentId: string;
  onAgentsChange: (agents: AgentProfile[]) => void;
  onClose: () => void;
  onCreated: (session: SessionInfo) => void;
}) {
  const [projectId, setProjectId] = useState(initialProjectId || projects[0]?.id || "");
  const [agentId, setAgentId] = useState(initialAgentId || agents[0]?.id || "");
  const [title, setTitle] = useState("");
  const [trustWorkspace, setTrustWorkspace] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [discovery, setDiscovery] = useState<AgentDiscovery | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [discoveryError, setDiscoveryError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [customName, setCustomName] = useState("");
  const [customDescription, setCustomDescription] = useState("");
  const [customCommand, setCustomCommand] = useState("");
  const [customArgs, setCustomArgs] = useState("[]");
  const [customEnv, setCustomEnv] = useState("{}");
  const mounted = useRef(true);
  const discoverySeq = useRef(0);
  const changeAgents = useRef(onAgentsChange);
  changeAgents.current = onAgentsChange;
  const project = projects.find((p) => p.id === projectId);
  const busy = submitting || saving;
  const choices: AgentChoice[] = [
    ...agents.map((profile) => ({ ...profile, profileId: profile.id, health: discovery?.profiles.find((item) => item.agent.id === profile.id)?.health })),
    ...(discovery?.candidates || []).filter((candidate) => candidate.health.ok && !candidate.profile_id).map((candidate) => ({ ...candidate, id: `candidate:${candidate.id}`, profileId: null })),
  ];
  const agent = choices.find((choice) => choice.id === agentId);

  const refresh = async () => {
    const seq = ++discoverySeq.current;
    setDiscovering(true);
    setDiscoveryError(null);
    try {
      const result = await api.discoverAgents();
      if (!mounted.current || seq !== discoverySeq.current) return;
      setDiscovery(result);
      changeAgents.current(result.profiles.map((item) => item.agent));
    } catch (err: any) {
      if (mounted.current && seq === discoverySeq.current) {
        setDiscovery(null);
        setDiscoveryError(err?.message || "发现失败，请重新发现或检查后端是否已更新");
      }
    } finally {
      if (mounted.current && seq === discoverySeq.current) setDiscovering(false);
    }
  };

  useEffect(() => {
    mounted.current = true;
    void refresh();
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => { setTrustWorkspace(false); }, [agentId]);

  const saveCustom = async () => {
    setError(null);
    if (!customName.trim() || !customCommand.trim()) {
      setError("请填写自定义入口名称和启动命令");
      return;
    }
    let args: string[];
    let env: Record<string, string>;
    try {
      args = JSON.parse(customArgs || "[]");
      if (!Array.isArray(args) || args.some((value) => typeof value !== "string")) throw new Error("启动参数必须是 JSON 字符串数组");
      env = JSON.parse(customEnv || "{}");
      if (!env || typeof env !== "object" || Array.isArray(env) || Object.values(env).some((value) => typeof value !== "string")) throw new Error("环境配置必须是字符串值的 JSON 对象");
    } catch (err: any) {
      setError(err?.message || "自定义配置 JSON 无效");
      return;
    }
    setSaving(true);
    try {
      const saved = await api.createAgent({ name: customName.trim(), description: customDescription.trim(), command: customCommand.trim(), args, env });
      if (!mounted.current) return;
      changeAgents.current([...agents.filter((profile) => profile.id !== saved.id), saved]);
      setAgentId(saved.id);
      setAdding(false);
      await refresh();
    } catch (err: any) {
      if (mounted.current) setError(err?.message || "保存自定义入口失败");
    } finally {
      if (mounted.current) setSaving(false);
    }
  };

  const submit = async () => {
    if (!projectId || !agent?.health?.ok || discoveryError || discovering) {
      setError("请选择已找到启动入口的 Agent；发现结果不代表协议或登录已验证");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      let profileId = agent.profileId;
      if (!profileId) {
        const saved = await api.createAgent({ name: agent.name, description: agent.description, kind: agent.kind === "qoder" ? "qoder" : "acp", command: agent.command, args: agent.args, env: agent.env });
        if (!mounted.current) return;
        profileId = saved.id;
        changeAgents.current([...agents.filter((profile) => profile.id !== saved.id), saved]);
        setAgentId(saved.id);
      }
      const session = await api.createSession({ project_id: projectId, agent_profile_id: profileId, title: title.trim() || undefined, trust_workspace: !!agent.health?.supports_workspace_trust && trustWorkspace });
      if (mounted.current) onCreated(session);
    } catch (err: any) {
      if (mounted.current) setError(err?.message || "创建会话失败");
    } finally {
      if (mounted.current) setSubmitting(false);
    }
  };

  return (
    <Modal title="新建评测会话" ariaLabel="新建评测会话" subtitle="先发现并选择本地入口，点击创建后才启动 Agent；会话保存配置快照。" onClose={onClose} size="md">
      <div className="form-stack">
        <label className="field">
          <span className="field-label">评测项目</span>
          <select className="select" value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={busy}>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {project && <span className="field-hint">任务类型：{project.task_type} · 已有 {project.counts?.datasets ?? 0} 个数据集、{project.counts?.runs ?? 0} 次运行</span>}
        </label>

        <div className="field">
          <div className="agent-discovery-head">
            <span className="field-label">发现与选择 Agent</span>
            <div className="agent-discovery-actions">
              <button className="btn btn-ghost" onClick={() => void refresh()} disabled={busy || discovering}>{discovering ? <Spinner size={14} /> : <RefreshCw size={14} />}重新发现</button>
              <button className="btn btn-ghost" onClick={() => { setAdding((value) => !value); setError(null); }} disabled={busy || discovering}><Plus size={14} />{adding ? "收起自定义配置" : "添加自定义入口"}</button>
            </div>
          </div>
          <span className="field-hint">只检查后端所在机器的命令和脚本路径，不执行程序、登录、安装软件或调用模型；云端部署时发现的是服务器入口。</span>
          {discovering && <div className="loading-row"><Spinner size={14} />正在检查入口路径…</div>}
          {discoveryError && <ErrorBox>发现失败：{discoveryError}。请重新发现或确认后端已更新。</ErrorBox>}
          {!discovering && discovery && <span className="field-hint">已找到 {choices.filter((choice) => choice.health?.ok).length} 个入口；ACP 兼容性与登录状态尚未验证。</span>}
          <div className="agent-radios">
            {choices.map((choice) => (
              <button key={choice.id} type="button" className={`agent-radio ${choice.id === agentId ? "active" : ""}`} onClick={() => setAgentId(choice.id)} disabled={busy || discovering || !choice.health?.ok} aria-pressed={choice.id === agentId}>
                <div className="agent-radio-icon"><Bot size={18} /></div>
                <div className="agent-radio-body">
                  <div className="agent-radio-name">{choice.name}<span className="mini-tag">{choice.profileId ? "已保存" : "新发现"}</span>{choice.id === agentId && <CheckCircle2 size={15} />}</div>
                  <div className="agent-radio-desc">{choice.description}</div>
                  <div className="agent-entry-command">{choice.health?.resolved_command || choice.command} {JSON.stringify(choice.args)}</div>
                  <div className={`agent-health ${choice.health?.ok ? "level-ok" : "level-error"}`}>{choice.health?.message || "等待入口检查"}</div>
                </div>
              </button>
            ))}
          </div>
          {!discovering && discovery && !choices.some((choice) => choice.health?.ok) && <ErrorBox>未找到可用启动路径；请先安装 ACP Agent 或添加自定义入口。平台不会自动安装程序。</ErrorBox>}
        </div>

        {agent?.health?.supports_workspace_trust && !adding && <section className="workspace-trust-box" aria-label="Cursor 工作区信任">
          <label className="check-row"><input type="checkbox" checked={trustWorkspace} onChange={(e) => setTrustWorkspace(e.target.checked)} disabled={busy || discovering} /><span><strong>信任本次会话工作区</strong><span>仅授权为本次会话创建的本地目录，创建后可查看具体路径；不影响其他新会话。</span></span></label>
          <span className="field-hint">明确勾选后，点击「创建并连接」才为 Cursor 传入 --trust；不添加 --yolo、不更改工具审批。Cursor 可能记录该目录的信任，工作区不是操作系统沙箱。</span>
        </section>}

        {adding && <section className="agent-custom-form" aria-label="自定义 ACP 入口">
          <h3 className="help-section-title">自定义 ACP 入口</h3>
          <div className="form-grid two">
            <label className="field"><span className="field-label">入口名称</span><input className="input" value={customName} maxLength={120} onChange={(e) => setCustomName(e.target.value)} disabled={busy} placeholder="例如：我的 ACP Agent" /></label>
            <label className="field"><span className="field-label">启动命令</span><input className="input mono-input" value={customCommand} maxLength={200} onChange={(e) => setCustomCommand(e.target.value)} disabled={busy} placeholder="可执行文件名称或绝对路径" /></label>
          </div>
          <label className="field"><span className="field-label">说明（可选）</span><input className="input" value={customDescription} onChange={(e) => setCustomDescription(e.target.value)} disabled={busy} /></label>
          <label className="field"><span className="field-label">启动参数（JSON 字符串数组）</span><textarea className="textarea mono-input" rows={2} value={customArgs} onChange={(e) => setCustomArgs(e.target.value)} disabled={busy} placeholder='["--acp"]' /></label>
          <label className="field"><span className="field-label">环境配置（可选 JSON 对象）</span><textarea className="textarea mono-input" rows={2} value={customEnv} onChange={(e) => setCustomEnv(e.target.value)} disabled={busy} placeholder='{"GEMINI_API_KEY":"${GEMINI_API_KEY}"}' /><span className="field-hint">默认继承基础环境；其他密钥使用 $&#123;VARIABLE&#125; 引用，勿保存明文密钥；缺失的引用在连接时提示。</span></label>
          <span className="field-hint">保存只写入入口配置，不启动会话。仅添加你信任的可执行文件；参数独立传递，入口不是操作系统沙箱。</span>
          <div className="modal-actions"><button className="btn btn-ghost" onClick={() => { setAdding(false); setError(null); }} disabled={busy}>取消添加</button><button className="btn btn-primary" onClick={() => void saveCustom()} disabled={busy || discovering}>{saving ? <Spinner size={14} /> : <Plus size={14} />}保存入口</button></div>
        </section>}

        <label className="field"><span className="field-label">会话标题（可选）</span><input className="input" value={title} placeholder="例如：候选 v2.0 效果对比" maxLength={120} onChange={(e) => setTitle(e.target.value)} disabled={busy} onKeyDown={(e) => e.key === "Enter" && !busy && !adding && void submit()} /></label>
        <div className="alert-box alert-info"><Info size={15} /><div>只有点击「创建并连接」才启动所选 Agent 并验证 ACP；若 Agent 明确要求认证才触发登录。新发现的入口此时保存，后续会话可复用；不会自动发送对话提示。</div></div>
        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="modal-actions"><button className="btn btn-ghost" onClick={onClose} disabled={busy}>取消</button><button className="btn btn-primary" onClick={() => void submit()} disabled={busy || discovering || adding || !!discoveryError || !agent?.health?.ok || !projectId}>{submitting ? <Spinner size={15} /> : <Plus size={16} />}{submitting ? "正在连接 Agent…" : "创建并连接"}</button></div>
      </div>
    </Modal>
  );
}
