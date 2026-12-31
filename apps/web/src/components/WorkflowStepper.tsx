import { useEffect, useState } from "react";
import { Check, RefreshCw } from "lucide-react";
import type { Project } from "../types";
import { useEvalWorkflow } from "../useEvalWorkflow";
import EvalTablePanel from "./EvalTablePanel";
import SpecEditor from "./SpecEditor";
import ExecutionPanel from "./ExecutionPanel";
import InspectionPanel from "./InspectionPanel";
import ReportPanel from "./ReportPanel";
import { ErrorBox, Spinner } from "./ui";

const STAGES = [
  { n: 1, title: "评测数据", desc: "上传或拉取已含待评内容的二维表" },
  { n: 2, title: "评测配置", desc: "编写标注维度与规则，形成宽表骨架" },
  { n: 3, title: "评测执行", desc: "选择 Agent 与模型发起评判，实时查看进度" },
  { n: 4, title: "评测抽检", desc: "随机抽样人工逐条判定，统计正确率" },
  { n: 5, title: "评测报告", desc: "配置度量与分桶，生成并下载报告" },
];

export default function WorkflowStepper({
  project,
  onProjectUpdated,
  onToast,
  focusStage,
}: {
  project: Project;
  onProjectUpdated: (project: Project) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  focusStage?: { stage: number; seq: number } | null;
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

  const pickStage = (n: number) => {
    setActiveStage(n);
    void wf.gotoStage(n);
  };

  return (
    <div className="form-stack">
      <div className="workflow-header">
        {STAGES.map((s) => (
          <button
            key={s.n}
            id={`workflow-step-${s.n}`}
            type="button"
            className={`workflow-step ${activeStage === s.n ? "active" : ""} ${wf.done[s.n as 1 | 2 | 3 | 4 | 5] ? "done" : ""}`}
            onClick={() => pickStage(s.n)}
          >
            <span className="workflow-step-num">{wf.done[s.n as 1 | 2 | 3 | 4 | 5] ? <Check size={13} /> : s.n}</span>
            <span className="workflow-step-text"><strong>{s.title}</strong><em>{s.desc}</em></span>
          </button>
        ))}
      </div>

      <div className="combination-toolbar">
        <span className="detail-note">阶段 {activeStage} · {STAGES[activeStage - 1].desc}</span>
        <div className="report-toolbar-actions">
          {wf.busy && <Spinner size={14} />}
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
              specs={wf.specs}
              tables={wf.tables}
              executionConfig={wf.workflow.executionConfig || null}
              onSaveExecutionConfig={(cfg) => void wf.saveExecutionConfig(cfg)}
              onSelectSpec={(spec) => void wf.selectSpec(spec)}
              onSelectTable={(t) => void wf.selectTable(t)}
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
              onToast={onToast}
            />
          )}
        </>
      )}
    </div>
  );
}