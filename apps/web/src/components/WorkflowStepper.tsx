import { useState } from "react";
import { Check, FileText, Play, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet } from "../types";
import { computeStaleness, rerunFrom, type WorkflowContext } from "../workflow";
import { AssetStagePanel } from "./AssetWizardModal";
import Stage2Panel from "./Stage2Panel";
import Stage3Panel from "./Stage3Panel";
import { ErrorBox, InfoBox, Spinner } from "./ui";

const STAGES = [
  { n: 1, title: "原始数据", desc: "导入资产并引用为数据集" },
  { n: 2, title: "处理方式", desc: "上传 / HTTP / Agent 产出结果" },
  { n: 3, title: "指标统计", desc: "模板指标或组合评估" },
  { n: 4, title: "汇总报告", desc: "生成并查看评测报告" },
];

export default function WorkflowStepper({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onOpenReport, onToast }: {
  project: Project;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  onRefresh: () => Promise<void>;
  onOpenReport: (payload: { runId: string; reportId: string }) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const workflow = project.workflow || {};
  const [activeStage, setActiveStage] = useState<number>(workflow.stage || 1);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stale = computeStaleness(workflow, datasets, resultSets, annotationJobs, runs);
  const dataset = datasets.find((d) => d.id === workflow.datasetId) || null;

  const persist = async (patch: Record<string, any>) => {
    await api.updateProjectWorkflow(project.id, patch);
    await onRefresh();
  };

  const ctx: WorkflowContext = { project, workflow, datasets, resultSets, annotationJobs, runs, persist, refresh: onRefresh };

  const rerun = async (stage: number) => {
    setBusy(`rerun-${stage}`);
    setError(null);
    try {
      await rerunFrom(stage, ctx);
      onToast("success", stage === 1 ? "整链重跑完成" : `阶段 ${stage} 及下游重跑完成`);
      setActiveStage(4);
    } catch (err: any) {
      setError(err?.message || "重跑失败");
      onToast("error", err?.message || "重跑失败");
    } finally {
      setBusy(null);
    }
  };

  const onAssetCreated = async (asset: any) => {
    setBusy("stage1");
    setError(null);
    try {
      const ds = await api.createDatasetFromAsset({ project_id: project.id, asset_id: asset.id, name: "引导数据集", reference_policy: "optional" });
      await persist({ assetId: asset.id, datasetId: ds.id, datasetChecksum: ds.checksum, stage: 1, updatedAt: new Date().toISOString() });
      onToast("success", `资产「${asset.name}」已引用为数据集`);
      setActiveStage(2);
    } catch (err: any) {
      setError(err?.message || "引用资产失败");
    } finally {
      setBusy(null);
    }
  };

  const onStage2 = async (stage2: Record<string, any>) => {
    setBusy("stage2");
    try {
      await persist({ stage2, stage: 2, updatedAt: new Date().toISOString() });
      setActiveStage(3);
    } catch (err: any) {
      setError(err?.message || "保存阶段 2 失败");
    } finally {
      setBusy(null);
    }
  };

  const onStage3 = async (stage3: Record<string, any>) => {
    setBusy("stage3");
    try {
      await persist({ stage3, stage: 3, updatedAt: new Date().toISOString() });
      setActiveStage(4);
    } catch (err: any) {
      setError(err?.message || "保存阶段 3 失败");
    } finally {
      setBusy(null);
    }
  };

  const generateReport = async () => {
    if (!workflow.stage3?.runId) { setError("请先完成阶段 3 评测"); return; }
    setBusy("stage4");
    setError(null);
    try {
      const report = await api.createReport({ project_id: project.id, kind: "run", run_id: workflow.stage3.runId });
      await persist({ stage4: { reportId: report.id }, stage: 4, updatedAt: new Date().toISOString() });
      onToast("success", "评测报告已生成");
    } catch (err: any) {
      setError(err?.message || "生成报告失败");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="form-stack">
      <div className="workflow-header">
        {STAGES.map((s) => (
          <button key={s.n} type="button" className={`workflow-step ${activeStage === s.n ? "active" : ""} ${stale[s.n as 1 | 2 | 3 | 4] ? "stale" : ""}`} onClick={() => setActiveStage(s.n)}>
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
          {dataset && <InfoBox>当前数据集：{dataset.name}（{dataset.row_count} 行）。重新导入资产会创建新数据集并标记下游 stale。</InfoBox>}
          {busy === "stage1" ? <div className="loading-row"><Spinner size={16} /> 正在引用资产…</div> : <AssetStagePanel onCreated={(asset) => void onAssetCreated(asset)} />}
        </div>
      )}

      {activeStage === 2 && (
        dataset ? (
          busy === "stage2" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> :
          <Stage2Panel project={project} dataset={dataset} resultSets={resultSets} annotationJobs={annotationJobs} onPick={(s2) => void onStage2(s2)} onRefresh={() => void onRefresh()} />
        ) : <InfoBox>请先在阶段 1 导入资产并引用为数据集。</InfoBox>
      )}

      {activeStage === 3 && (
        dataset && workflow.stage2?.resultSetId ? (
          busy === "stage3" ? <div className="loading-row"><Spinner size={16} /> 正在保存…</div> :
          <Stage3Panel project={project} dataset={dataset} resultSets={resultSets} annotationJobs={annotationJobs} resultSetId={workflow.stage2.resultSetId} onDone={(s3) => void onStage3(s3)} onRefresh={() => void onRefresh()} />
        ) : <InfoBox>请先在阶段 2 产出待评结果集。</InfoBox>
      )}

      {activeStage === 4 && (
        <div className="form-stack">
          {workflow.stage3?.runId ? (
            <>
              <div className="combination-toolbar">
                <span className="detail-note">评测运行 {workflow.stage3.runId}{workflow.stage4?.reportId ? ` · 报告 ${workflow.stage4.reportId}` : " · 尚未生成报告"}</span>
                <div className="report-toolbar-actions">
                  <button className="btn btn-primary btn-sm" onClick={() => void generateReport()} disabled={!!busy}>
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
            </>
          ) : <InfoBox>请先在阶段 3 发起评测。</InfoBox>}
        </div>
      )}
    </div>
  );
}