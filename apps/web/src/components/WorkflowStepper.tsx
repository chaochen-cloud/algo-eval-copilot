import { useEffect, useState } from "react";
import { Check, FileText, Play, RefreshCw } from "lucide-react";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet } from "../types";
import { useWorkflow } from "../useWorkflow";
import DatasetImportPanel from "./DatasetImportPanel";
import SeedBrowser from "./SeedBrowser";
import Stage2Panel from "./Stage2Panel";
import Stage3Panel from "./Stage3Panel";
import Stage4ConfigPanel from "./Stage4ConfigPanel";
import WideTablePanel from "./WideTablePanel";
import { ErrorBox, InfoBox, Spinner } from "./ui";

const STAGES = [
  { n: 1, title: "评测种子", desc: "导入项目数据集（上传 / HTTP）或选用历史种子" },
  { n: 2, title: "评测数据", desc: "上传被测系统输出 / 调用被测接口获取待评数据" },
  { n: 3, title: "评测配置", desc: "勾选评判作业或配置指标，发起执行生成宽表快照" },
  { n: 4, title: "汇总报告", desc: "配置报告结构并生成报告" },
];

export default function WorkflowStepper({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onOpenReport, onToast, focusStage, sessionId }: {
  project: Project;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  onRefresh: () => Promise<void>;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  focusStage?: { stage: number; seq: number } | null;
  sessionId?: string | null;
}) {
  const wf = useWorkflow({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onToast });
  const { workflow, stale, busy, error } = wf;
  const [activeStage, setActiveStage] = useState<number>(workflow.stage || 1);
  const [seedTab, setSeedTab] = useState<"history" | "import">(workflow.datasetId ? "history" : "import");
  const dataset = datasets.find((d) => d.id === workflow.datasetId) || null;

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

  const onDatasetImported = async (dataset: Dataset) => {
    if (await wf.onDatasetImported(dataset)) setActiveStage(2);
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
          {dataset && <InfoBox>当前种子数据集：{dataset.name}（{dataset.row_count} 行）。可在「历史种子」中直接选用已有数据集，或在「导入种子」重新导入；数据集变化会把下游标记 stale。</InfoBox>}
          <div className="segmented" role="tablist" aria-label="评测种子视图">
            <button type="button" role="tab" aria-selected={seedTab === "history"} className={seedTab === "history" ? "active" : ""} onClick={() => setSeedTab("history")}>历史种子</button>
            <button type="button" role="tab" aria-selected={seedTab === "import"} className={seedTab === "import" ? "active" : ""} onClick={() => setSeedTab("import")}>导入种子</button>
          </div>
          {seedTab === "history" ? (
            busy === "pick-seed" ? <div className="loading-row"><Spinner size={16} /> 正在选用种子…</div> : (
              <SeedBrowser
                datasets={datasets}
                currentDatasetId={workflow.datasetId}
                onPickSeed={(ds) => void wf.pickSeed(ds)}
                picking={busy === "pick-seed"}
                onRefresh={onRefresh}
              />
            )
          ) : busy === "stage1" ? (
            <div className="loading-row"><Spinner size={16} /> 正在导入数据集…</div>
          ) : (
            <DatasetImportPanel projectId={project.id} onDatasetImported={(ds) => void onDatasetImported(ds)} />
          )}
        </div>
      )}

      {activeStage === 2 && (
        dataset ? (
          busy === "stage2" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> :
          <Stage2Panel project={project} dataset={dataset} datasets={datasets} annotationJobs={annotationJobs} sessionId={sessionId} initial={workflow.stage2} onSaveConfig={wf.saveStage2Config} onPick={(s2) => void onStage2(s2)} onRefresh={() => void onRefresh()} />
        ) : <InfoBox>请先在阶段 1 导入或选用数据集。</InfoBox>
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
              <WideTablePanel run={runs.find((r) => r.id === workflow.stage3!.runId) ?? null} configDimensions={workflow.stage4?.reportConfig?.dimensions} />
              <Stage4ConfigPanel run={runs.find((r) => r.id === workflow.stage3!.runId) ?? null} initial={workflow.stage4?.reportConfig} onSave={wf.saveStage4Config} saving={busy === "save-stage4"} />
            </>
          ) : <InfoBox>请先在阶段 3 发起执行。</InfoBox>}
        </div>
      )}
    </div>
  );
}