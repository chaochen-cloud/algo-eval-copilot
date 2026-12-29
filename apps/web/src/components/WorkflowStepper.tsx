import { useEffect, useState } from "react";
import { Check, ChevronRight, FileText, Play, RefreshCw } from "lucide-react";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet } from "../types";
import { useWorkflow } from "../useWorkflow";
import { AssetStagePanel } from "./AssetWizardModal";
import ProjectCreateForm from "./ProjectCreateForm";
import Stage2Panel from "./Stage2Panel";
import Stage3Panel from "./Stage3Panel";
import Stage4ConfigPanel from "./Stage4ConfigPanel";
import { ErrorBox, InfoBox, Spinner } from "./ui";

const STAGES = [
  { n: 1, title: "评测种子", desc: "导入项目级原始种子资产并引用为数据集" },
  { n: 2, title: "评测数据", desc: "上传被测系统输出 / 调用被测接口获取待评数据" },
  { n: 3, title: "评测配置", desc: "配置指标、组合维度与评判规则，发起执行" },
  { n: 4, title: "汇总报告", desc: "配置报告结构并生成报告" },
];

export default function WorkflowStepper({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onOpenReport, onToast, focusStage, onCreateProject, createProjectSignal, sessionId }: {
  project: Project;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  onRefresh: () => Promise<void>;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  focusStage?: { stage: number; seq: number } | null;
  onCreateProject?: (project: Project) => void;
  createProjectSignal?: number;
  sessionId?: string | null;
}) {
  const wf = useWorkflow({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onToast });
  const { workflow, stale, busy, error } = wf;
  const [activeStage, setActiveStage] = useState<number>(workflow.stage || 1);
  const [showCreateProject, setShowCreateProject] = useState(false);
  const dataset = datasets.find((d) => d.id === workflow.datasetId) || null;

  useEffect(() => {
    if (!createProjectSignal) return;
    setActiveStage(1);
    setShowCreateProject(true);
  }, [createProjectSignal]);

  useEffect(() => {
    if (!focusStage) return;
    setActiveStage(focusStage.stage);
    requestAnimationFrame(() => {
      document.getElementById(`workflow-step-${focusStage.stage}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }, [focusStage?.seq]);

  const rerun = async (stage: number) => {
    if (await wf.rerun(stage)) setActiveStage(4);
  };

  const onAssetCreated = async (asset: any) => {
    if (await wf.onAssetCreated(asset)) setActiveStage(2);
  };

  const onStage2 = async (stage2: Record<string, any>) => {
    if (await wf.onStage2(stage2)) setActiveStage(3);
  };

  const onStage3 = async (stage3: Record<string, any>) => {
    if (await wf.onStage3(stage3)) setActiveStage(4);
  };

  return (
    <div className="form-stack">
      <div className="workflow-header">
        {STAGES.map((s) => (
          <button key={s.n} id={`workflow-step-${s.n}`} type="button" className={`workflow-step ${activeStage === s.n ? "active" : ""} ${stale[s.n as 1 | 2 | 3 | 4] ? "stale" : ""}`} onClick={() => setActiveStage(s.n)}>
            <span className="workflow-step-num">{stale[s.n as 1 | 2 | 3 | 4] ? "!" : workflow.stage && workflow.stage >= s.n ? <Check size={13} /> : s.n}</span>
            <span className="workflow-step-text"><strong>{s.title}</strong><em>{s.desc}</em></span>
            {stale[s.n as 1 | 2 | 3 | 4] && <span className="workflow-stale-badge">stale</span>}
          </button>
        ))}
      </div>

      <div className="combination-toolbar">
        <span className="detail-note">阶段 {activeStage} · {STAGES[activeStage - 1].desc}{workflow.stage ? ` · 已完成至阶段 ${workflow.stage}` : ""}</span>
        <div className="report-toolbar-actions">
          {activeStage > 1 && workflow.datasetId && (
            <button className="btn btn-outline btn-sm" onClick={() => void rerun(activeStage)} disabled={!!busy}>
              {busy === `rerun-${activeStage}` ? <Spinner size={13} /> : <RefreshCw size={13} />} 重跑此阶段及下游
            </button>
          )}
          {workflow.datasetId && (
            <button className="btn btn-primary btn-sm" onClick={() => void rerun(1)} disabled={!!busy}>
              {busy === "rerun-1" ? <Spinner size={13} /> : <Play size={13} />} 一键整链重跑
            </button>
          )}
        </div>
      </div>

      {error && <ErrorBox>{error}</ErrorBox>}

      {activeStage === 1 && (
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
          {dataset && <InfoBox>当前数据集：{dataset.name}（{dataset.row_count} 行）。重新导入资产会创建新数据集并标记下游 stale。</InfoBox>}
          {busy === "stage1" ? <div className="loading-row"><Spinner size={16} /> 正在引用资产…</div> : <AssetStagePanel onCreated={(asset) => void onAssetCreated(asset)} />}
        </div>
      )}

      {activeStage === 2 && (
        dataset ? (
          busy === "stage2" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> :
          <Stage2Panel project={project} dataset={dataset} datasets={datasets} resultSets={resultSets} annotationJobs={annotationJobs} sessionId={sessionId} onPick={(s2) => void onStage2(s2)} onRefresh={() => void onRefresh()} />
        ) : <InfoBox>请先在阶段 1 导入资产并引用为数据集。</InfoBox>
      )}

      {activeStage === 3 && (
        dataset && workflow.stage2?.resultSetId ? (
          busy === "stage3" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> :
          <Stage3Panel project={project} dataset={dataset} resultSets={resultSets} annotationJobs={annotationJobs} resultSetId={workflow.stage2.resultSetId} initialStage3={workflow.stage3} initialStage2={workflow.stage2} sessionId={sessionId} onDone={(s3) => void onStage3(s3)} onRefresh={() => void onRefresh()} />
        ) : <InfoBox>请先在阶段 2 产出待评结果集。</InfoBox>
      )}

      {activeStage === 4 && (
        <div className="form-stack">
          {workflow.stage3?.runId ? (
            <>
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
            </>
          ) : <InfoBox>请先在阶段 3 发起执行。</InfoBox>}
        </div>
      )}
    </div>
  );
}