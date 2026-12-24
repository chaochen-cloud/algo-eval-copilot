import { useState } from "react";
import { Bot, CheckCircle2, Info, Plus } from "lucide-react";
import { api } from "../api";
import type { AgentProfile, Project, SessionInfo } from "../types";
import { ErrorBox, Modal, Spinner } from "./ui";

export default function NewSessionModal({
  projects,
  initialProjectId,
  agents,
  initialAgentId,
  onClose,
  onCreated,
}: {
  projects: Project[];
  initialProjectId: string;
  agents: AgentProfile[];
  initialAgentId: string;
  onClose: () => void;
  onCreated: (session: SessionInfo) => void;
}) {
  const [projectId, setProjectId] = useState(initialProjectId || projects[0]?.id || "");
  const [agentId, setAgentId] = useState(initialAgentId || agents[0]?.id || "");
  const [title, setTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const project = projects.find((p) => p.id === projectId);
  const agent = agents.find((a) => a.id === agentId);

  const submit = async () => {
    if (!projectId || !agentId) {
      setError("请选择项目和 Agent");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const session = await api.createSession({
        project_id: projectId,
        agent_profile_id: agentId,
        title: title.trim() || undefined,
      });
      onCreated(session);
    } catch (err: any) {
      setError(err?.message || "创建会话失败");
      setSubmitting(false);
    }
  };

  return (
    <Modal
      title="新建评测会话"
      subtitle="会话会为当前项目与 Agent 配置生成快照，后续修改不会影响已有会话。"
      onClose={onClose}
      size="md"
    >
      <div className="form-stack">
        <label className="field">
          <span className="field-label">评测项目</span>
          <select className="select" value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={submitting}>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          {project && (
            <span className="field-hint">
              任务类型：{project.task_type} · 已有 {project.counts?.datasets ?? 0} 个数据集、{project.counts?.runs ?? 0} 次运行
            </span>
          )}
        </label>

        <div className="field">
          <span className="field-label">选择 Agent</span>
          <div className="agent-radios">
            {agents.map((a) => {
              const active = a.id === agentId;
              return (
                <button
                  key={a.id}
                  type="button"
                  className={`agent-radio ${active ? "active" : ""}`}
                  onClick={() => setAgentId(a.id)}
                  disabled={submitting}
                >
                  <div className="agent-radio-icon">
                    <Bot size={18} />
                  </div>
                  <div className="agent-radio-body">
                    <div className="agent-radio-name">
                      {a.name}
                      {active && <CheckCircle2 size={15} />}
                    </div>
                    <div className="agent-radio-desc">{a.description}</div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <label className="field">
          <span className="field-label">会话标题（可选）</span>
          <input
            className="input"
            value={title}
            placeholder="例如：候选 v2.0 效果对比"
            maxLength={120}
            onChange={(e) => setTitle(e.target.value)}
            disabled={submitting}
            onKeyDown={(e) => e.key === "Enter" && !submitting && void submit()}
          />
        </label>

        {agent?.kind === "qoder" && (
          <div className="alert-box alert-info">
            <Info size={15} />
            <div>
              Qoder CLI 通过原生 ACP 启动。若会话尚未认证，首连会自动执行 <code>qodercli-login</code>，通常需要 8–12 秒，请稍候。
            </div>
          </div>
        )}
        {error && <ErrorBox>{error}</ErrorBox>}

        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={submitting || !agents.length || !projects.length}>
            {submitting ? <Spinner size={15} /> : <Plus size={16} />}
            {submitting ? (agent?.kind === "qoder" ? "正在启动并认证 Agent…" : "正在连接 Agent…") : "创建并连接"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
