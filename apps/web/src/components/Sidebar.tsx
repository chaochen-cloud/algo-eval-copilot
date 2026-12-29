import { useMemo, useState } from "react";
import {
  FlaskConical,
  Layers,
  MessageSquareText,
  PanelLeftClose,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Workflow,
} from "lucide-react";
import type { Project, SessionInfo } from "../types";
import { groupSessionsByDate, sessionTime } from "../format";
import { LogoMark, Spinner, StatusDot } from "./ui";

interface Props {
  projects: Project[];
  project: Project | null;
  onSelectProject: (id: string) => void;
  sessions: SessionInfo[];
  currentSessionId: string | null;
  onSelectSession: (id: string) => void;
  onNewSession: () => void;
  onNewProject: () => void;
  onDeleteProject: () => void;
  onSeedDemo: () => void;
  seedingDemo: boolean;
  onSeedLLMJudgeDemo: () => void;
  preparingLLMJudge: boolean;
  onSeedCombinationDemo: () => void;
  preparingCombination: boolean;
  onSeedWorkflowDemo: () => void;
  preparingWorkflow: boolean;
  onToggleLeft: () => void;
}

export default function Sidebar({
  projects,
  project,
  onSelectProject,
  sessions,
  currentSessionId,
  onSelectSession,
  onNewSession,
  onNewProject,
  onDeleteProject,
  onSeedDemo,
  seedingDemo,
  onSeedLLMJudgeDemo,
  preparingLLMJudge,
  onSeedCombinationDemo,
  preparingCombination,
  onSeedWorkflowDemo,
  preparingWorkflow,
  onToggleLeft,
}: Props) {
  const [query, setQuery] = useState("");
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) =>
        s.title.toLowerCase().includes(q) ||
        (s.last_message || "").toLowerCase().includes(q) ||
        (s.agent_name || "").toLowerCase().includes(q),
    );
  }, [sessions, query]);
  const groups = useMemo(() => groupSessionsByDate(filtered), [filtered]);

  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <div className="brand-lockup">
          <LogoMark size={36} />
          <div className="brand-text">
            <div className="brand-name">
              AlgoEval <span>Copilot</span>
            </div>
            <div className="brand-sub">算法效果评测工作台</div>
          </div>
        </div>
        <button className="sidebar-icon-btn" onClick={onToggleLeft} title="收起侧栏" aria-label="收起侧栏">
          <PanelLeftClose size={17} />
        </button>
      </div>

      <div className="sidebar-project">
        <div className="sidebar-project-head">
          <div className="sidebar-label">当前项目</div>
          <div className="sidebar-project-actions">
            <button
              className="project-add-btn project-delete-btn"
              onClick={onDeleteProject}
              title="删除当前项目"
              aria-label="删除当前项目"
              disabled={!project || seedingDemo || preparingLLMJudge || preparingCombination || preparingWorkflow}
            >
              <Trash2 size={14} />
            </button>
            <button className="project-add-btn" onClick={onNewProject} title="新建项目" aria-label="新建项目">
              <Plus size={14} />
            </button>
          </div>
        </div>
        <div className="project-select-wrap">
          <FlaskConical size={15} />
          <select
            value={project?.id || ""}
            onChange={(e) => onSelectProject(e.target.value)}
            aria-label="选择项目"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}{projects.filter((other) => other.name === p.name).length > 1 ? ` · ${p.id.slice(-6)}` : ""}
              </option>
            ))}
          </select>
        </div>
      </div>

      <button className="new-session-btn" onClick={onNewSession}>
        <Plus size={17} strokeWidth={2.4} />
        新建会话
      </button>

      <div className="sidebar-search">
        <Search size={15} />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索历史会话"
          aria-label="搜索历史会话"
        />
      </div>

      <div className="session-list">
        {groups.length === 0 ? (
          <div className="session-empty">
            <MessageSquareText size={22} />
            <p>{query ? "没有匹配的会话" : "还没有会话记录"}</p>
            {!query && <span>点击「新建会话」，选择 Agent 开始评测</span>}
          </div>
        ) : (
          groups.map((group) => (
            <div key={group.label} className="session-group">
              <div className="session-group-label">{group.label}</div>
              {group.items.map((s) => {
                const active = s.id === currentSessionId;
                return (
                  <button
                    key={s.id}
                    className={`session-item ${active ? "active" : ""}`}
                    onClick={() => onSelectSession(s.id)}
                  >
                    <div className="session-item-top">
                      <span className="session-title">{s.title}</span>
                      <span className="session-time">{sessionTime(s.updated_at)}</span>
                    </div>
                    <div className="session-item-bottom">
                      <StatusDot status={s.status} />
                      <span className="session-preview">
                        {s.status === "running"
                          ? "Agent 正在执行…"
                          : s.status === "waiting_permission"
                            ? "等待你的审批"
                            : s.last_message || "暂无消息"}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          ))
        )}
      </div>

      <div className="sidebar-footer">
        <button className="demo-btn" onClick={onSeedDemo} disabled={seedingDemo || preparingLLMJudge || preparingCombination || preparingWorkflow}>
          {seedingDemo ? <Spinner size={14} /> : <Sparkles size={14} />}
          {seedingDemo ? "正在生成示例…" : "载入示例评测项目"}
        </button>
        <button
          className="demo-btn"
          onClick={onSeedLLMJudgeDemo}
          disabled={preparingLLMJudge || seedingDemo || preparingCombination || preparingWorkflow}
          title="仅准备示例数据与评分规则，不调用模型"
        >
          {preparingLLMJudge ? <Spinner size={14} /> : <FlaskConical size={14} />}
          {preparingLLMJudge ? "正在准备 Judge 示例…" : "载入 LLM Judge 示例"}
        </button>
        <button
          className="demo-btn"
          onClick={onSeedCombinationDemo}
          disabled={preparingCombination || seedingDemo || preparingLLMJudge || preparingWorkflow}
          title="混合有/无参考值数据，预置参考比对与人工复核，不调用模型"
        >
          {preparingCombination ? <Spinner size={14} /> : <Layers size={14} />}
          {preparingCombination ? "正在准备组合示例…" : "载入组合评估示例"}
        </button>
        <button
          className="demo-btn"
          onClick={onSeedWorkflowDemo}
          disabled={preparingWorkflow || seedingDemo || preparingLLMJudge || preparingCombination}
          title="结构化 RFQ 全流程示例：四阶段已完成、配置预填、无 stale，generate/judge/人工均为模拟"
        >
          {preparingWorkflow ? <Spinner size={14} /> : <Workflow size={14} />}
          {preparingWorkflow ? "正在准备全流程示例…" : "载入全流程示例"}
        </button>
        <div className="sidebar-foot-note">
          <span className="local-dot" />
          本地运行 · ACP 原生接入
        </div>
      </div>
    </aside>
  );
}
