import { useState } from "react";
import { Play, Save } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet, Stage3JudgeJob } from "../types";
import { pollJob, stage3Fingerprint } from "../workflow";
import type { Stage3Config } from "../useWorkflow";
import { AnnotationStagePanel } from "./AnnotationJobModal";
import { MetricFormFields, metricFormFromSpecs, metricFormToSpecs, type MetricFormState } from "./MetricConfig";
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
  const requiresSnapshot = dataset.reference_policy === "optional" || project.task_type === "structured";
  const [evaluationMode, setEvaluationMode] = useState<"standard" | "snapshot">(requiresSnapshot ? "snapshot" : "standard");
  const isSnapshot = requiresSnapshot || evaluationMode === "snapshot";
  const [metricForm, setMetricForm] = useState<MetricFormState>(() => metricFormFromSpecs(project.task_type, initialStage3?.metricSpecs ?? project.metric_specs));
  const [selectedJobIds, setSelectedJobIds] = useState<string[]>(() => {
    const ids = initialStage3?.annotationJobs as string[] | null | undefined;
    if (ids?.length) return ids;
    const legacy = ((initialStage3?.judgeJobs as Stage3JudgeJob[] | null | undefined) ?? []).map((j) => j.jobId);
    if (legacy.length) return legacy;
    return initialStage2?.judgeJobId ? [initialStage2.judgeJobId] : [];
  });
  const resultMetaFields = (resultSets.find((r) => r.id === resultSetId)?.provider_config?.metadata_fields as string[] | undefined) || [];
  const availableSlices = Array.from(new Set([...(dataset.metadata_available || []), ...resultMetaFields]));
  const [sliceFields, setSliceFields] = useState<string[]>(initialStage3?.sliceFields ?? project.slice_fields ?? []);
  const [runName, setRunName] = useState<string>(initialStage3?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sourceOptions = resultSets.filter((rs) => rs.status === "ready");
  const judgeOptions = annotationJobs.filter((j) => j.mode === "judge" && j.dataset_id === dataset.id);

  const toggleSlice = (field: string) => setSliceFields((prev) => prev.includes(field) ? prev.filter((f) => f !== field) : [...prev, field]);
  const toggleJob = (jobId: string) => setSelectedJobIds((prev) => prev.includes(jobId) ? prev.filter((id) => id !== jobId) : [...prev, jobId]);

  const buildSpecs = () => (isSnapshot ? [] : metricFormToSpecs(project.task_type, metricForm));

  const saveConfig = async () => {
    if (!onSaveConfig) return;
    setError(null);
    let specs: ReturnType<typeof buildSpecs>;
    try {
      specs = buildSpecs();
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    setSavingConfig(true);
    try {
      await onSaveConfig({ metricSpecs: specs, annotationJobs: isSnapshot ? selectedJobIds : [], sliceFields, name: runName.trim() || null });
    } catch (err: any) {
      setError(err?.message || "保存配置失败");
    } finally {
      setSavingConfig(false);
    }
  };

  const run = async () => {
    setError(null);
    let specs: ReturnType<typeof buildSpecs>;
    try {
      specs = buildSpecs();
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    if (isSnapshot && !selectedJobIds.length) {
      setError("请至少勾选一个评判作业");
      return;
    }
    setBusy(true);
    try {
      const revisionSnapshot: Record<string, number> = {};
      if (isSnapshot) {
        for (const jobId of selectedJobIds) {
          const job = annotationJobs.find((j) => j.id === jobId);
          if (!job) throw new Error(`评判作业不存在: ${jobId}`);
          if (job.annotator_type === "agent") {
            await api.runAnnotation(jobId);
            const updated = await pollJob(jobId);
            revisionSnapshot[jobId] = updated.revision;
          }
        }
      }
      const run = await api.createRun({
        project_id: project.id, dataset_id: dataset.id, result_set_id: resultSetId,
        name: runName.trim() || "引导评测", metric_specs: specs,
        annotation_jobs: isSnapshot ? selectedJobIds : undefined,
        slice_fields: sliceFields.filter((f) => availableSlices.includes(f)),
        session_id: sessionId || undefined,
      });
      let current = run;
      while (current.status === "queued" || current.status === "running") {
        await sleep(700);
        current = await api.run(run.id);
      }
      if (current.status !== "completed") throw new Error(current.error || "评测运行失败");
      const annotationJobsCfg = isSnapshot ? selectedJobIds : [];
      const fingerprint = stage3Fingerprint({ metricSpecs: specs, annotationJobs: annotationJobsCfg, sliceFields });
      onDone({ runId: current.id, name: runName.trim() || null, annotationJobs: annotationJobsCfg, combination: null, judgeJobs: null, revisionSnapshot, sliceFields, metricSpecs: specs, configFingerprint: fingerprint, appliedFingerprint: fingerprint }, current);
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
      <div className="field">
        <span className="field-label">评测方式</span>
        <div className="segmented">
          <button type="button" className={!isSnapshot ? "active" : ""} disabled={requiresSnapshot || busy || savingConfig} onClick={() => setEvaluationMode("standard")}>普通评测</button>
          <button type="button" className={isSnapshot ? "active" : ""} disabled={busy || savingConfig} onClick={() => setEvaluationMode("snapshot")}>宽表快照</button>
        </div>
        {requiresSnapshot && <span className="field-hint">{project.task_type === "structured" ? "结构化任务须使用评判作业生成宽表快照。" : "此数据集允许缺少参考值，须使用评判作业生成宽表快照。"}</span>}
      </div>

      {isSnapshot ? (
        <div className="form-stack">
          <InfoBox>每个评判作业产出一列评分：agent 作业在「发起执行」时先重跑取最新修订，human 作业保持待评、运行后在详情回填。宽表快照冻结各列评分，报告时再调整统计口径。</InfoBox>
          <div className="field">
            <span className="field-label">参与执行的评判作业</span>
            {judgeOptions.length > 0 ? (
              <div className="chip-select">
                {judgeOptions.map((job) => (
                  <button key={job.id} type="button" className={`select-chip ${selectedJobIds.includes(job.id) ? "active" : ""}`} onClick={() => toggleJob(job.id)} disabled={busy || savingConfig}>
                    {job.name} · {job.annotator_type === "human" ? "人工" : "机评"} · 修订 {job.revision}
                  </button>
                ))}
              </div>
            ) : <div className="field-hint">还没有 judge 评判作业，可在下方创建。</div>}
          </div>
          <AnnotationStagePanel project={project} dataset={dataset} resultSets={sourceOptions} onChanged={onRefresh} />
        </div>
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

      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="modal-actions">
        {onSaveConfig && (
          <button className="btn btn-outline btn-sm" onClick={() => void saveConfig()} disabled={busy || savingConfig}>
            {savingConfig ? <Spinner size={14} /> : <Save size={14} />} 保存配置
          </button>
        )}
        <button className="btn btn-primary btn-sm" onClick={() => void run()} disabled={busy || savingConfig}>
          {busy ? <Spinner size={14} /> : <Play size={14} />} {busy ? "正在重跑作业并生成快照…" : "发起执行"}
        </button>
      </div>
      {onSaveConfig && <span className="field-hint">保存配置只记录设置，不发起执行；与已执行配置不同时本阶段及报告标记 stale，需手动重跑。</span>}
    </div>
  );
}