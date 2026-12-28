import { useState } from "react";
import { Play } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet } from "../types";
import {
  CombinationForm, MetricFormFields, dimensionsToPayload, draftsFromPlan,
  metricFormFromSpecs, metricFormToSpecs, newDimension, jobForResultSet,
  type DimensionDraft, type MetricFormState,
} from "./MetricConfig";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function Stage3Panel({ project, dataset, resultSets, annotationJobs, resultSetId, onDone, onRefresh }: {
  project: Project;
  dataset: Dataset;
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  resultSetId: string;
  onDone: (stage3: Record<string, any>, run: EvalRun) => void;
  onRefresh: () => void;
}) {
  const requiresCombination = dataset.reference_policy === "optional" || project.task_type === "structured";
  const [evaluationMode, setEvaluationMode] = useState<"standard" | "combination">(requiresCombination ? "combination" : "standard");
  const isCombination = requiresCombination || evaluationMode === "combination";
  const [metricForm, setMetricForm] = useState<MetricFormState>(() => metricFormFromSpecs(project.task_type, project.metric_specs));
  const [dimensions, setDimensions] = useState<DimensionDraft[]>(() => draftsFromPlan(project.task_type, project.combination_defaults) ?? [newDimension(project.task_type, project.metric_specs, 1)]);
  const [nextId, setNextId] = useState(2);
  const resultMetaFields = (resultSets.find((r) => r.id === resultSetId)?.provider_config?.metadata_fields as string[] | undefined) || [];
  const availableSlices = Array.from(new Set([...(dataset.metadata_available || []), ...resultMetaFields]));
  const [sliceFields, setSliceFields] = useState<string[]>(project.slice_fields || []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sourceOptions = resultSets.filter((rs) => rs.status === "ready");

  const toggleSlice = (field: string) => setSliceFields((prev) => prev.includes(field) ? prev.filter((f) => f !== field) : [...prev, field]);

  const submit = async () => {
    setError(null);
    let specs: any[];
    let combination: any;
    try {
      specs = isCombination ? [] : metricFormToSpecs(project.task_type, metricForm);
      combination = isCombination ? { dimensions: dimensionsToPayload(project.task_type, dimensions, availableSlices) } : undefined;
    } catch (err: any) {
      setError(err?.message || "指标配置无效");
      return;
    }
    setBusy(true);
    try {
      const run = await api.createRun({
        project_id: project.id, dataset_id: dataset.id, result_set_id: resultSetId,
        name: "引导评测", metric_specs: specs, combination,
        slice_fields: sliceFields.filter((f) => availableSlices.includes(f)),
      });
      let current = run;
      while (current.status === "queued" || current.status === "running") {
        await sleep(700);
        current = await api.run(run.id);
      }
      if (current.status !== "completed") throw new Error(current.error || "评测运行失败");
      const revisionSnapshot: Record<string, number> = {};
      if (combination) {
        for (const dim of combination.dimensions) {
          if (dim.annotation_source) {
            const job = jobForResultSet(annotationJobs, dim.annotation_source);
            if (job) revisionSnapshot[job.id] = job.revision;
          }
        }
      }
      onDone({ runId: current.id, combination: combination || null, revisionSnapshot, sliceFields }, current);
      onRefresh();
    } catch (err: any) {
      setError(err?.message || "发起评测失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="form-stack">
      <div className="field">
        <span className="field-label">评测模式</span>
        <div className="segmented">
          <button type="button" className={!isCombination ? "active" : ""} disabled={requiresCombination || busy} onClick={() => setEvaluationMode("standard")}>普通评测</button>
          <button type="button" className={isCombination ? "active" : ""} disabled={busy} onClick={() => setEvaluationMode("combination")}>组合评估</button>
        </div>
        {requiresCombination && <span className="field-hint">{project.task_type === "structured" ? "结构化任务须使用组合评估。" : "此数据集允许缺少参考值，须使用组合评估。"}</span>}
      </div>

      {isCombination ? (
        <CombinationForm
          task={project.task_type} specs={project.metric_specs} drafts={dimensions} onChange={setDimensions}
          onAdd={() => { setDimensions((prev) => [...prev, newDimension(project.task_type, project.metric_specs, nextId)]); setNextId((n) => n + 1); }}
          metadataFields={availableSlices} disabled={busy} sourceOptions={sourceOptions} annotationJobs={annotationJobs}
        />
      ) : (
        <div className="field"><span className="field-label">评测指标</span><MetricFormFields task={project.task_type} value={metricForm} onChange={setMetricForm} /></div>
      )}

      <div className="field">
        <span className="field-label">分桶字段</span>
        {availableSlices.length > 0 ? (
          <div className="chip-select">
            {availableSlices.map((field) => (
              <button key={field} type="button" className={`select-chip ${sliceFields.includes(field) ? "active" : ""}`} onClick={() => toggleSlice(field)} disabled={busy}>{field}</button>
            ))}
          </div>
        ) : <div className="field-hint">该数据集没有可用的 metadata 分桶字段。</div>}
      </div>

      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="modal-actions">
        <button className="btn btn-primary btn-sm" onClick={() => void submit()} disabled={busy}>
          {busy ? <Spinner size={14} /> : <Play size={14} />} {busy ? "正在评测…" : "发起评测"}
        </button>
      </div>
    </div>
  );
}