import { Fragment, memo, useEffect, useState } from "react";
import { ArrowRight, Check, ChevronRight, RefreshCw } from "lucide-react";
import type { Project } from "../types";
import { useEvalWorkflow } from "../useEvalWorkflow";
import EvalTablePanel from "./EvalTablePanel";
import SpecEditor from "./SpecEditor";
import ExecutionPanel from "./ExecutionPanel";
import InspectionPanel from "./InspectionPanel";
import ReportPanel from "./ReportPanel";
import { ErrorBox, Spinner } from "./ui";

export interface StageStatus {
  active: number;
  done: Record<1 | 2 | 3 | 4 | 5, boolean>;
}

export const STAGES = [
  { n: 1, title: "评测数据", desc: "上传或拉取已含待评内容的二维表" },
  { n: 2, title: "评测配置", desc: "编写标注维度与规则，形成宽表骨架" },
  { n: 3, title: "评测执行", desc: "选择 Agent 与模型发起评判，实时查看进度" },
  { n: 4, title: "评测抽检", desc: "随机抽样人工逐条判定，统计正确率" },
  { n: 5, title: "评测报告", desc: "AI 生成分析报告，数字可复现，支持下载" },
] as const;

const STAGE_GOALS = [
  "上传或拉取待评数据，选定本次评测使用的评测表。",
  "编写标注维度与规则并保存规范，确定宽表的标注列。",
  "确认评测表 × 规范组合，选择 Agent 与模型发起评判。",
  "随机抽样人工判定机器标注质量；此阶段可选，可跳过直接出报告。",
  "由 AI 基于真实指标生成分析报告，下载 Markdown / JSON / 宽表 CSV。",
] as const;

type StageNum = 1 | 2 | 3 | 4 | 5;

function WorkflowStepper({
  project,
  onProjectUpdated,
  onToast,
  focusStage,
  onStageStatus,
}: {
  project: Project;
  onProjectUpdated: (project: Project) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  focusStage?: { stage: number; seq: number } | null;
  onStageStatus?: (status: StageStatus) => void;
}) {
  const wf = useEvalWorkflow({ project, onProjectUpdated, onToast });
  const [activeStage, setActiveStage] = useState<number>(wf.workflow.stage || 1);

  useEffect(() => {
    if (!focusStage) return;
    setActiveStage(focusStage.stage);
    requestAnimationFrame(() => {
      document.getElementById(`workflow-step-${focusStage.stage}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusStage?.seq]);

  useEffect(() => {
    onStageStatus?.({ active: activeStage, done: wf.done });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeStage, wf.done[1], wf.done[2], wf.done[3], wf.done[4], wf.done[5], onStageStatus]);

  const pickStage = (n: number) => {
    setActiveStage(n);
    void wf.gotoStage(n);
  };

  const activeDone = wf.done[activeStage as StageNum];
  const nextStage = activeStage < 5 ? STAGES[activeStage] : null;
  const executionFinished = !!wf.currentExecution && ["succeeded", "cancelled", "failed"].includes(wf.currentExecution.status);

  return (
    <div className="form-stack">
      <div className="workflow-stepper" role="tablist" aria-label="评测阶段">
        {STAGES.map((s, i) => (
          <Fragment key={s.n}>
            {i > 0 && (
              <span className={`stepper-link ${wf.done[STAGES[i - 1].n as StageNum] ? "passed" : ""}`} aria-hidden="true">
                <ChevronRight size={13} />
              </span>
            )}
            <button
              id={`workflow-step-${s.n}`}
              type="button"
              role="tab"
              aria-selected={activeStage === s.n}
              className={`stepper-item ${activeStage === s.n ? "active" : ""} ${wf.done[s.n as StageNum] ? "done" : ""}`}
              title={s.desc}
              onClick={() => pickStage(s.n)}
            >
              <span className="stepper-num">{wf.done[s.n as StageNum] ? <Check size={13} /> : s.n}</span>
              <span className="stepper-title">{s.title}</span>
            </button>
          </Fragment>
        ))}
      </div>

      <div className="stage-goal">
        <div className="stage-goal-text">
          <strong>阶段 {activeStage} · {STAGES[activeStage - 1].title}</strong>
          <span>{STAGE_GOALS[activeStage - 1]}</span>
        </div>
        <div className="stage-goal-actions">
          {wf.busy && <Spinner size={14} />}
          {activeDone && nextStage && (
            <button className="btn btn-primary btn-sm" onClick={() => pickStage(nextStage.n)}>
              进入下一步：{nextStage.title} <ArrowRight size={13} />
            </button>
          )}
          {activeStage === 4 && !activeDone && executionFinished && (
            <button className="btn btn-outline btn-sm" onClick={() => pickStage(5)}>
              跳过抽检，生成报告 <ArrowRight size={13} />
            </button>
          )}
          <button className="btn btn-outline btn-sm" onClick={() => void wf.refresh()} disabled={wf.loading}>
            {wf.loading ? <Spinner size={13} /> : <RefreshCw size={13} />} 刷新
          </button>
        </div>
      </div>

      {wf.error && <ErrorBox>{wf.error}</ErrorBox>}

      {wf.loading ? (
        <div className="loading-row"><Spinner size={16} /> 正在加载评测工作流数据…</div>
      ) : (
        <>
          {activeStage === 1 && (
            <EvalTablePanel
              project={project}
              tables={wf.tables}
              selectedTableId={wf.workflow.evalTableId || null}
              onSelect={(table) => void wf.selectTable(table)}
              onCreated={(table) => {
                wf.upsertTable(table);
                void wf.selectTable(table);
                if (table.status === "ready") setActiveStage(2);
              }}
              onUpdated={wf.upsertTable}
              onDeleted={wf.removeTable}
              onToast={onToast}
            />
          )}

          {activeStage === 2 && (
            <SpecEditor
              project={project}
              table={wf.currentTable}
              specs={wf.specs}
              currentSpecId={wf.workflow.specId || null}
              onSelectSpec={(spec) => void wf.selectSpec(spec)}
              onSaved={(spec) => {
                wf.upsertSpec(spec);
                void wf.selectSpec(spec);
              }}
              onDeleted={wf.removeSpec}
              onToast={onToast}
            />
          )}

          {activeStage === 3 && (
            <ExecutionPanel
              project={project}
              table={wf.currentTable}
              spec={wf.currentSpec}
              executions={wf.executions}
              executionId={wf.workflow.executionId || null}
              executionConfig={wf.workflow.executionConfig || null}
              onSaveExecutionConfig={(cfg) => void wf.saveExecutionConfig(cfg)}
              onOpenStage={pickStage}
              onSelect={(exe) => void wf.selectExecution(exe)}
              onStarted={(exe) => void wf.startExecution(exe)}
              onUpdated={wf.upsertExecution}
              onDeleted={(id) => { wf.removeExecution(id); void wf.refresh(); }}
              onToast={onToast}
            />
          )}

          {activeStage === 4 && (
            <InspectionPanel
              project={project}
              execution={wf.currentExecution}
              executions={wf.executions}
              inspection={wf.inspection}
              onSelectExecution={(exe) => void wf.selectExecution(exe)}
              onInspectionChanged={() => void wf.reloadInspection()}
              onSaveInspectionConfig={(cfg) => void wf.saveInspectionConfig(cfg)}
              onToast={onToast}
            />
          )}

          {activeStage === 5 && (
            <ReportPanel
              project={project}
              execution={wf.currentExecution}
              executions={wf.executions}
              inspection={wf.inspection}
              reports={wf.reports}
              reportId={wf.workflow.reportId || null}
              onSelectExecution={(exe) => void wf.selectExecution(exe)}
              onSelectReport={(report) => void wf.selectReport(report)}
              onGenerated={(report) => void wf.generateReport(report)}
              onDeleted={(id) => void wf.removeReport(id)}
              onSaveReportConfig={(cfg) => void wf.saveReportConfig(cfg)}
              presets={wf.workflow.reportPresets || []}
              onSaveReportPreset={(p) => void wf.saveReportPreset(p)}
              onDeleteReportPreset={(id) => void wf.deleteReportPreset(id)}
              onToast={onToast}
            />
          )}
        </>
      )}
    </div>
  );
}

export default memo(WorkflowStepper);
