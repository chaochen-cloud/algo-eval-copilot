import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Bot,
  Check,
  FlaskConical,
  GitCompareArrows,
  HelpCircle,
  Info,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  Plus,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import type { AgentProfile, Project, SessionEvent, SessionInfo } from "../types";
import { primaryMetricName, sessionStatusLabel } from "../format";
import Timeline, { buildTimeline } from "./Timeline";
import { LogoMark, Spinner, StatusPill } from "./ui";

interface Props {
  session: SessionInfo | null;
  project: Project | null;
  agents: AgentProfile[];
  events: SessionEvent[];
  eventsLoading: boolean;
  streamState: "connecting" | "live" | "reconnecting";
  leftOpen: boolean;
  rightOpen: boolean;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  onSendMessage: (text: string) => Promise<boolean>;
  onTrustWorkspace: (sessionId: string, workspacePath: string) => Promise<boolean>;
  onCancel: () => void;
  onResolvePermission: (requestId: string, decision: "allow_once" | "allow_always" | "reject") => Promise<void>;
  resolvingPermissionId: string | null;
  onOpenRun: (runId: string, opts?: { tab?: "overview" | "samples" | "compare" | "report" }) => void;
  onOpenReport: (payload: { runId: string; reportId: string; baselineId?: string | null }) => void;
  onRenameSession: (title: string) => Promise<void>;
  onNewSession: () => void;
  onOpenHelp: () => void;
  onSeedDemo: () => void;
  seedingDemo: boolean;
  sessionCount: number;
  mainView: "chat" | "workflow";
  onMainViewChange: (view: "chat" | "workflow") => void;
  hasProject: boolean;
}

export default function ChatPanel({
  session,
  project,
  agents,
  events,
  eventsLoading,
  streamState,
  leftOpen,
  rightOpen,
  onToggleLeft,
  onToggleRight,
  onSendMessage,
  onTrustWorkspace,
  onCancel,
  onResolvePermission,
  resolvingPermissionId,
  onOpenRun,
  onOpenReport,
  onRenameSession,
  onNewSession,
  onOpenHelp,
  onSeedDemo,
  seedingDemo,
  sessionCount,
  mainView,
  onMainViewChange,
  hasProject,
}: Props) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [trustConfirmed, setTrustConfirmed] = useState(false);
  const [trusting, setTrusting] = useState(false);
  const trustRequest = useRef(0);
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");
  const [atBottom, setAtBottom] = useState(true);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const sessionId = session?.id ?? null;

  const items = useMemo(() => buildTimeline(events), [events]);
  const meaningfulItems = useMemo(() => items.filter((i) => i.kind !== "notice"), [items]);
  const noticeItems = useMemo(() => items.filter((i) => i.kind === "notice"), [items]);
  const status = session?.status || "idle";
  const busy = trusting || status === "running" || status === "waiting_permission" || status === "starting";
  const workspaceTrustRequired = status === "error" && !!session?.last_error?.toLowerCase().includes("workspace trust required");
  const showSuggestions = !eventsLoading && meaningfulItems.length === 0 && !!session;

  useEffect(() => {
    setText("");
    setEditingTitle(false);
    setAtBottom(true);
    setTrustConfirmed(false);
    setTrusting(false);
    trustRequest.current += 1;
    return () => { trustRequest.current += 1; };
  }, [sessionId]);

  useEffect(() => {
    if (!atBottom) return;
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [events.length, status, atBottom, sessionId]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  const confirmWorkspaceTrust = async () => {
    if (!session || !trustConfirmed || busy || sending) return;
    const seq = ++trustRequest.current;
    setTrusting(true);
    try {
      const ok = await onTrustWorkspace(session.id, session.workspace_path);
      if (seq === trustRequest.current && ok) setTrustConfirmed(false);
    } finally {
      if (seq === trustRequest.current) setTrusting(false);
    }
  };

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    setAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 120);
  };

  const jumpToBottom = () => {
    setAtBottom(true);
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };

  const send = async (override?: string) => {
    const value = (override ?? text).trim();
    if (!value || busy || sending || !session) return;
    setSending(true);
    try {
      const ok = await onSendMessage(value);
      if (ok) {
        setText("");
        setAtBottom(true);
        requestAnimationFrame(() => textareaRef.current?.focus());
      }
    } finally {
      setSending(false);
    }
  };

  const startEditTitle = () => {
    if (!session) return;
    setTitleDraft(session.title);
    setEditingTitle(true);
  };

  const commitTitle = async () => {
    if (!session) return;
    const next = titleDraft.trim();
    setEditingTitle(false);
    if (next && next !== session.title) {
      await onRenameSession(next);
    }
  };

  const suggestions = [
    "先查看当前项目的配置、数据集和最近评测记录",
    "对比最近两次评测运行，总结指标变化和原因",
    "基于最近一次候选运行生成一份对比报告",
  ];

  const helpButton = (
    <button className="help-guide-trigger" onClick={onOpenHelp} title="帮助导引" aria-label="帮助导引" aria-haspopup="dialog">
      <HelpCircle size={17} aria-hidden="true" />
      <span>帮助导引</span>
    </button>
  );

  const effectiveView = hasProject ? mainView : "chat";
  const viewSwitch = (
    <div className="segmented topbar-view-switch" role="tablist" aria-label="主视图切换">
      <button type="button" className={effectiveView === "chat" ? "active" : ""} onClick={() => onMainViewChange("chat")}>对话</button>
      <button type="button" className={effectiveView === "workflow" ? "active" : ""} disabled={!hasProject} onClick={() => onMainViewChange("workflow")} title={hasProject ? "项目级引导工作流" : "请先创建项目"}>引导工作流</button>
    </div>
  );

  if (!session) {
    return (
      <main className="chat-panel">
        <div className="chat-topbar minimal">
          <div className="topbar-left">
            {!leftOpen && (
              <button className="icon-btn" onClick={onToggleLeft} title="展开侧栏">
                <PanelLeftOpen size={18} />
              </button>
            )}
            <span className="topbar-crumb">工作台</span>
          </div>
          <div className="topbar-right">
            {viewSwitch}
            {helpButton}
            <button className="icon-btn" onClick={onToggleRight} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
              {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
            </button>
          </div>
        </div>
        <div className="chat-empty">
          <div className="empty-orbit orbit-one" />
          <div className="empty-orbit orbit-two" />
          <div className="empty-inner">
            <div className="empty-mark">
              <LogoMark size={54} />
            </div>
            <div className="empty-kicker">ALGORITHM EVALUATION WORKBENCH</div>
            <h1 className="empty-title">
              让每一次算法迭代，
              <br />
              都有据可依。
            </h1>
            <p className="empty-lead">
              选择业务配置，与本地 Agent 对话，由平台完成数据集对齐、指标计算、基线对比与报告导出。
              指标始终可复现，结论始终有出处。
            </p>
            <div className="empty-actions">
              <button className="btn btn-primary btn-lg" onClick={onNewSession}>
                <Plus size={17} />
                新建评测会话
              </button>
              <button className="btn btn-outline btn-lg" onClick={onSeedDemo} disabled={seedingDemo}>
                {seedingDemo ? <Spinner size={16} /> : <Sparkles size={16} />}
                {seedingDemo ? "正在生成示例…" : "载入示例评测项目"}
              </button>
            </div>
            <div className="empty-steps">
              <div className="empty-step">
                <div className="empty-step-icon">
                  <FlaskConical size={19} />
                </div>
                <div>
                  <div className="empty-step-title">配置业务与数据</div>
                  <div className="empty-step-text">在右侧设定任务类型、默认指标与分桶字段，上传 JSONL / CSV 数据集。</div>
                </div>
              </div>
              <div className="empty-step">
                <div className="empty-step-icon">
                  <Bot size={19} />
                </div>
                <div>
                  <div className="empty-step-title">与 Agent 对话编排</div>
                  <div className="empty-step-text">通过 ACP 连接 Qoder CLI 等本地 Agent，用自然语言发起评测与解读。</div>
                </div>
              </div>
              <div className="empty-step">
                <div className="empty-step-icon">
                  <GitCompareArrows size={19} />
                </div>
                <div>
                  <div className="empty-step-title">对比与报告</div>
                  <div className="empty-step-text">查看指标、分桶差异与样本胜负，一键导出可分享的 Markdown 报告包。</div>
                </div>
              </div>
            </div>
            <div className="empty-meta">
              当前项目：<strong>{project?.name || "—"}</strong>
              <span className="dot-sep">·</span>
              {agents.length} 个可用 Agent
              <span className="dot-sep">·</span>
              {sessionCount} 条历史会话
            </div>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="chat-panel">
      <header className="chat-topbar">
        <div className="topbar-left">
          {!leftOpen && (
            <button className="icon-btn" onClick={onToggleLeft} title="展开侧栏">
              <PanelLeftOpen size={18} />
            </button>
          )}
          <div className="session-heading">
            {editingTitle ? (
              <div className="title-edit">
                <input
                  autoFocus
                  className="title-input"
                  value={titleDraft}
                  maxLength={200}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onBlur={commitTitle}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") commitTitle();
                    if (e.key === "Escape") setEditingTitle(false);
                  }}
                />
                <button className="mini-icon-btn" onMouseDown={(e) => e.preventDefault()} onClick={commitTitle} title="保存标题">
                  <Check size={15} />
                </button>
                <button className="mini-icon-btn" onMouseDown={(e) => e.preventDefault()} onClick={() => setEditingTitle(false)} title="取消">
                  <X size={15} />
                </button>
              </div>
            ) : (
              <button className="session-title-btn" onDoubleClick={startEditTitle} onClick={startEditTitle} title="点击修改会话标题">
                <span>{session.title}</span>
                <Pencil size={13} />
              </button>
            )}
            <div className="session-meta">
              <span className="meta-chip">{session.project_name || project?.name || "项目"}</span>
              <span className="meta-chip">
                <Bot size={12} />
                {session.agent_name || "Agent"}
              </span>
              <StatusPill
                status={status}
                label={sessionStatusLabel(status)}
                pulse={status === "running" || status === "waiting_permission" || status === "starting"}
              />
              {streamState === "reconnecting" && <span className="stream-chip">事件流重连中…</span>}
            </div>
          </div>
        </div>
        <div className="topbar-right">
          {viewSwitch}
          {helpButton}
          <button className="icon-btn" onClick={onNewSession} title="新建会话">
            <Plus size={18} />
          </button>
          <button className="icon-btn" onClick={onToggleRight} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
            {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
          </button>
        </div>
      </header>

      <div className="timeline-wrap">
        <div className="timeline-scroll" ref={scrollRef} onScroll={handleScroll}>
          <div className="timeline-inner">
            {workspaceTrustRequired && <section className="workspace-trust-box" aria-label="Cursor 工作区信任">
              <strong>Cursor 尚未信任此会话工作区</strong>
              <span>请核对下面的目录；确认后仅重新连接，不会自动重发消息或更改工具审批。</span>
              <code className="workspace-trust-path">{session.workspace_path}</code>
              <label className="check-row"><input type="checkbox" checked={trustConfirmed} onChange={(e) => setTrustConfirmed(e.target.checked)} disabled={busy || sending} /><span>我信任以上会话工作区，并同意为本会话使用 --trust</span></label>
              <span className="field-hint">Cursor 可能记录该目录的信任；工作区不是操作系统沙箱。本操作不会添加 --yolo 或修改全局审批权限。</span>
              <div className="modal-actions"><button className="btn btn-ghost" onClick={() => setTrustConfirmed(false)} disabled={busy || sending || !trustConfirmed}>取消信任</button><button className="btn btn-primary" onClick={() => void confirmWorkspaceTrust()} disabled={busy || sending || !trustConfirmed}>{trusting ? <Spinner size={14} /> : null}{trusting ? "正在重新连接…" : "信任此工作区并重新连接"}</button></div>
            </section>}
            {session.config_snapshot.workspace_trust?.provider === "cursor" && !workspaceTrustRequired && <div className="notice-pill">本会话已确认工作区信任，工具审批保持不变。</div>}
            {session.status === "error" && session.last_error && items.length === 0 && !workspaceTrustRequired && (
              <div className="session-error-banner">
                <strong>Agent 启动失败</strong>
                <span>{session.last_error}</span>
              </div>
            )}
            {eventsLoading ? (
              <div className="timeline-loading">
                <Spinner size={18} />
                <span>正在加载会话记录…</span>
              </div>
            ) : showSuggestions ? (
              <div className="session-welcome">
                <div className="welcome-avatar">
                  <LogoMark size={38} />
                </div>
                <h2>开始这次评测会话</h2>
                <p>
                  当前项目 <strong>{session.project_name || project?.name}</strong>，由 <strong>{session.agent_name || "Agent"}</strong>{" "}
                  协助。你可以直接描述评测目标，或从下面的建议开始。
                </p>
                <div className="suggestion-list">
                  {suggestions.map((s) => (
                    <button key={s} className="suggestion-chip" onClick={() => send(s)} disabled={busy}>
                      <Sparkles size={14} />
                      <span>{s}</span>
                    </button>
                  ))}
                </div>
                {noticeItems.length > 0 ? (
                  <div className="welcome-notices">
                    {noticeItems.map((n) =>
                      n.kind === "notice" ? (
                        <div key={n.key} className={`notice-pill ${n.level === "warning" ? "warning" : ""}`}>
                          {n.level === "warning" ? <AlertTriangle size={13} /> : <Info size={13} />}
                          <span>{n.text}</span>
                        </div>
                      ) : null,
                    )}
                  </div>
                ) : (
                  <div className="welcome-tip">提示：Agent 通过 evalctl 调用平台能力；所有指标由平台计算并写入时间线。</div>
                )}
              </div>
            ) : (
              <Timeline
                items={items}
                sessionStatus={status}
                resolvingPermissionId={resolvingPermissionId}
                onResolvePermission={onResolvePermission}
                onOpenRun={onOpenRun}
                onOpenReport={onOpenReport}
              />
            )}
          </div>
        </div>
        {!atBottom && (
          <button className="jump-bottom" onClick={jumpToBottom}>
            <ArrowDown size={15} />
            回到底部
          </button>
        )}
      </div>

      <div className="composer-wrap">
        <div className={`composer ${busy ? "composer-busy" : ""}`}>
          <textarea
            ref={textareaRef}
            className="composer-input"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={
              status === "waiting_permission"
                ? "请先在上方处理授权请求，或停止本轮执行…"
                : busy
                  ? "Agent 正在执行，可点击停止按钮中断本轮…"
                  : "描述你的评测目标，例如：对比最近两次运行并生成对比报告…"
            }
            rows={1}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                if ((e.nativeEvent as any).isComposing) return;
                e.preventDefault();
                send();
              }
            }}
          />
          <div className="composer-foot">
            <div className="composer-hint">
              {busy ? (
                <>
                  <Spinner size={13} />
                  {status === "waiting_permission" ? "等待审批" : status === "starting" ? "连接 Agent 中" : "Agent 正在执行"}
                </>
              ) : (
                <>
                  <kbd>Enter</kbd> 发送 <span className="dot-sep">·</span> <kbd>Shift + Enter</kbd> 换行
                </>
              )}
            </div>
            <div className="composer-actions">
              {(status === "running" || status === "waiting_permission") && (
                <button className="btn btn-outline btn-sm" onClick={onCancel}>
                  <Square size={13} fill="currentColor" />
                  停止
                </button>
              )}
              <button
                className="send-btn"
                onClick={() => send()}
                disabled={busy || sending || !text.trim()}
                title="发送消息"
                aria-label="发送消息"
              >
                {sending ? <Spinner size={16} /> : <ArrowUp size={18} strokeWidth={2.4} />}
              </button>
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
