import { useCallback, useEffect, useRef, useState } from "react";
import { PanelLeftOpen, PanelRightClose, PanelRightOpen } from "lucide-react";
import { api } from "./api";
import type { AgentProfile, AnnotationJob, Dataset, DemoSeedResult, EvalRun, Project, ProjectDeletionResult, ResultSet, SessionEvent, SessionInfo } from "./types";
import ChatPanel from "./components/ChatPanel";
import DeleteProjectModal from "./components/DeleteProjectModal";
import DatasetPreviewModal from "./components/DatasetPreviewModal";
import DatasetUploadModal from "./components/DatasetUploadModal";
import HelpGuideModal from "./components/HelpGuideModal";
import NewProjectModal from "./components/NewProjectModal";
import NewSessionModal from "./components/NewSessionModal";
import ProjectCreateForm from "./components/ProjectCreateForm";
import RightPanel from "./components/RightPanel";
import RunDetailModal from "./components/RunDetailModal";
import ResultHistoryModal from "./components/ResultHistoryModal";
import RunWizardModal from "./components/RunWizardModal";
import Sidebar from "./components/Sidebar";
import WorkflowStepper from "./components/WorkflowStepper";
import { LogoMark, Spinner, ToastStack, type Toast } from "./components/ui";

type RunDetailState = {
  runId: string;
  tab?: "overview" | "samples" | "compare" | "report";
  reportId?: string | null;
  baselineId?: string | null;
  key: number;
};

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
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [resultSets, setResultSets] = useState<ResultSet[]>([]);
  const [annotationJobs, setAnnotationJobs] = useState<AnnotationJob[]>([]);
  const [rightTab, setRightTab] = useState<"agent" | "business">("business");
  const [mainView, setMainView] = useState<"chat" | "workflow">(() =>
    localStorage.getItem("aec.mainView") === "chat" ? "chat" : "workflow");
  const [stageFocus, setStageFocus] = useState<{ stage: number; seq: number } | null>(null);
  const [createProjectSeq, setCreateProjectSeq] = useState(0);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [bootLoading, setBootLoading] = useState(true);
  const [seedingDemo, setSeedingDemo] = useState(false);
  const [preparingLLMJudge, setPreparingLLMJudge] = useState(false);
  const [preparingCombination, setPreparingCombination] = useState(false);
  const [preparingWorkflow, setPreparingWorkflow] = useState(false);
  const [resolvingPermissionId, setResolvingPermissionId] = useState<string | null>(null);

  const [helpGuideOpen, setHelpGuideOpen] = useState(false);
  const [newSessionOpen, setNewSessionOpen] = useState(false);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [deleteProject, setDeleteProject] = useState<Project | null>(null);
  const [uploadDatasetOpen, setUploadDatasetOpen] = useState(false);
  const [previewDatasetId, setPreviewDatasetId] = useState<string | null>(null);
  const [resultHistoryOpen, setResultHistoryOpen] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [runDetail, setRunDetail] = useState<RunDetailState | null>(null);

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

  // ---------------------------------------------------------------- project data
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
    api
      .datasets(projectId)
      .then((list) => !cancelled && setDatasets(list))
      .catch(() => undefined);
    api
      .runs({ project_id: projectId, limit: 50 })
      .then((list) => !cancelled && setRuns(list))
      .catch(() => undefined);
    api
      .results({ project_id: projectId })
      .then((list) => !cancelled && setResultSets(list))
      .catch(() => undefined);
    api
      .annotations({ project_id: projectId })
      .then((list) => !cancelled && setAnnotationJobs(list))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [projectId, toast]);

  // ---------------------------------------------------------------- session events + SSE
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
        case "eval.run": {
          const run = p as EvalRun;
          if (!run?.id) break;
          setRuns((prev) => {
            const exists = prev.some((r) => r.id === run.id);
            return exists ? prev.map((r) => (r.id === run.id ? run : r)) : [run, ...prev];
          });
          break;
        }
        case "result_set.status":
        case "annotation_job.status":
        case "data_asset.status": {
          const pid = projectIdRef.current;
          if (!pid) break;
          api.results({ project_id: pid }).then((list) => !cancelled && setResultSets(list)).catch(() => undefined);
          api.annotations({ project_id: pid }).then((list) => !cancelled && setAnnotationJobs(list)).catch(() => undefined);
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
            setEvents((prev) => (prev.some((x) => x.seq === event.seq) ? prev : [...prev, event]));
            handleLiveEvent(event);
          } catch {
            // ignore malformed event
          }
        };
        source.onerror = () => {
          if (!cancelled) setStreamState("reconnecting");
        };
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
    setDatasets([]);
    setRuns([]);
    setResultSets([]);
    setAnnotationJobs([]);
    setRunDetail(null);
    setWizardOpen(false);
    setResultHistoryOpen(false);
  };

  const refreshProjectData = useCallback(async () => {
    const pid = projectIdRef.current;
    if (!pid) return;
    try {
      const [ds, rn, ps, rs, aj] = await Promise.all([
        api.datasets(pid),
        api.runs({ project_id: pid, limit: 50 }),
        api.projects(),
        api.results({ project_id: pid }),
        api.annotations({ project_id: pid }),
      ]);
      setDatasets(ds);
      setRuns(rn);
      setProjects(ps);
      setResultSets(rs);
      setAnnotationJobs(aj);
    } catch (err: any) {
      toast("error", `刷新失败：${err?.message || err}`);
    }
  }, [toast]);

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
      setDatasets([]);
      setRuns([]);
      setRunDetail(null);
      setWizardOpen(false);
      setUploadDatasetOpen(false);
      setPreviewDatasetId(null);
      setResultHistoryOpen(false);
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
    setDatasets([]);
    setRuns([]);
    setRightTab("business");
    setMainView("workflow");
    toast("success", `项目「${created.name}」已创建，已进入引导工作流：从阶段 1 导入评测种子开始`);
  };

  const handleEditStage = (stage: number) => {
    setRightTab("business");
    setRightOpen(true);
    setStageFocus({ stage, seq: Date.now() });
  };

  const handleNewProject = () => {
    setMainView("workflow");
    setCreateProjectSeq(Date.now());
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

  const handleDatasetUploaded = (dataset: Dataset) => {
    setUploadDatasetOpen(false);
    setDatasets((prev) => [dataset, ...prev.filter((d) => d.id !== dataset.id)]);
    toast("success", `数据集「${dataset.name}」已上传（${dataset.row_count} 条样本）`);
    api
      .projects()
      .then(setProjects)
      .catch(() => undefined);
  };

  const handleProjectUpdated = (updated: Project) => {
    setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
    api
      .projects()
      .then(setProjects)
      .catch(() => undefined);
  };

  const handleRunCreated = (run: EvalRun) => {
    setWizardOpen(false);
    setRuns((prev) => [run, ...prev.filter((r) => r.id !== run.id)]);
    toast("success", "评测已启动，结果会实时写入会话时间线");
    api
      .projects()
      .then(setProjects)
      .catch(() => undefined);
    if (!sessionDetailRef.current) {
      setRunDetail({ runId: run.id, tab: "overview", key: Date.now() });
    }
  };

  const handleRunUpdated = useCallback((updated: EvalRun) => {
    setRuns((prev) => {
      const exists = prev.some((r) => r.id === updated.id);
      return exists ? prev.map((r) => (r.id === updated.id ? updated : r)) : [updated, ...prev];
    });
  }, []);

  const openRunDetail = (runId: string, opts?: { tab?: "overview" | "samples" | "compare" | "report" }) => {
    setRunDetail({ runId, tab: opts?.tab, key: Date.now() });
  };

  const openReport = (payload: { runId: string; reportId: string; baselineId?: string | null }) => {
    setRunDetail({
      runId: payload.runId,
      tab: "report",
      reportId: payload.reportId,
      baselineId: payload.baselineId || null,
      key: Date.now(),
    });
  };

  const handleSeedDemo = async () => {
    setSeedingDemo(true);
    try {
      const result: DemoSeedResult = await api.seedDemo();
      const selected = result.projects.find((demo) => demo.project.task_type === project?.task_type) || result.projects[0];
      const [ps, ds, rn, ss] = await Promise.all([
        api.projects(),
        api.datasets(selected.project_id),
        api.runs({ project_id: selected.project_id, limit: 50 }),
        api.sessions(selected.project_id),
      ]);
      setProjects(ps);
      setProjectId(selected.project_id);
      setSessionId(null);
      setDatasets(ds);
      setRuns(rn);
      setSessions(ss);
      setRightTab("business");
      const createdCount = result.projects.filter((demo) => demo.created).length;
      toast("success", `${result.projects.length} 类示例已就绪：新建 ${createdCount} 个、复用 ${result.projects.length - createdCount} 个，包含 RAG 与离线 Agent，可从左侧切换项目`);
      setRunDetail({ runId: selected.candidate_run.id, tab: "overview", key: Date.now() });
    } catch (err: any) {
      toast("error", `生成示例失败：${err?.message || err}`);
    } finally {
      setSeedingDemo(false);
    }
  };

  const handleSeedLLMJudgeDemo = async () => {
    setPreparingLLMJudge(true);
    try {
      const demo = await api.seedLLMJudgeDemo();
      const [ps, ds, rn, ss] = await Promise.all([
        api.projects(), api.datasets(demo.project.id),
        api.runs({ project_id: demo.project.id, limit: 50 }), api.sessions(demo.project.id),
      ]);
      setProjects(ps);
      setProjectId(demo.project.id);
      setSessionId(null);
      setSessionDetail(null);
      setEvents([]);
      setDatasets(ds);
      setRuns(rn);
      setSessions(ss);
      setRunDetail(null);
      setRightTab("business");
      setRightOpen(true);
      toast("success", `LLM Judge 示例已${demo.created ? "准备" : "复用"}：数据和评分规则就绪，未发起评测或模型调用`);
    } catch (err: any) {
      toast("error", `准备 Judge 示例失败：${err?.message || err}`);
    } finally {
      setPreparingLLMJudge(false);
    }
  };

  const handleSeedCombinationDemo = async () => {
    setPreparingCombination(true);
    try {
      const demo = await api.seedCombinationDemo();
      const [ps, ds, rn, ss] = await Promise.all([
        api.projects(), api.datasets(demo.project.id),
        api.runs({ project_id: demo.project.id, limit: 50 }), api.sessions(demo.project.id),
      ]);
      setProjects(ps);
      setProjectId(demo.project.id);
      setSessionId(null);
      setSessionDetail(null);
      setEvents([]);
      setDatasets(ds);
      setRuns(rn);
      setSessions(ss);
      setRightTab("business");
      setRightOpen(true);
      setRunDetail({ runId: demo.run.id, tab: "overview", key: Date.now() });
      toast("success", `组合评估示例已${demo.created ? "准备" : "复用"}：参考比对与人工复核已就绪，未调用模型；可在「人工评分」页继续回填`);
    } catch (err: any) {
      toast("error", `准备组合评估示例失败：${err?.message || err}`);
    } finally {
      setPreparingCombination(false);
    }
  };

  const handleSeedWorkflowDemo = async () => {
    setPreparingWorkflow(true);
    try {
      const demo = await api.seedWorkflowDemo();
      const [ps, ds, rn, ss, rs, aj] = await Promise.all([
        api.projects(), api.datasets(demo.project.id),
        api.runs({ project_id: demo.project.id, limit: 50 }), api.sessions(demo.project.id),
        api.results({ project_id: demo.project.id }), api.annotations({ project_id: demo.project.id }),
      ]);
      setProjects(ps);
      setProjectId(demo.project.id);
      setSessionId(null);
      setSessionDetail(null);
      setEvents([]);
      setDatasets(ds);
      setRuns(rn);
      setSessions(ss);
      setResultSets(rs);
      setAnnotationJobs(aj);
      setRunDetail(null);
      setRightTab("business");
      setRightOpen(true);
      setMainView("workflow");
      toast("success", `全流程示例已${demo.created ? "准备" : "复用"}：四阶段全部完成、无 stale，generate/judge 与人工评分均为模拟；阶段④可查看报告，右栏阶段配置已预填`);
    } catch (err: any) {
      toast("error", `准备全流程示例失败：${err?.message || err}`);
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
          onSeedDemo={() => void handleSeedDemo()}
          seedingDemo={seedingDemo}
          onSeedLLMJudgeDemo={() => void handleSeedLLMJudgeDemo()}
          preparingLLMJudge={preparingLLMJudge}
          onSeedCombinationDemo={() => void handleSeedCombinationDemo()}
          preparingCombination={preparingCombination}
          onSeedWorkflowDemo={() => void handleSeedWorkflowDemo()}
          preparingWorkflow={preparingWorkflow}
          onToggleLeft={() => setLeftOpen(false)}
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
            onOpenRun={openRunDetail}
            onOpenReport={openReport}
            onRenameSession={handleRenameSession}
            onOpenHelp={() => setHelpGuideOpen(true)}
            onNewSession={() => setNewSessionOpen(true)}
            onSeedDemo={() => void handleSeedDemo()}
            seedingDemo={seedingDemo}
            sessionCount={sessions.length}
            mainView={mainView}
            onMainViewChange={setMainView}
            hasProject={!!project}
          />
        </div>

        {mainView === "workflow" && project && (
          <div className="workflow-main">
            <header className="chat-topbar">
              <div className="topbar-left">
                {!leftOpen && (
                  <button className="icon-btn" onClick={() => setLeftOpen(true)} title="展开侧栏">
                    <PanelLeftOpen size={18} />
                  </button>
                )}
                <span className="topbar-crumb">{project.name} · 引导工作流</span>
              </div>
              <div className="topbar-right">
                <div className="segmented topbar-view-switch" role="tablist" aria-label="主视图切换">
                  <button type="button" onClick={() => setMainView("chat")}>对话</button>
                  <button type="button" className="active" onClick={() => setMainView("workflow")}>引导工作流</button>
                </div>
                <button className="icon-btn" onClick={() => setRightOpen((v) => !v)} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
                  {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
                </button>
              </div>
            </header>
            <div className="workflow-main-scroll">
              <WorkflowStepper
                key={project.id}
                project={project}
                datasets={datasets}
                resultSets={resultSets}
                annotationJobs={annotationJobs}
                runs={runs}
                onRefresh={refreshProjectData}
                onOpenReport={openReport}
                onToast={toast}
                onEditStage={handleEditStage}
                onCreateProject={handleProjectCreated}
                createProjectSignal={createProjectSeq}
                sessionId={sessionDetail?.id ?? null}
              />
            </div>
          </div>
        )}

        {mainView === "workflow" && !project && (
          <div className="workflow-main">
            <header className="chat-topbar">
              <div className="topbar-left">
                {!leftOpen && (
                  <button className="icon-btn" onClick={() => setLeftOpen(true)} title="展开侧栏">
                    <PanelLeftOpen size={18} />
                  </button>
                )}
                <span className="topbar-crumb">新建项目 · 引导工作流</span>
              </div>
              <div className="topbar-right">
                <div className="segmented topbar-view-switch" role="tablist" aria-label="主视图切换">
                  <button type="button" onClick={() => setMainView("chat")}>对话</button>
                  <button type="button" className="active" onClick={() => setMainView("workflow")}>引导工作流</button>
                </div>
                <button className="icon-btn" onClick={() => setRightOpen((v) => !v)} title={rightOpen ? "收起右侧配置" : "展开右侧配置"}>
                  {rightOpen ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />}
                </button>
              </div>
            </header>
            <div className="workflow-main-scroll">
              <div className="detail-card form-stack">
                <div className="detail-section-title">新建评测项目</div>
                <p className="detail-note">项目代表一类算法评测任务。创建后进入四阶段引导工作流：① 评测种子 → ② 评测数据 → ③ 评测配置 → ④ 汇总报告。</p>
                <ProjectCreateForm onCreated={handleProjectCreated} />
              </div>
            </div>
          </div>
        )}

        {rightOpen && (
          <RightPanel
            tab={rightTab}
            onTabChange={setRightTab}
            focusStage={stageFocus}
            project={project}
            agents={agents}
            onAgentsChange={handleAgentsChange}
            selectedAgentId={selectedAgentId}
            onSelectAgent={setSelectedAgentId}
            session={sessionDetail}
            datasets={datasets}
            runs={runs}
            resultSets={resultSets}
            annotationJobs={annotationJobs}
            onUploadDataset={() => setUploadDatasetOpen(true)}
            onPreviewDataset={(id) => setPreviewDatasetId(id)}
            onOpenResults={() => setResultHistoryOpen(true)}
            onNewRun={() => setWizardOpen(true)}
            onOpenRun={(id) => openRunDetail(id)}
            onOpenReport={openReport}
            onProjectUpdated={handleProjectUpdated}
            onSeedDemo={() => void handleSeedDemo()}
            seedingDemo={seedingDemo}
            onSetMode={handleSetMode}
            onToast={toast}
            onRefreshData={() => void refreshProjectData()}
            onRefreshProjectData={refreshProjectData}
            onCreateProject={handleProjectCreated}
            createProjectSignal={createProjectSeq}
            sessionId={sessionDetail?.id ?? null}
          />
        )}
      </div>

      {helpGuideOpen && <HelpGuideModal project={project} onClose={() => setHelpGuideOpen(false)} />}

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

      {newProjectOpen && (
        <NewProjectModal onClose={() => setNewProjectOpen(false)} onCreated={handleProjectCreated} />
      )}

      {deleteProject && (
        <DeleteProjectModal project={deleteProject} onClose={() => setDeleteProject(null)} onDeleted={handleProjectDeleted} />
      )}

      {uploadDatasetOpen && project && (
        <DatasetUploadModal
          project={project}
          onClose={() => setUploadDatasetOpen(false)}
          onUploaded={handleDatasetUploaded}
        />
      )}

      {previewDatasetId && (
        <DatasetPreviewModal datasetId={previewDatasetId} onClose={() => setPreviewDatasetId(null)} />
      )}

      {resultHistoryOpen && project && (
        <ResultHistoryModal key={project.id} project={project} datasets={datasets} onClose={() => setResultHistoryOpen(false)} />
      )}

      {wizardOpen && project && (
        <RunWizardModal
          key={project.id}
          project={project}
          datasets={datasets}
          sessionId={sessionDetail?.id ?? null}
          onClose={() => setWizardOpen(false)}
          onCreated={handleRunCreated}
        />
      )}

      {runDetail && (
        <RunDetailModal
          key={runDetail.key}
          runId={runDetail.runId}
          initialTab={runDetail.tab}
          initialReportId={runDetail.reportId}
          initialBaselineId={runDetail.baselineId}
          sessionId={sessionDetail?.id ?? null}
          onClose={() => setRunDetail(null)}
          onToast={toast}
          onRunUpdated={handleRunUpdated}
        />
      )}

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
