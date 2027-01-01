import { useCallback, useEffect, useRef, useState } from "react";
import { FolderPlus, HelpCircle, Layers, PanelLeftOpen, PanelRightClose, PanelRightOpen, Sparkles } from "lucide-react";
import { api } from "./api";
import type { AgentProfile, Project, ProjectDeletionResult, SessionEvent, SessionInfo } from "./types";
import ChatPanel from "./components/ChatPanel";
import DeleteProjectModal from "./components/DeleteProjectModal";
import HelpGuideModal from "./components/HelpGuideModal";
import NewSessionModal from "./components/NewSessionModal";
import NewProjectModal from "./components/NewProjectModal";
import RightPanel from "./components/RightPanel";
import Sidebar from "./components/Sidebar";
import WorkflowStepper, { STAGES, type StageStatus } from "./components/WorkflowStepper";
import { LogoMark, Spinner, ToastStack, type Toast, StatusPill } from "./components/ui";

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string>("");
  const [agents, setAgents] = useState<AgentProfile[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string>("");
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionInfo | null>(null);
  const [events, setEvents] = useState<SessionEvent[]>([]);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [streamState, setStreamState] = useState<"connecting" | "live" | "reconnecting">("connecting");
  const [rightTab, setRightTab] = useState<"agent" | "business">("business");
  const [mainView, setMainView] = useState<"chat" | "workflow">(() =>
    localStorage.getItem("aec.mainView") === "chat" ? "chat" : "workflow");
  const [stageFocus, setStageFocus] = useState<{ stage: number; seq: number } | null>(null);
  const [stageNav, setStageNav] = useState<StageStatus | null>(null);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [bootLoading, setBootLoading] = useState(true);
  const [preparingWorkflow, setPreparingWorkflow] = useState(false);
  const [resolvingPermissionId, setResolvingPermissionId] = useState<string | null>(null);

  const [helpGuideOpen, setHelpGuideOpen] = useState(false);
  const [newSessionOpen, setNewSessionOpen] = useState(false);
  const [deleteProject, setDeleteProject] = useState<Project | null>(null);

  const toastSeq = useRef(0);
  const projectIdRef = useRef<string>("");
  const sessionDetailRef = useRef<SessionInfo | null>(null);

  const project = projects.find((p) => p.id === projectId) || projects[0] || null;

  useEffect(() => {
    projectIdRef.current = project?.id || "";
  }, [project?.id]);
  useEffect(() => {
    sessionDetailRef.current = sessionDetail;
  }, [sessionDetail]);

  const toast = useCallback((kind: "info" | "success" | "error", text: string) => {
    const id = ++toastSeq.current;
    setToasts((prev) => [...prev, { id, kind, text }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4600);
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  // ---------------------------------------------------------------- boot
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [ps, ags] = await Promise.all([api.projects(), api.agents()]);
        if (cancelled) return;
        setProjects(ps);
        setAgents(ags);
        const savedProject = localStorage.getItem("aec.project");
        const nextProject = ps.find((p) => p.id === savedProject)?.id || ps[0]?.id || "";
        setProjectId(nextProject);
        const savedAgent = localStorage.getItem("aec.agent");
        const nextAgent = ags.find((a) => a.id === savedAgent)?.id || ags[0]?.id || "";
        setSelectedAgentId(nextAgent);
        const savedTab = localStorage.getItem("aec.rightTab");
        if (savedTab === "agent" || savedTab === "business") setRightTab(savedTab);
        if (savedTab === "workflow") {
          setRightTab("business");
          if (!localStorage.getItem("aec.mainView")) setMainView("workflow");
        }
      } catch (err: any) {
        if (!cancelled) toast("error", `无法连接后端服务：${err?.message || err}`);
      } finally {
        if (!cancelled) setBootLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [toast]);

  useEffect(() => {
    if (projectId) localStorage.setItem("aec.project", projectId);
  }, [projectId]);
  useEffect(() => {
    if (selectedAgentId) localStorage.setItem("aec.agent", selectedAgentId);
  }, [selectedAgentId]);
  useEffect(() => {
    localStorage.setItem("aec.rightTab", rightTab);
  }, [rightTab]);
  useEffect(() => {
    localStorage.setItem("aec.mainView", mainView);
  }, [mainView]);

  // ---------------------------------------------------------------- project sessions
  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    api
      .sessions(projectId)
      .then((list) => {
        if (cancelled) return;
        setSessions(list);
        setSessionId((prev) => (prev && list.some((s) => s.id === prev) ? prev : list[0]?.id || null));
      })
      .catch((err) => !cancelled && toast("error", `加载会话失败：${err?.message || err}`));
    return () => {
      cancelled = true;
    };
  }, [projectId, toast]);

  // ---------------------------------------------------------------- session events + SSE（对话视图）
  useEffect(() => {
    if (!sessionId) {
      setSessionDetail(null);
      setEvents([]);
      setEventsLoading(false);
      setStreamState("connecting");
      return;
    }
    let cancelled = false;
    let source: EventSource | null = null;
    const sid = sessionId;
    setEvents([]);
    setEventsLoading(true);
    setStreamState("connecting");

    const refreshSessions = () => {
      const pid = projectIdRef.current;
      if (!pid) return;
      api
        .sessions(pid)
        .then((list) => {
          if (cancelled) return;
          setSessions(list);
        })
        .catch(() => undefined);
    };

    const applyStatus = (payload: any) => {
      setSessionDetail((prev) => {
        if (!prev || prev.id !== sid) return prev;
        return {
          ...prev,
          status: payload.status ?? prev.status,
          last_error: payload.last_error !== undefined ? payload.last_error : prev.last_error,
          acp_session_id: payload.acp_session_id !== undefined ? payload.acp_session_id : prev.acp_session_id,
          modes: payload.modes !== undefined ? payload.modes : prev.modes,
          current_mode_id: payload.current_mode_id !== undefined ? payload.current_mode_id : prev.current_mode_id,
        };
      });
      setSessions((prev) => prev.map((s) => (s.id === sid ? { ...s, status: payload.status ?? s.status } : s)));
    };

    const handleLiveEvent = (event: SessionEvent) => {
      const p = event.payload || {};
      switch (event.type) {
        case "session.status": {
          applyStatus(p);
          if (p.status === "idle" || p.status === "error") {
            window.setTimeout(refreshSessions, 120);
          }
          break;
        }
        case "session.mode": {
          setSessionDetail((prev) => (prev && prev.id === sid ? { ...prev, current_mode_id: p.mode_id } : prev));
          setSessions((prev) => prev.map((s) => (s.id === sid ? { ...s, current_mode_id: p.mode_id } : s)));
          break;
        }
        case "turn.completed":
        case "error": {
          window.setTimeout(refreshSessions, 200);
          break;
        }
        default:
          break;
      }
    };

    api
      .session(sid)
      .then((s) => {
        if (!cancelled) setSessionDetail(s);
      })
      .catch((err) => !cancelled && toast("error", `加载会话失败：${err?.message || err}`));

    api
      .events(sid, 0)
      .then((list) => {
        if (cancelled) return;
        setEvents(list);
        setEventsLoading(false);
        const lastSeq = list.length ? list[list.length - 1].seq : 0;
        source = new EventSource(`/api/sessions/${sid}/stream?after=${lastSeq}`);
        source.onopen = () => {
          if (!cancelled) setStreamState("live");
        };
        source.onmessage = (ev) => {
          if (cancelled) return;
          try {
            const event = JSON.parse(ev.data) as SessionEvent;
            if ((event as any).type === "__replay_done__") {
              // 历史回放结束：以 DB 权威状态校准，避免回放窗口内的陈旧 running 覆盖真实状态
              api.session(sid).then((s) => { if (!cancelled) setSessionDetail(s); }).catch(() => undefined);
              return;
            }
            setEvents((prev) => (prev.some((x) => x.seq === event.seq) ? prev : [...prev, event]));
            handleLiveEvent(event);
          } catch {
            // ignore malformed event
          }
        };
        source.onerror = () => {
          if (!cancelled) setStreamState("reconnecting");
        };
        // 回放的历史状态事件可能滞后于真实状态（如服务重启恢复为 idle 但未补事件），以 DB 权威状态校准
        api
          .session(sid)
          .then((s) => {
            if (!cancelled) setSessionDetail(s);
          })
          .catch(() => undefined);
      })
      .catch((err) => {
        if (cancelled) return;
        setEventsLoading(false);
        setStreamState("reconnecting");
        toast("error", `加载会话记录失败：${err?.message || err}`);
      });

    return () => {
      cancelled = true;
      source?.close();
    };
  }, [sessionId, toast]);

  // ---------------------------------------------------------------- actions
  const selectProject = (id: string) => {
    if (id === projectIdRef.current) return;
    setProjectId(id);
    setSessionId(null);
    setSessions([]);
    setStageNav(null);
  };

  const handleProjectDeleted = (result: ProjectDeletionResult) => {
    const remaining = projects.filter((p) => p.id !== result.project_id);
    setDeleteProject(null);
    setProjects(remaining);
    if (projectIdRef.current === result.project_id) {
      setProjectId(remaining[0]?.id || "");
      if (!remaining.length) localStorage.removeItem("aec.project");
      setSessionId(null);
      setSessionDetail(null);
      setEvents([]);
      setSessions([]);
      setNewSessionOpen(false);
    }
    toast("success", "项目及其关联记录已删除");
    result.warnings.forEach((warning) => toast("info", warning));
  };

  const handleProjectCreated = (created: Project) => {
    setNewProjectOpen(false);
    setProjects((prev) => [created, ...prev.filter((p) => p.id !== created.id)]);
    setProjectId(created.id);
    setSessionId(null);
    setRightTab("business");
    setMainView("workflow");
    toast("success", `项目「${created.name}」已创建，已进入评测流程：从阶段 1 上传评测数据开始`);
  };

  const handleProjectImported = (imported: Project) => {
    setProjects((prev) => [imported, ...prev.filter((p) => p.id !== imported.id)]);
    setProjectId(imported.id);
    setSessionId(null);
    setRightTab("business");
    setMainView("workflow");
  };

  const handleOpenStage = (stage: number) => {
    setMainView("workflow");
    setStageFocus({ stage, seq: Date.now() });
  };

  const handleStageStatus = useCallback((status: StageStatus) => setStageNav(status), []);

  const handleNewProject = () => {
    setNewProjectOpen(true);
  };

  const handleSessionCreated = (session: SessionInfo) => {
    setNewSessionOpen(false);
    setMainView("chat");
    if (session.project_id !== projectIdRef.current) {
      setProjectId(session.project_id);
    }
    setSessions((prev) => [session, ...prev.filter((s) => s.id !== session.id)]);
    setSessionDetail(session);
    setSessionId(session.id);
    if (session.status === "error") {
      toast("error", `会话已创建，但 Agent 启动失败：${session.last_error || "请检查右侧 Agent 配置"}`);
      setRightTab("agent");
    } else {
      toast("success", "会话已创建，Agent 已连接");
    }
  };

  const handleSendMessage = async (text: string): Promise<boolean> => {
    if (!sessionId) return false;
    try {
      await api.sendMessage(sessionId, text);
      setSessionDetail((prev) => (prev && prev.id === sessionId ? { ...prev, status: "running", last_error: null } : prev));
      setSessions((prev) => prev.map((s) => (s.id === sessionId ? { ...s, status: "running" } : s)));
      return true;
    } catch (err: any) {
      toast("error", `发送失败：${err?.message || err}`);
      return false;
    }
  };

  const handleTrustWorkspace = async (id: string, workspacePath: string): Promise<boolean> => {
    try {
      const updated = await api.trustSessionWorkspace(id, workspacePath);
      setSessionDetail((prev) => (prev?.id === updated.id ? updated : prev));
      setSessions((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      if (updated.status === "error") {
        toast("error", `Cursor 连接失败：${updated.last_error || "请检查 Agent 配置"}`);
        return false;
      }
      toast("success", "Cursor 已重新连接，未自动重发消息");
      return true;
    } catch (err: any) {
      toast("error", `工作区信任确认失败：${err?.message || err}`);
      return false;
    }
  };

  const handleCancel = () => {
    if (!sessionId) return;
    api
      .cancelSession(sessionId)
      .then(() => toast("info", "已请求停止本轮执行"))
      .catch((err) => toast("error", `停止失败：${err?.message || err}`));
  };

  const handleResolvePermission = async (requestId: string, decision: "allow_once" | "allow_always" | "reject") => {
    if (!sessionId) return;
    setResolvingPermissionId(requestId);
    try {
      await api.resolvePermission(sessionId, requestId, decision);
      if (decision === "allow_always") {
        toast("info", "已选择始终允许：本会话后续授权请求将自动通过");
      }
    } catch (err: any) {
      toast("error", `处理授权失败：${err?.message || err}`);
    } finally {
      setResolvingPermissionId(null);
    }
  };

  const handleSetMode = async (modeId: string) => {
    if (!sessionId) return;
    try {
      await api.setMode(sessionId, modeId);
      setSessionDetail((prev) => (prev ? { ...prev, current_mode_id: modeId } : prev));
    } catch (err: any) {
      toast("error", `切换模式失败：${err?.message || err}`);
    }
  };

  const handleRenameSession = async (title: string) => {
    if (!sessionId) return;
    try {
      const updated = await api.renameSession(sessionId, title);
      setSessionDetail((prev) => (prev && prev.id === updated.id ? { ...prev, title: updated.title } : prev));
      setSessions((prev) => prev.map((s) => (s.id === updated.id ? { ...s, title: updated.title } : s)));
    } catch (err: any) {
      toast("error", `修改标题失败：${err?.message || err}`);
    }
  };

  const handleProjectUpdated = useCallback((updated: Project) => {
    setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  }, []);

  const handleSeedWorkflowDemo = async () => {
    setPreparingWorkflow(true);
    try {
      const demo = await api.demoEval();
      const [ps, ss] = await Promise.all([api.projects(), api.sessions(demo.project.id)]);
      setProjects(ps);
      setProjectId(demo.project.id);
      setSessionId(null);
      setSessionDetail(null);
      setEvents([]);
      setSessions(ss);
      setRightTab("business");
      setRightOpen(true);
      setMainView("workflow");
      setStageFocus({ stage: 5, seq: Date.now() });
      toast("success", `示例已${demo.created ? "准备" : "复用"}：评测数据 → 评测配置 → 模拟执行 → 评测报告全部完成，全程不调用真实模型`);
    } catch (err: any) {
      toast("error", `准备示例失败：${err?.message || err}`);
    } finally {
      setPreparingWorkflow(false);
    }
  };

  const handleAgentsChange = (next: AgentProfile[]) => {
    setAgents(next);
    if (!next.some((a) => a.id === selectedAgentId) && next[0]) {
      setSelectedAgentId(next[0].id);
    }
  };

  if (bootLoading) {
    return (
      <div className="boot-screen">
        <LogoMark size={52} />
        <div className="boot-title">AlgoEval Copilot</div>
        <div className="boot-sub">
          <Spinner size={15} /> 正在连接本地评测服务…
        </div>
      </div>
    );
  }

  return (
    <div className={`app ${leftOpen ? "" : "left-collapsed"} ${rightOpen ? "" : "right-collapsed"}`}>
      {leftOpen && (
        <Sidebar
          projects={projects}
          project={project}
          onSelectProject={selectProject}
          sessions={sessions}
          currentSessionId={sessionId}
          onSelectSession={(id) => setSessionId(id)}
          onNewSession={() => setNewSessionOpen(true)}
          onNewProject={handleNewProject}
          onDeleteProject={() => project && setDeleteProject(project)}
          onSeedWorkflowDemo={() => void handleSeedWorkflowDemo()}
          preparingWorkflow={preparingWorkflow}
          onToggleLeft={() => setLeftOpen(false)}
          mainView={mainView}
          stageNav={stageNav}
          onOpenStage={handleOpenStage}
        />
      )}

      <div className="workspace">
        <div className={`main-view ${mainView === "workflow" ? "main-view-hidden" : ""}`}>
          <ChatPanel
            session={sessionDetail}
            project={project}
            agents={agents}
            events={events}
            eventsLoading={eventsLoading}
            streamState={streamState}
            leftOpen={leftOpen}
            rightOpen={rightOpen}
            onToggleLeft={() => setLeftOpen((v) => !v)}
            onToggleRight={() => setRightOpen((v) => !v)}
            onSendMessage={handleSendMessage}
            onTrustWorkspace={handleTrustWorkspace}
            onCancel={handleCancel}
            onResolvePermission={handleResolvePermission}
            resolvingPermissionId={resolvingPermissionId}
            onOpenRun={() => handleOpenStage(3)}
            onOpenReport={() => handleOpenStage(5)}
            onRenameSession={handleRenameSession}
            onOpenHelp={() => setHelpGuideOpen(true)}
            onNewSession={() => setNewSessionOpen(true)}
            sessionCount={sessions.length}
            mainView={mainView}
            onMainViewChange={setMainView}
            hasProject={!!project}
          />
        </div>

        <div className={`main-view ${mainView === "chat" ? "main-view-hidden" : ""}`}>
        {project && (
          <div className={`workflow-main`}>
            <header className="chat-topbar">
              <div className="topbar-left">
                {!leftOpen && (
                  <button className="icon-btn" onClick={() => setLeftOpen(true)} title="展开侧栏">
                    <PanelLeftOpen size={18} />
                  </button>
                )}
                <div className="session-heading">
                  <span className="session-title-static">{project.name}</span>
                  <div className="session-meta">
                    <span className="meta-chip">
                      <Layers size={12} />
                      阶段 {stageNav?.active ?? 1} · {STAGES[(stageNav?.active ?? 1) - 1]?.title}
                    </span>
                    <span className="meta-chip">评测流程</span>
                    <StatusPill
                      status={stageNav?.done[(stageNav?.active ?? 1) as 1 | 2 | 3 | 4 | 5] ? "completed" : "idle"}
                      label={stageNav?.done[(stageNav?.active ?? 1) as 1 | 2 | 3 | 4 | 5] ? "本阶段已完成" : "本阶段进行中"}
                    />
                  </div>
                </div>
              </div>
              <div className="topbar-right">
                <div className="segmented topbar-view-switch" role="tablist" aria-label="主视图切换">
                  <button type="button" onClick={() => setMainView("chat")}>Agent 对话</button>
                  <button type="button" className="active" onClick={() => setMainView("workflow")}>评测流程</button>
                </div>
                <button className="help-guide-trigger" onClick={() => setHelpGuideOpen(true)} title="帮助导引" aria-label="帮助导引" aria-haspopup="dialog">
                  <HelpCircle size={17} aria-hidden="true" />
                  <span>帮助导引</span>
                </button>
                <button className="icon-btn" onClick={() => setRightOpen((v) => !v)} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
                  {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
                </button>
              </div>
            </header>
            <div className="workflow-main-scroll">
              <WorkflowStepper
                key={project.id}
                project={project}
                onProjectUpdated={handleProjectUpdated}
                onToast={toast}
                focusStage={stageFocus}
                onStageStatus={handleStageStatus}
              />
            </div>
          </div>
        )}

        {!project && (
          <div className={`workflow-main`}>
            <header className="chat-topbar">
              <div className="topbar-left">
                {!leftOpen && (
                  <button className="icon-btn" onClick={() => setLeftOpen(true)} title="展开侧栏">
                    <PanelLeftOpen size={18} />
                  </button>
                )}
                <div className="session-heading">
                  <span className="session-title-static">评测流程</span>
                  <div className="session-meta">
                    <span className="meta-chip">尚无项目</span>
                  </div>
                </div>
              </div>
              <div className="topbar-right">
                <div className="segmented topbar-view-switch" role="tablist" aria-label="主视图切换">
                  <button type="button" onClick={() => setMainView("chat")}>Agent 对话</button>
                  <button type="button" className="active" onClick={() => setMainView("workflow")}>评测流程</button>
                </div>
                <button className="help-guide-trigger" onClick={() => setHelpGuideOpen(true)} title="帮助导引" aria-label="帮助导引" aria-haspopup="dialog">
                  <HelpCircle size={17} aria-hidden="true" />
                  <span>帮助导引</span>
                </button>
                <button className="icon-btn" onClick={() => setRightOpen((v) => !v)} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
                  {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
                </button>
              </div>
            </header>
            <div className="workflow-main-scroll">
              <div className="detail-card form-stack">
                <div className="empty-card">
                  <FolderPlus size={20} />
                  <div>
                    <strong>还没有评测项目</strong>
                    <span>项目代表一类算法评测任务。新建后进入五阶段评测流程：① 评测数据 → ② 评测配置 → ③ 评测执行 → ④ 评测抽检（可选）→ ⑤ 评测报告。</span>
                  </div>
                </div>
                <div className="modal-actions">
                  <button className="btn btn-primary btn-sm" onClick={() => setNewProjectOpen(true)}>
                    <FolderPlus size={14} /> 新建项目
                  </button>
                  <button className="btn btn-outline btn-sm" onClick={() => void handleSeedWorkflowDemo()} disabled={preparingWorkflow}>
                    {preparingWorkflow ? <Spinner size={14} /> : <Sparkles size={14} />} 载入示例
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
        </div>

        {rightOpen && (
          <RightPanel
            tab={rightTab}
            onTabChange={setRightTab}
            project={project}
            agents={agents}
            onAgentsChange={handleAgentsChange}
            selectedAgentId={selectedAgentId}
            onSelectAgent={setSelectedAgentId}
            session={sessionDetail}
            onProjectUpdated={handleProjectUpdated}
            onProjectImported={handleProjectImported}
            onSetMode={handleSetMode}
            onToast={toast}
            onOpenStage={handleOpenStage}
            onCollapse={() => setRightOpen(false)}
          />
        )}
      </div>

      {helpGuideOpen && <HelpGuideModal project={project} onClose={() => setHelpGuideOpen(false)} />}

      {newProjectOpen && (
        <NewProjectModal onClose={() => setNewProjectOpen(false)} onCreated={handleProjectCreated} />
      )}

      {newSessionOpen && (
        <NewSessionModal
          projects={projects}
          initialProjectId={project?.id || ""}
          agents={agents}
          initialAgentId={selectedAgentId}
          onAgentsChange={handleAgentsChange}
          onClose={() => setNewSessionOpen(false)}
          onCreated={handleSessionCreated}
        />
      )}

      {deleteProject && (
        <DeleteProjectModal project={deleteProject} onClose={() => setDeleteProject(null)} onDeleted={handleProjectDeleted} />
      )}

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}