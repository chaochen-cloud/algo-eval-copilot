import { useState } from "react";
import { api } from "./api";
import type { AnnotationJob, Dataset, EvalRun, Project, ReportConfig, ResultSet, Stage3JudgeJob } from "./types";
import { computeStaleness, rerunFrom, stage2Fingerprint, stage3Fingerprint, stage4Fingerprint, type WorkflowContext } from "./workflow";

export interface Stage3Config {
  metricSpecs?: any[] | null;
  combination?: any;
  sliceFields?: string[] | null;
  judgeJobs?: Stage3JudgeJob[] | null;
  name?: string | null;
}

export function useWorkflow({ project, datasets, resultSets, annotationJobs, runs, onRefresh, onToast }: {
  project: Project;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  onRefresh: () => Promise<void>;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const workflow = project.workflow || {};
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stale = computeStaleness(workflow, datasets, resultSets, annotationJobs, runs);

  const persist = async (patch: Record<string, any>) => {
    await api.updateProjectWorkflow(project.id, patch);
    await onRefresh();
  };

  const ctx: WorkflowContext = { project, workflow, datasets, resultSets, annotationJobs, runs, persist, refresh: onRefresh };

  const rerun = async (stage: number): Promise<boolean> => {
    setBusy(`rerun-${stage}`);
    setError(null);
    try {
      await rerunFrom(stage, ctx);
      onToast("success", stage === 1 ? "整链重跑完成" : `阶段 ${stage} 及下游重跑完成`);
      return true;
    } catch (err: any) {
      setError(err?.message || "重跑失败");
      onToast("error", err?.message || "重跑失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const onAssetCreated = async (asset: any): Promise<boolean> => {
    setBusy("stage1");
    setError(null);
    try {
      const ds = await api.createDatasetFromAsset({ project_id: project.id, asset_id: asset.id, name: "引导数据集", reference_policy: "optional" });
      await persist({ assetId: asset.id, datasetId: ds.id, datasetChecksum: ds.checksum, stage: 1, updatedAt: new Date().toISOString() });
      onToast("success", `资产「${asset.name}」已引用为数据集`);
      return true;
    } catch (err: any) {
      setError(err?.message || "引用资产失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const pickSeed = async (dataset: Dataset): Promise<boolean> => {
    setBusy("pick-seed");
    setError(null);
    try {
      const seed = { assetId: dataset.asset_id ?? null, datasetId: dataset.id, datasetChecksum: dataset.checksum };
      await persist({ stage1: seed, ...seed, stage: Math.max(workflow.stage || 0, 1), updatedAt: new Date().toISOString() });
      onToast("success", `已选用历史数据集「${dataset.name}」作为评测种子，未重新导入`);
      return true;
    } catch (err: any) {
      setError(err?.message || "选用种子失败");
      onToast("error", err?.message || "选用种子失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const onStage2 = async (stage2: Record<string, any>): Promise<boolean> => {
    setBusy("stage2");
    setError(null);
    try {
      const fingerprint = stage2Fingerprint(stage2.config) ?? workflow.stage2?.configFingerprint ?? null;
      const merged = { ...(workflow.stage2 || {}), ...stage2, configFingerprint: fingerprint, appliedFingerprint: fingerprint };
      await persist({ stage2: merged, stage: 2, updatedAt: new Date().toISOString() });
      return true;
    } catch (err: any) {
      setError(err?.message || "保存阶段 2 失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const onStage3 = async (stage3: Record<string, any>): Promise<boolean> => {
    setBusy("stage3");
    setError(null);
    try {
      await persist({ stage3: { ...(workflow.stage3 || {}), ...stage3 }, stage: 3, updatedAt: new Date().toISOString() });
      return true;
    } catch (err: any) {
      setError(err?.message || "保存阶段 3 失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const generateReport = async (): Promise<boolean> => {
    if (!workflow.stage3?.runId) { setError("请先完成阶段 3 评测"); return false; }
    setBusy("stage4");
    setError(null);
    try {
      const reportConfig = workflow.stage4?.reportConfig ?? null;
      const fp4 = workflow.stage4?.configFingerprint ?? stage4Fingerprint(reportConfig);
      const report = await api.createReport({ project_id: project.id, kind: "run", run_id: workflow.stage3.runId, config: reportConfig });
      await persist({ stage4: { ...(workflow.stage4 || {}), reportId: report.id, reportConfig, configFingerprint: fp4, appliedFingerprint: fp4 }, stage: 4, updatedAt: new Date().toISOString() });
      onToast("success", "评测报告已生成");
      return true;
    } catch (err: any) {
      setError(err?.message || "生成报告失败");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const saveStage2Config = async (config: Record<string, any>): Promise<void> => {
    setBusy("save-stage2");
    setError(null);
    try {
      const merged = { ...(workflow.stage2 || {}), config, configFingerprint: stage2Fingerprint(config) };
      await persist({ stage2: merged, updatedAt: new Date().toISOString() });
      onToast("success", "阶段 2 设置已保存；与已执行配置不同时下游标记 stale，需手动重跑");
    } catch (err: any) {
      setError(err?.message || "保存阶段 2 设置失败");
      onToast("error", err?.message || "保存阶段 2 设置失败");
    } finally {
      setBusy(null);
    }
  };

  const saveStage3Config = async (config: Stage3Config): Promise<void> => {
    setBusy("save-stage3");
    setError(null);
    try {
      const merged = { ...(workflow.stage3 || {}), ...config, configFingerprint: stage3Fingerprint(config) };
      await persist({ stage3: merged, updatedAt: new Date().toISOString() });
      onToast("success", "阶段 3 设置已保存；与已执行配置不同时本阶段及报告标记 stale，需手动重跑");
    } catch (err: any) {
      setError(err?.message || "保存阶段 3 设置失败");
      onToast("error", err?.message || "保存阶段 3 设置失败");
    } finally {
      setBusy(null);
    }
  };

  const saveStage4Config = async (config: ReportConfig | null): Promise<void> => {
    setBusy("save-stage4");
    setError(null);
    try {
      const merged = { ...(workflow.stage4 || {}), reportConfig: config, configFingerprint: stage4Fingerprint(config) };
      await persist({ stage4: merged, updatedAt: new Date().toISOString() });
      onToast("success", "报告配置已保存；与已生成报告的配置不同时阶段 4 标记 stale，需重新生成报告");
    } catch (err: any) {
      setError(err?.message || "保存报告配置失败");
      onToast("error", err?.message || "保存报告配置失败");
    } finally {
      setBusy(null);
    }
  };

  return {
    workflow, stale, busy, error, setError, persist, ctx,
    rerun, onAssetCreated, pickSeed, onStage2, onStage3, generateReport,
    saveStage2Config, saveStage3Config, saveStage4Config,
  };
}