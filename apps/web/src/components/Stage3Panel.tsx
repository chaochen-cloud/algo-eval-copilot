import { useState } from "react";
import { Play, Save } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet, Stage3JudgeJob } from "../types";
import { latestDerivedId, pollJob, stage3Fingerprint } from "../workflow";
import type { Stage3Config } from "../useWorkflow";
import { AnnotationStagePanel } from "./AnnotationJobModal";
import {
  CombinationForm, MetricFormFields, dimensionsToPayload, draftsFromPlan,
  metricFormFromSpecs, metricFormToSpecs, newDimension, jobForResultSet,
  type DimensionDraft, type MetricFormState,
} from "./MetricConfig";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function Stage3Panel({ project, dataset, resultSets, annotationJobs, resultSetId, onDone, onRefresh, initialStage3, initialStage2, onSaveConfig, sessionId }: {
  project: Project;
  dataset: Dataset;
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  resultSetId: string;
  onDone: (stage3: Record<string, any>, run: EvalRun) => void;
  onRefresh: () => void;
  initialStage3?: Record<string, any> | null;
  initialStage2?: Record<string, any> | null;
  onSaveConfig?: (config: Stage3Config) => Promise<void> | void;
  sessionId?: string | null;
}) {
  const requiresCombination = dataset.reference_policy === "optional" || project.task_type === "structured";
  const hasInitialCombination = !!initialStage3?.combination?.dimensions?.length;
  const [evaluationMode, setEvaluationMode] = useState<"standard" | "combination">(requiresCombination || hasInitialCombination ? "combination" : "standard");
  const isCombination = requiresCombination || evaluationMode === "combination";
  const [metricForm, setMetricForm] = useState<MetricFormState>(() => metricFormFromSpecs(project.task_type, initialStage3?.metricSpecs ?? project.metric_specs));
  const [dimensions, setDimensions] = useState<DimensionDraft[]>(() =>
    draftsFromPlan(project.task_type, initialStage3?.combination?.dimensions)
    ?? draftsFromPlan(project.task_type, project.combination_defaults)
    ?? [newDimension(project.task_type, project.metric_specs, 1)]);
  const [nextId, setNextId] = useState(2);
  const resultMetaFields = (resultSets.find((r) => r.id === resultSetId)?.provider_config?.metadata_fields as string[] | undefined) || [];
  const availableSlices = Array.from(new Set([...(dataset.metadata_available || []), ...resultMetaFields]));
  const [sliceFields, setSliceFields] = useState<string[]>(initialStage3?.sliceFields ?? project.slice_fields ?? []);
  const [runName, setRunName] = useState<string>(initialStage3?.name ?? "");
  const [judgeJobIds, setJudgeJobIds] = useState<string[]>(() => {
    const ids = ((initialStage3?.judgeJobs as Stage3JudgeJob[] | null | undefined) ?? []).map((j) => j.jobId);
    if (ids.length) return ids;
    return initialStage2?.judgeJobId ? [initialStage2.judgeJobId] : [];
  });
  const [configTab, setConfigTab] = useState<"mode" | "jobs">("mode");
  const [busy, setBusy] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sourceOptions = resultSets.filter((rs) => rs.status === "ready");
  const judgeOptions = annotationJobs.filter((j) => j.mode === "judge");

  const toggleSlice = (field: string) => setSliceFields((prev) => prev.includes(field) ? prev.filter((f) => f !== field) : [...prev, field]);
  const toggleJudgeJob = (jobId: string) => setJudgeJobIds((prev) => prev.includes(jobId) ? prev.filter((id) => id !== jobId) : [...prev, jobId]);

  const judgeJobsPayload = (): Stage3JudgeJob[] => judgeJobIds.map((jobId) => {
    const job = annotationJobs.find((j) => j.id === jobId);
    return { jobId, resultSetId: (job && latestDerivedId(job)) || null };
  });

  const buildPayload = () => {
    const specs = isCombination ? [] : metricFormToSpecs(project.task_type, metricForm);
    const combination = isCombination ? { dimensions: dimensionsToPayload(project.task_type, dimensions, availableSlices) } : undefined;
    return { specs, combination };
  };

  const saveConfig = async () => {
    if (!onSaveConfig) return;
    setError(null);
    let payload: ReturnType<typeof buildPayload>;
    try {
      payload = buildPayload();
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    setSavingConfig(true);
    try {
      await onSaveConfig({ metricSpecs: payload.specs, combination: payload.combination ?? null, sliceFields, judgeJobs: judgeJobIds.length ? judgeJobsPayload() : null, name: runName.trim() || null });
    } catch (err: any) {
      setError(err?.message || "保存配置失败");
    } finally {
      setSavingConfig(false);
    }
  };

  const run = async () => {
    setError(null);
    let payload: ReturnType<typeof buildPayload>;
    try {
      payload = buildPayload();
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    const { specs } = payload;
    let combination = payload.combination;
    setBusy(true);
    try {
      const executedJudgeJobs: Stage3JudgeJob[] = [];
      const updatedJobs = new Map<string, AnnotationJob>();
      for (const jobId of judgeJobIds) {
        await api.runAnnotation(jobId);
        const job = await pollJob(jobId);
        updatedJobs.set(jobId, job);
        executedJudgeJobs.push({ jobId, resultSetId: latestDerivedId(job) ?? null });
      }
      if (combination) {
        combination = {
          dimensions: combination.dimensions.map((dim: any) => {
            if (!dim.annotation_source) return dim;
            const job = jobForResultSet(annotationJobs, dim.annotation_source);
            const updated = job ? updatedJobs.get(job.id) : undefined;
            const derived = updated ? latestDerivedId(updated) : undefined;
            return derived ? { ...dim, annotation_source: derived } : dim;
          }),
        };
      }
      const run = await api.createRun({
        project_id: project.id, dataset_id: dataset.id, result_set_id: resultSetId,
        name: runName.trim() || "引导评测", metric_specs: specs, combination,
        slice_fields: sliceFields.filter((f) => availableSlices.includes(f)),
        session_id: sessionId || undefined,
      });
      let current = run;
      while (current.status === "queued" || current.status === "running") {
        await sleep(700);
        current = await api.run(run.id);
      }
      if (current.status !== "completed") throw new Error(current.error || "评测运行失败");
      const revisionSnapshot: Record<string, number> = {};
      for (const [jobId, job] of updatedJobs) revisionSnapshot[jobId] = job.revision;
      if (combination) {
        for (const dim of combination.dimensions) {
          if (dim.annotation_source) {
            const job = jobForResultSet(annotationJobs, dim.annotation_source);
            if (job) revisionSnapshot[job.id] = updatedJobs.get(job.id)?.revision ?? job.revision;
          }
        }
      }
      const judgeJobs = executedJudgeJobs.length ? executedJudgeJobs : null;
      const fingerprint = stage3Fingerprint({ metricSpecs: specs, combination: combination ?? null, sliceFields, judgeJobs });
      onDone({ runId: current.id, name: runName.trim() || null, combination: combination || null, revisionSnapshot, sliceFields, metricSpecs: specs, judgeJobs, configFingerprint: fingerprint, appliedFingerprint: fingerprint }, current);
      onRefresh();
    } catch (err: any) {
      setError(err?.message || "发起执行失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="form-stack">
      <Field label="运行名称（可选）" hint="留空使用「引导评测」；重跑此阶段时沿用已保存的名称。">
        <input className="input" value={runName} onChange={(e) => setRunName(e.target.value)} placeholder="例如：候选 v2.0 评测" disabled={busy || savingConfig} />
      </Field>
      <div className="segmented" role="tablist" aria-label="评测配置视图">
        <button type="button" role="tab" aria-selected={configTab === "mode"} className={configTab === "mode" ? "active" : ""} onClick={() => setConfigTab("mode")}>评测模式</button>
        <button type="button" role="tab" aria-selected={configTab === "jobs"} className={configTab === "jobs" ? "active" : ""} onClick={() => setConfigTab("jobs")}>评判作业{judgeJobIds.length ? ` · 已选 ${judgeJobIds.length}` : ""}</button>
      </div>

      {configTab === "jobs" && (
        <div className="form-stack">
          <InfoBox>在此创建 / 运行 judge 评判作业并勾选参与执行的作业。「发起执行」会先顺序运行选中的评判作业，再发起组合统计；组合维度的标注来源自动指向最新派生集。</InfoBox>
          <div className="field">
            <span className="field-label">参与执行的评判作业</span>
            {judgeOptions.length > 0 ? (
              <div className="chip-select">
                {judgeOptions.map((job) => (
                  <button key={job.id} type="button" className={`select-chip ${judgeJobIds.includes(job.id) ? "active" : ""}`} onClick={() => toggleJudgeJob(job.id)} disabled={busy || savingConfig}>
                    {job.name} · 修订 {job.revision}
                  </button>
                ))}
              </div>
            ) : <div className="field-hint">还没有 judge 评判作业，可在下方创建。</div>}
          </div>
          <AnnotationStagePanel project={project} dataset={dataset} resultSets={sourceOptions} onChanged={onRefresh} />
        </div>
      )}

      {configTab === "mode" && (
        <div className="form-stack">
          <div className="field">
            <span className="field-label">评测模式</span>
            <div className="segmented">
              <button type="button" className={!isCombination ? "active" : ""} disabled={requiresCombination || busy || savingConfig} onClick={() => setEvaluationMode("standard")}>普通评测</button>
              <button type="button" className={isCombination ? "active" : ""} disabled={busy || savingConfig} onClick={() => setEvaluationMode("combination")}>组合评估</button>
            </div>
            {requiresCombination && <span className="field-hint">{project.task_type === "structured" ? "结构化任务须使用组合评估。" : "此数据集允许缺少参考值，须使用组合评估。"}</span>}
          </div>

          {isCombination ? (
            <CombinationForm
              task={project.task_type} specs={project.metric_specs} drafts={dimensions} onChange={setDimensions}
              onAdd={() => { setDimensions((prev) => [...prev, newDimension(project.task_type, project.metric_specs, nextId)]); setNextId((n) => n + 1); }}
              metadataFields={availableSlices} disabled={busy || savingConfig} sourceOptions={sourceOptions} annotationJobs={annotationJobs}
              onCreateJob={() => setConfigTab("jobs")}
            />
          ) : (
            <div className="field"><span className="field-label">评测指标</span><MetricFormFields task={project.task_type} value={metricForm} onChange={setMetricForm} /></div>
          )}

          <div className="field">
            <span className="field-label">分桶字段</span>
            {availableSlices.length > 0 ? (
              <div className="chip-select">
                {availableSlices.map((field) => (
                  <button key={field} type="button" className={`select-chip ${sliceFields.includes(field) ? "active" : ""}`} onClick={() => toggleSlice(field)} disabled={busy || savingConfig}>{field}</button>
                ))}
              </div>
            ) : <div className="field-hint">该数据集没有可用的 metadata 分桶字段。</div>}
          </div>
        </div>
      )}

      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="modal-actions">
        {onSaveConfig && (
          <button className="btn btn-outline btn-sm" onClick={() => void saveConfig()} disabled={busy || savingConfig}>
            {savingConfig ? <Spinner size={14} /> : <Save size={14} />} 保存配置
          </button>
        )}
        <button className="btn btn-primary btn-sm" onClick={() => void run()} disabled={busy || savingConfig}>
          {busy ? <Spinner size={14} /> : <Play size={14} />} {busy ? "正在执行评判与评测…" : "发起执行"}
        </button>
      </div>
      {onSaveConfig && <span className="field-hint">保存配置只记录设置，不发起执行；与已执行配置不同时本阶段及报告标记 stale，需手动重跑。</span>}
    </div>
  );
}
