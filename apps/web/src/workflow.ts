import { api } from "./api";
import type { AnnotationJob, Dataset, EvalRun, Project, ProjectWorkflow, ReportConfig, ResultSet, Stage3JudgeJob } from "./types";

export interface WorkflowContext {
  project: Project;
  workflow: ProjectWorkflow;
  datasets: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  runs: EvalRun[];
  persist: (patch: Record<string, any>) => Promise<void>;
  refresh: () => Promise<void>;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function jobForResultSet(jobs: AnnotationJob[], resultSetId: string): AnnotationJob | undefined {
  return jobs.find((job) => job.revisions.some((rev) => rev.result_set_id === resultSetId));
}

export function latestDerivedId(job: AnnotationJob): string | undefined {
  return job.revisions.length ? job.revisions[job.revisions.length - 1].result_set_id : undefined;
}

export interface Staleness {
  1: boolean;
  2: boolean;
  3: boolean;
  4: boolean;
}

function stableStringify(value: any): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "null";
  if (Array.isArray(value)) return `[${value.map((v) => stableStringify(v)).join(",")}]`;
  const keys = Object.keys(value).sort();
  return `{${keys.map((k) => `${JSON.stringify(k)}:${stableStringify(value[k])}`).join(",")}}`;
}

export function stage2Fingerprint(config: Record<string, any> | null | undefined): string | null {
  return config ? stableStringify(config) : null;
}

export function stage3Fingerprint(input: { metricSpecs?: any[] | null; combination?: any; sliceFields?: string[] | null; judgeJobs?: Stage3JudgeJob[] | null }): string {
  return stableStringify({
    metricSpecs: input.metricSpecs ?? [],
    combination: input.combination ?? null,
    sliceFields: input.sliceFields ?? [],
    judgeJobs: (input.judgeJobs ?? []).map((j) => j.jobId).sort(),
  });
}

export function stage4Fingerprint(config: ReportConfig | null | undefined): string {
  return stableStringify(config ?? null);
}

export function computeStaleness(
  workflow: ProjectWorkflow | null | undefined,
  datasets: Dataset[],
  resultSets: ResultSet[],
  annotationJobs: AnnotationJob[],
  runs: EvalRun[],
): Staleness {
  const stale: Staleness = { 1: false, 2: false, 3: false, 4: false };
  if (!workflow || !workflow.datasetId) return stale;
  const dataset = datasets.find((d) => d.id === workflow.datasetId);
  stale[1] = !dataset || (workflow.datasetChecksum != null && dataset.checksum !== workflow.datasetChecksum);

  const stage2 = workflow.stage2;
  if (stage2) {
    const rs = resultSets.find((r) => r.id === stage2.resultSetId);
    let jobStale = false;
    if ((stage2.kind === "judge" || stage2.kind === "generate") && stage2.jobId) {
      const job = annotationJobs.find((j) => j.id === stage2.jobId);
      jobStale = !job || (stage2.annotationRevision != null && job.revision !== stage2.annotationRevision);
    }
    const configChanged = stage2.configFingerprint != null && stage2.configFingerprint !== stage2.appliedFingerprint;
    stale[2] = stale[1] || !rs || rs.status === "failed" || rs.dataset_id !== workflow.datasetId || jobStale || configChanged;
  } else {
    stale[2] = stale[1];
  }

  const stage3 = workflow.stage3;
  if (stage3) {
    const run = runs.find((r) => r.id === stage3.runId);
    let sourceStale = false;
    const snapshot = stage3.revisionSnapshot || {};
    for (const [dimId, rev] of Object.entries(snapshot)) {
      const job = annotationJobs.find((j) => j.id === dimId || j.revisions.some((r) => r.result_set_id === dimId));
      if (job && typeof rev === "number" && job.revision !== rev) sourceStale = true;
    }
    const configChanged = stage3.configFingerprint != null && stage3.configFingerprint !== stage3.appliedFingerprint;
    let judgeStale = false;
    for (const jj of stage3.judgeJobs ?? []) {
      const job = annotationJobs.find((j) => j.id === jj.jobId);
      if (!job) { judgeStale = true; continue; }
      const snapRev = snapshot[jj.jobId];
      if (typeof snapRev === "number" && job.revision !== snapRev) judgeStale = true;
    }
    stale[3] = stale[2] || !run || run.status === "failed" || run.dataset_id !== workflow.datasetId || sourceStale || judgeStale || configChanged;
  } else {
    stale[3] = stale[2];
  }

  const stage4 = workflow.stage4;
  const reportConfigChanged = stage4?.configFingerprint != null && stage4.configFingerprint !== stage4.appliedFingerprint;
  stale[4] = stale[3] || !stage4?.reportId || reportConfigChanged;
  return stale;
}

async function pollResult(rsId: string): Promise<ResultSet> {
  let rs = await api.result(rsId);
  while (rs.status !== "ready" && rs.status !== "failed") {
    await sleep(600);
    rs = await api.result(rsId);
  }
  if (rs.status !== "ready") throw new Error(rs.error || "结果集准备失败");
  return rs;
}

export async function pollJob(jobId: string): Promise<AnnotationJob> {
  let job = await api.annotation(jobId);
  while (job.status === "running" || job.status === "pending") {
    await sleep(700);
    job = await api.annotation(jobId);
  }
  if (job.status !== "ready") throw new Error(job.error || "标注作业运行失败");
  return job;
}

async function pollRun(runId: string): Promise<EvalRun> {
  let run = await api.run(runId);
  while (run.status === "queued" || run.status === "running") {
    await sleep(700);
    run = await api.run(runId);
  }
  if (run.status !== "completed") throw new Error(run.error || "评测运行失败");
  return run;
}

export async function rerunFrom(stage: number, ctx: WorkflowContext): Promise<void> {
  const { project, workflow } = ctx;
  let datasetId = workflow.datasetId || null;
  let datasetChecksum = workflow.datasetChecksum || null;
  let stage2 = { ...(workflow.stage2 || {}) } as Record<string, any>;
  let resultSetId = stage2.resultSetId || null;
  let runId = workflow.stage3?.runId || null;

  if (stage <= 1) {
    const existing = workflow.datasetId ? ctx.datasets.find((d) => d.id === workflow.datasetId) : null;
    if (existing) {
      datasetId = existing.id;
      datasetChecksum = existing.checksum;
    } else {
      if (!workflow.assetId) throw new Error("缺少资产 ID，无法重建数据集");
      const dataset = await api.createDatasetFromAsset({
        project_id: project.id, asset_id: workflow.assetId,
        name: "引导数据集", reference_policy: "optional",
      });
      datasetId = dataset.id;
      datasetChecksum = dataset.checksum;
    }
    await ctx.persist({ datasetId, datasetChecksum, stage: Math.max(workflow.stage || 1, 1), updatedAt: new Date().toISOString() });
    await ctx.refresh();
  }

  if (stage <= 2) {
    if (!datasetId) throw new Error("缺少数据集，无法产出结果");
    const kind = stage2.kind || "upload";
    if (kind === "generate" || kind === "judge") {
      if (!stage2.jobId) throw new Error("缺少标注作业 ID");
      await api.runAnnotation(stage2.jobId);
      const job = await pollJob(stage2.jobId);
      resultSetId = latestDerivedId(job) || null;
      stage2 = { ...stage2, resultSetId, annotationRevision: job.revision };
    } else if (kind === "http") {
      const config = stage2.config;
      if (!config?.url) throw new Error("缺少 HTTP 配置，无法重跑");
      const rs = await api.createResult({ project_id: project.id, dataset_id: datasetId, name: stage2.name || "引导 HTTP 结果", task_type: project.task_type, provider_type: "http", provider_config: config, sample_id_field: "sample_id", value_field: "prediction" });
      const ready = await pollResult(rs.id);
      resultSetId = ready.id;
      stage2 = { ...stage2, resultSetId };
    } else if (kind === "command") {
      const config = stage2.config;
      if (!config?.command) throw new Error("缺少命令配置，无法重跑");
      const rs = await api.createResult({ project_id: project.id, dataset_id: datasetId, name: stage2.name || "引导命令结果", task_type: project.task_type, provider_type: "command", provider_config: config, sample_id_field: "sample_id", value_field: "prediction" });
      const ready = await pollResult(rs.id);
      resultSetId = ready.id;
      stage2 = { ...stage2, resultSetId };
    } else {
      throw new Error("上传结果需重新上传文件，请在阶段 2 面板操作");
    }
    stage2 = { ...stage2, appliedFingerprint: stage2.configFingerprint ?? stage2Fingerprint(stage2.config) };
    await ctx.persist({ stage2, stage: Math.max(workflow.stage || 1, 2), updatedAt: new Date().toISOString() });
    await ctx.refresh();
  }

  if (stage <= 3) {
    if (!resultSetId) throw new Error("缺少结果集，无法发起评测");
    const combination = workflow.stage3?.combination;
    const sliceFields = workflow.stage3?.sliceFields || project.slice_fields || [];
    const judgeJobsCfg: Stage3JudgeJob[] = workflow.stage3?.judgeJobs ?? [];
    const judgeRevisions: Record<string, number> = {};
    const nextJudgeJobs: Stage3JudgeJob[] = [];
    for (const jj of judgeJobsCfg) {
      await api.runAnnotation(jj.jobId);
      const job = await pollJob(jj.jobId);
      judgeRevisions[job.id] = job.revision;
      nextJudgeJobs.push({ jobId: jj.jobId, resultSetId: latestDerivedId(job) ?? jj.resultSetId ?? null });
    }
    let payload: any;
    const revisionSnapshot: Record<string, number> = { ...judgeRevisions };
    if (combination?.dimensions?.length) {
      const jobs = await api.annotations({ project_id: project.id, dataset_id: datasetId as string });
      const dimensions = combination.dimensions.map((dim: any) => {
        const next = { ...dim };
        if (dim.annotation_source) {
          const job = jobForResultSet(jobs, dim.annotation_source) || jobs.find((j) => j.id === dim.annotation_source);
          if (job) {
            const derived = latestDerivedId(job);
            if (derived) next.annotation_source = derived;
            revisionSnapshot[job.id] = job.revision;
          }
        }
        return next;
      });
      payload = { combination: { dimensions }, metric_specs: [] };
    } else {
      payload = { metric_specs: workflow.stage3?.metricSpecs ?? project.metric_specs, combination: undefined };
    }
    const run = await api.createRun({ project_id: project.id, dataset_id: datasetId, result_set_id: resultSetId, name: workflow.stage3?.name || "引导评测", slice_fields: sliceFields, ...payload });
    const completed = await pollRun(run.id);
    runId = completed.id;
    const appliedFingerprint = workflow.stage3?.configFingerprint ?? stage3Fingerprint({
      metricSpecs: combination?.dimensions?.length ? [] : (workflow.stage3?.metricSpecs ?? project.metric_specs),
      combination: combination || null,
      sliceFields,
      judgeJobs: judgeJobsCfg,
    });
    await ctx.persist({ stage3: { ...(workflow.stage3 || {}), runId: completed.id, combination: combination || null, revisionSnapshot, sliceFields, judgeJobs: judgeJobsCfg.length ? nextJudgeJobs : (workflow.stage3?.judgeJobs ?? null), appliedFingerprint }, stage: Math.max(workflow.stage || 1, 3), updatedAt: new Date().toISOString() });
    await ctx.refresh();
  }

  if (stage <= 4) {
    if (!runId) throw new Error("缺少评测运行，无法生成报告");
    const reportConfig = workflow.stage4?.reportConfig ?? null;
    const fp4 = workflow.stage4?.configFingerprint ?? stage4Fingerprint(reportConfig);
    const report = await api.createReport({ project_id: project.id, kind: "run", run_id: runId, config: reportConfig });
    await ctx.persist({ stage4: { ...(workflow.stage4 || {}), reportId: report.id, reportConfig, configFingerprint: fp4, appliedFingerprint: fp4 }, stage: 4, updatedAt: new Date().toISOString() });
    await ctx.refresh();
  }
}