import { useState } from "react";
import { Copy, Plus, Trash2 } from "lucide-react";
import { DIMENSION_METHOD_LABELS, DIMENSION_SCOPE_LABELS, type AnnotationJob, type Dimension, type DimensionMethod, type DimensionScope, type MetricSpec, type ResultSet, type TaskType } from "../types";
import { TASK_DESCRIPTIONS } from "../format";
import { ErrorBox, Field, InfoBox } from "./ui";

export interface MetricFormState {
  classification: { enabled: boolean; average: string; positiveLabel: string };
  ranking: { enabled: boolean; kValues: string };
  generation: { enabled: boolean; normalize: boolean; tokenMode: string };
  llm_judge: {
    enabled: boolean;
    passThreshold: string;
    rubric: string;
  };
  regression: { enabled: boolean };
  rag_retrieval: { enabled: boolean; kValues: string };
  rag_correctness: { enabled: boolean; rubric: string };
  rag_faithfulness: { enabled: boolean; rubric: string };
  agent_success: { enabled: boolean };
  agent_tools: { enabled: boolean };
}

export function defaultMetricForm(task: TaskType): MetricFormState {
  return {
    classification: { enabled: task === "classification", average: "macro", positiveLabel: "" },
    ranking: { enabled: task === "ranking", kValues: "5, 10" },
    generation: { enabled: task === "generation", normalize: true, tokenMode: "whitespace" },
    llm_judge: {
      enabled: false,
      passThreshold: "8",
      rubric: "",
    },
    regression: { enabled: task === "regression" },
    rag_retrieval: { enabled: task === "rag", kValues: "5, 10" },
    rag_correctness: { enabled: task === "rag", rubric: "" },
    rag_faithfulness: { enabled: task === "rag", rubric: "" },
    agent_success: { enabled: task === "agent" },
    agent_tools: { enabled: task === "agent" },
  };
}

export function metricFormFromSpecs(task: TaskType, specs: MetricSpec[] | undefined | null): MetricFormState {
  const form = defaultMetricForm(task);
  if (!specs || specs.length === 0) return form;
  form.classification.enabled = false;
  form.ranking.enabled = false;
  form.generation.enabled = false;
  form.llm_judge.enabled = false;
  form.regression.enabled = false;
  form.rag_retrieval.enabled = false;
  form.rag_correctness.enabled = false;
  form.rag_faithfulness.enabled = false;
  form.agent_success.enabled = false;
  form.agent_tools.enabled = false;
  let matched = false;
  for (const spec of specs) {
    const params = spec.params || {};
    if (spec.type === "classification") {
      form.classification.enabled = true;
      form.classification.average = String(params.average || "macro");
      form.classification.positiveLabel =
        params.positive_label !== null && params.positive_label !== undefined ? String(params.positive_label) : "";
      matched = true;
    } else if (spec.type === "ranking") {
      form.ranking.enabled = true;
      const ks = Array.isArray(params.k_values) && params.k_values.length ? params.k_values : [5, 10];
      form.ranking.kValues = ks.join(", ");
      matched = true;
    } else if (spec.type === "generation") {
      form.generation.enabled = true;
      form.generation.normalize = params.normalize !== false;
      form.generation.tokenMode = String(params.token_mode || "whitespace");
      matched = true;
    } else if (spec.type === "llm_judge") {
      form.llm_judge.enabled = true;
      form.llm_judge.passThreshold =
        params.pass_threshold !== undefined && params.pass_threshold !== null ? String(params.pass_threshold) : "8";
      form.llm_judge.rubric = String(params.rubric || "");
      matched = true;
    } else if (spec.type === "regression") {
      form.regression.enabled = true;
      matched = true;
    } else if (spec.type === "rag_retrieval") {
      form.rag_retrieval = { enabled: true, kValues: (params.k_values || [5, 10]).join(", ") };
      matched = true;
    } else if (spec.type === "rag_correctness" || spec.type === "rag_faithfulness") {
      form[spec.type] = { enabled: true, rubric: String(params.rubric || "") };
      matched = true;
    } else if (spec.type === "agent_success" || spec.type === "agent_tools") {
      form[spec.type].enabled = true;
      matched = true;
    }
  }
  if (!matched) return defaultMetricForm(task);
  return form;
}

export function metricFormToSpecs(task: TaskType, form: MetricFormState): MetricSpec[] {
  if (task === "structured") return [];
  const specs: MetricSpec[] = [];
  if (task === "classification" && form.classification.enabled) {
    const average = form.classification.average;
    const positive = form.classification.positiveLabel.trim();
    if (average === "binary" && !positive) {
      throw new Error("分类指标选择 binary 时必须填写正类标签");
    }
    const params: Record<string, any> = { average };
    if (positive) params.positive_label = positive;
    specs.push({ type: "classification", params });
  }
  if (task === "ranking" && form.ranking.enabled) {
    const parts = form.ranking.kValues
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const ks = Array.from(new Set(parts.map((p) => Number(p)))).sort((a, b) => a - b);
    if (!ks.length || ks.some((k) => !Number.isInteger(k) || k <= 0)) {
      throw new Error("排序 K 值需为逗号分隔的正整数，例如 5, 10");
    }
    specs.push({ type: "ranking", params: { k_values: ks } });
  }
  if (task === "generation" && form.generation.enabled) {
    specs.push({
      type: "generation",
      params: { normalize: form.generation.normalize, token_mode: form.generation.tokenMode },
    });
  }
  if (task === "generation" && form.llm_judge.enabled) {
    const params: Record<string, any> = { transport: "acp", agent_profile_id: "qoder" };
    if (form.llm_judge.passThreshold.trim()) {
      const threshold = Number(form.llm_judge.passThreshold);
      if (!Number.isFinite(threshold)) throw new Error("LLM Judge 通过阈值必须是数字");
      params.pass_threshold = threshold;
    }
    if (form.llm_judge.rubric.trim()) params.rubric = form.llm_judge.rubric.trim();
    specs.push({ type: "llm_judge", params });
  }
  if (task === "regression" && form.regression.enabled) {
    specs.push({ type: "regression", params: {} });
  }
  if (task === "rag") {
    if (form.rag_retrieval.enabled) {
      const ks = Array.from(new Set(form.rag_retrieval.kValues.split(/[,，\s]+/).filter(Boolean).map(Number))).sort((a, b) => a - b);
      if (!ks.length || ks.some((k) => !Number.isInteger(k) || k <= 0)) throw new Error("检索 K 值必须是正整数，例如 5, 10");
      specs.push({ type: "rag_retrieval", params: { k_values: ks } });
    }
    for (const type of ["rag_correctness", "rag_faithfulness"] as const) {
      if (form[type].enabled) specs.push({ type, params: { rubric: form[type].rubric.trim() } });
    }
  }
  if (task === "agent") {
    for (const type of ["agent_success", "agent_tools"] as const) {
      if (form[type].enabled) specs.push({ type, params: {} });
    }
  }
  if (!specs.length) throw new Error("至少选择一个指标");
  return specs;
}

export interface DimensionDraft {
  id: string;
  name: string;
  method: DimensionMethod;
  scope: DimensionScope["kind"];
  field: string;
  value: string;
  metric: ReferenceMetricType;
  metricForm: MetricFormState;
  rubric: string;
  version: string;
  min: string;
  max: string;
  threshold: string;
  predictionSource: string;
  referenceSource: string;
  annotationSource: string;
}

const DEFAULT_SCOPES = { reference: "has_reference", agent: "no_reference", human: "all" } as const;
const MAX_DIMENSIONS = 20;
const SCORE_BOUND = 1e12;

export function newDimension(task: TaskType, specs: MetricSpec[], index: number): DimensionDraft {
  const first = (REFERENCE_METRICS[task] as readonly (readonly [ReferenceMetricType, string])[])[0];
  if (!first) {
    return {
      id: `dimension_${index}`, name: DIMENSION_METHOD_LABELS.human, method: "human", scope: "all",
      field: "", value: "", metric: "classification" as ReferenceMetricType, metricForm: defaultMetricForm(task),
      rubric: "", version: "v1", min: "0", max: "10", threshold: "",
      predictionSource: "", referenceSource: "", annotationSource: "",
    };
  }
  const [defaultMetric, label] = first;
  return {
    id: `dimension_${index}`, name: label, method: "reference", scope: DEFAULT_SCOPES.reference,
    field: "", value: "", metric: defaultMetric, metricForm: referenceMetricForm(task, defaultMetric, specs),
    rubric: "", version: "v1", min: "0", max: "10", threshold: "",
    predictionSource: "", referenceSource: "", annotationSource: "",
  };
}

export function draftsFromPlan(task: TaskType, plan: Dimension[] | null | undefined): DimensionDraft[] | null {
  if (!plan || !plan.length) return null;
  return plan.map((dim) => {
    const base = newDimension(task, [], 1);
    const scope = dim.scope;
    return {
      ...base,
      id: dim.id,
      name: dim.name,
      method: dim.method,
      scope: scope.kind,
      field: scope.kind === "metadata" ? scope.field : "",
      value: scope.kind === "metadata" ? JSON.stringify(scope.value) : "",
      metric: dim.method === "reference" && dim.metric ? (dim.metric.type as ReferenceMetricType) : base.metric,
      metricForm: dim.method === "reference" && dim.metric ? metricFormFromSpecs(task, [dim.metric]) : base.metricForm,
      rubric: dim.rubric ?? "",
      version: dim.rule_version ?? "v1",
      min: String(dim.min_score ?? 0),
      max: String(dim.max_score ?? 10),
      threshold: dim.pass_threshold === null || dim.pass_threshold === undefined ? "" : String(dim.pass_threshold),
      predictionSource: dim.prediction_source ?? "",
      referenceSource: dim.reference_source ?? "",
      annotationSource: dim.annotation_source ?? "",
    };
  });
}

export function jobForResultSet(jobs: AnnotationJob[], resultSetId: string): AnnotationJob | undefined {
  return jobs.find((job) => job.revisions.some((rev) => rev.result_set_id === resultSetId));
}

function draftSources(draft: DimensionDraft): Partial<Dimension> {
  const sources: Partial<Dimension> = {};
  if (draft.predictionSource.trim()) sources.prediction_source = draft.predictionSource.trim();
  if (draft.referenceSource.trim()) sources.reference_source = draft.referenceSource.trim();
  if (draft.annotationSource.trim()) sources.annotation_source = draft.annotationSource.trim();
  return sources;
}

export function dimensionsToPayload(task: TaskType, drafts: DimensionDraft[], metadataFields: string[]): Dimension[] {
  if (!drafts.length || drafts.length > MAX_DIMENSIONS) throw new Error(`请添加 1–${MAX_DIMENSIONS} 个评估维度`);
  return drafts.map((draft, index) => {
    const name = draft.name.trim();
    const fail = (message: string): never => { throw new Error(`维度 ${index + 1}${name ? `「${name}」` : ""}：${message}`); };
    if (!name || [...name].length > 120) fail("请填写 1–120 字符的名称");
    let scope: DimensionScope;
    if (draft.scope === "metadata") {
      if (!metadataFields.includes(draft.field)) fail("请选择此数据集的元数据字段");
      let value: unknown;
      try { value = JSON.parse(draft.value); } catch { fail('匹配值必须是 JSON 标量，例如 "web"、3、true 或 null'); }
      if (value !== null && typeof value !== "string" && typeof value !== "boolean" && !(typeof value === "number" && Number.isFinite(value))) {
        return fail("匹配值只支持字符串、有限数值、布尔值或 null");
      }
      if (typeof value === "string" && [...value].length > 500) fail("匹配文本最多 500 字符");
      scope = { kind: "metadata", field: draft.field, value: value as string | number | boolean | null };
    } else {
      scope = { kind: draft.scope };
    }
    const base = { id: draft.id, name, method: draft.method, scope, ...draftSources(draft) };
    if (draft.method === "reference") {
      if (task === "structured") return fail("结构化任务不支持参考值比对，请选择 Agent 规则或人工评分");
      if (draft.annotationSource.trim()) return fail("参考值比对维度不支持标注来源（annotation_source）");
      let metric: MetricSpec | undefined;
      try { metric = metricFormToSpecs(task, draft.metricForm).find((spec) => spec.type === draft.metric); }
      catch (err) { return fail(err instanceof Error ? err.message : "参考指标配置无效"); }
      if (!metric) return fail("请选择参考指标");
      return { ...base, metric };
    }
    if (draft.method === "agent" && !draft.annotationSource.trim()) {
      return fail("Agent 规则评分须选择标注来源（annotation_source）；请先创建并运行标注作业，运行内 inline 评分已移除");
    }
    const rubric = draft.rubric.trim();
    const rule_version = draft.version.trim();
    if (!rubric || [...rubric].length > 8000) fail("请填写 1–8000 字符的评分规则（选择标注来源后会自动带入作业规则）");
    if (!rule_version || [...rule_version].length > 80) fail("请填写 1–80 字符的规则版本");
    const min_score = Number(draft.min);
    const max_score = Number(draft.max);
    const pass_threshold = draft.threshold.trim() ? Number(draft.threshold) : null;
    if (!draft.min.trim() || !draft.max.trim() || !Number.isFinite(min_score) || !Number.isFinite(max_score) || min_score < -SCORE_BOUND || max_score > SCORE_BOUND || min_score >= max_score) {
      fail("最低分须小于最高分，且两者均须在 ±1e12 内");
    }
    if (pass_threshold !== null && (!Number.isFinite(pass_threshold) || pass_threshold < min_score || pass_threshold > max_score)) {
      fail("通过阈值必须在评分范围内");
    }
    return { ...base, rubric, rule_version, min_score, max_score, pass_threshold };
  });
}

export function CombinationForm({ task, specs, drafts, onChange, onAdd, metadataFields, disabled, sourceOptions = [], annotationJobs = [], onCreateJob }: {
  task: TaskType;
  specs: MetricSpec[];
  drafts: DimensionDraft[];
  onChange: (drafts: DimensionDraft[]) => void;
  onAdd: () => void;
  metadataFields: string[];
  disabled: boolean;
  sourceOptions?: ResultSet[];
  annotationJobs?: AnnotationJob[];
  onCreateJob?: () => void;
}) {
  const [configOpen, setConfigOpen] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  const annotationSources = sourceOptions.filter((rs) => rs.provider_type === "annotation");
  const sourceLabel = (rs: ResultSet) => `${rs.name} · ${rs.row_count} 行${rs.provider_type === "annotation" ? ` · 标注修订 ${rs.annotation_revision ?? "—"}` : ""}`;
  const applyAnnotationSource = (draft: DimensionDraft, rsId: string, patch: (value: Partial<DimensionDraft>) => void) => {
    const job = rsId ? jobForResultSet(annotationJobs, rsId) : undefined;
    if (job) {
      patch({
        annotationSource: rsId,
        rubric: job.rubric,
        version: job.rule_version,
        min: String(job.min_score),
        max: String(job.max_score),
        threshold: job.pass_threshold === null || job.pass_threshold === undefined ? "" : String(job.pass_threshold),
      });
    } else {
      patch({ annotationSource: rsId });
    }
  };
  let config = "";
  let configError = "";
  if (configOpen) {
    try { config = JSON.stringify({ dimensions: dimensionsToPayload(task, drafts, metadataFields) }, null, 2); }
    catch (err) { configError = err instanceof Error ? err.message : "配置无效"; }
  }
  const copyConfig = async () => {
    try {
      await navigator.clipboard.writeText(config);
      setCopyStatus("配置已复制");
    } catch {
      setCopyStatus("无法自动复制，请选中下方配置后手动复制。");
    }
  };
  return (
    <div className="form-stack">
      <div className="combination-toolbar">
        <span className="detail-note">每个维度独立选择评分方式和样本范围；同一样本可匹配多个维度，不计算总分。</span>
        <button className="btn btn-outline btn-sm" type="button" onClick={onAdd} disabled={disabled || drafts.length >= MAX_DIMENSIONS}><Plus size={14} /> 添加维度</button>
      </div>
      {drafts.length === MAX_DIMENSIONS && <div className="detail-note">已达 {MAX_DIMENSIONS} 个维度上限。</div>}
      {drafts.map((draft, index) => {
        const patch = (value: Partial<DimensionDraft>) => {
          setCopyStatus("");
          onChange(drafts.map((item) => item.id === draft.id ? { ...item, ...value } : item));
        };
        return (
          <fieldset className="combination-dimension form-stack" key={draft.id} disabled={disabled}>
            <legend>维度 {index + 1}</legend>
            <div className="combination-toolbar">
              <span className="detail-note">维度 ID：<code>{draft.id}</code></span>
              <button className="btn btn-ghost btn-sm btn-danger-text" type="button" aria-label={`删除维度 ${index + 1}`} onClick={() => { setCopyStatus(""); onChange(drafts.filter((item) => item.id !== draft.id)); }}><Trash2 size={14} /> 删除</button>
            </div>
            <div className="form-grid three">
              <Field label="维度名称" required><input className="input" value={draft.name} onChange={(e) => patch({ name: e.target.value })} /></Field>
              <Field label="评分方式">
                <select className="select" value={draft.method} onChange={(e) => {
                  const method = e.target.value as DimensionMethod;
                  const referenceName = REFERENCE_METRICS[task].find(([type]) => type === draft.metric)?.[1] || DIMENSION_METHOD_LABELS.reference;
                  const previousName = draft.method === "reference" ? referenceName : DIMENSION_METHOD_LABELS[draft.method];
                  patch({
                    method,
                    scope: draft.scope === DEFAULT_SCOPES[draft.method] ? DEFAULT_SCOPES[method] : draft.scope,
                    name: draft.name === previousName ? (method === "reference" ? referenceName : DIMENSION_METHOD_LABELS[method]) : draft.name,
                  });
                }}>
                  {Object.entries(DIMENSION_METHOD_LABELS).filter(([key]) => task !== "structured" || key !== "reference").map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </Field>
              <Field label="样本范围">
                <select className="select" value={draft.scope} onChange={(e) => patch({ scope: e.target.value as DimensionScope["kind"] })}>
                  {Object.entries(DIMENSION_SCOPE_LABELS).map(([key, label]) => <option key={key} value={key} disabled={key === "metadata" && !metadataFields.length}>{label}</option>)}
                </select>
              </Field>
            </div>
            {draft.scope === "metadata" && <div className="form-grid two">
              <Field label="元数据字段" required>
                <select className="select" value={metadataFields.includes(draft.field) ? draft.field : ""} onChange={(e) => patch({ field: e.target.value })}>
                  <option value="">{metadataFields.length ? "选择字段" : "没有可用字段"}</option>
                  {metadataFields.map((field) => <option key={field} value={field}>{field}</option>)}
                </select>
              </Field>
              <Field label="匹配值（JSON 标量）" required hint={'区分类型："3" 不等于 3；缺字段不匹配 null。'}><input className="input mono-input" value={draft.value} onChange={(e) => patch({ value: e.target.value })} placeholder={'"web" / 3 / true / null'} /></Field>
            </div>}
            {draft.method === "reference" ? <>
              <Field label="参考指标" hint="缺少此指标所需的参考证据时，不计入该维度。">
                <select className="select" value={draft.metric} onChange={(e) => {
                  const metric = e.target.value as ReferenceMetricType;
                  const previous = REFERENCE_METRICS[task].find(([key]) => key === draft.metric)?.[1];
                  const next = REFERENCE_METRICS[task].find(([key]) => key === metric)?.[1];
                  patch({ metric, name: draft.name === previous && next ? next : draft.name, metricForm: referenceMetricForm(task, metric, specs) });
                }}>
                  {REFERENCE_METRICS[task].map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </Field>
              <MetricFormFields task={task} value={draft.metricForm} onChange={(metricForm) => patch({ metricForm })} referenceOnly={draft.metric} />
            </> : <>
              <Field label="标注来源（annotation_source）" required={draft.method === "agent"} hint={draft.method === "agent" ? "Agent 规则评分必须引用标注作业派生集；评分在作业中完成，运行只读取结果。" : "可选：引用 human 标注作业派生集；不选则保持待评，运行后在详情回填。"}>
                <div className="combination-toolbar">
                  <select className="select" value={draft.annotationSource} onChange={(e) => applyAnnotationSource(draft, e.target.value, patch)}>
                    <option value="">{draft.method === "agent" ? "选择标注派生结果集" : "不引用（运行后人工回填）"}</option>
                    {annotationSources.map((rs) => <option key={rs.id} value={rs.id}>{sourceLabel(rs)}</option>)}
                  </select>
                  {onCreateJob && <button className="btn btn-outline btn-sm" type="button" onClick={onCreateJob} disabled={disabled}><Plus size={14} /> 建标注作业</button>}
                </div>
              </Field>
              {draft.annotationSource ? (
                <div className="detail-card">
                  <div className="detail-card-title">评分规则来自标注作业</div>
                  <p className="detail-note">版本 {draft.version || "—"} · {draft.min || "0"} 至 {draft.max || "10"}{draft.threshold ? ` · 通过阈值 ${draft.threshold}` : ""}；规则与分数范围由所选标注作业决定，如需修改请编辑该作业。</p>
                  <p className="detail-note">{draft.rubric || "（所选派生集对应的作业规则将自动带入）"}</p>
                </div>
              ) : draft.method === "human" ? <>
                <Field label="评分规则" required><textarea className="textarea" rows={3} value={draft.rubric} onChange={(e) => patch({ rubric: e.target.value })} placeholder="说明如何根据待评输出给分" /></Field>
                <div className="form-grid combination-score-grid">
                  <Field label="规则版本" required><input className="input mono-input" value={draft.version} onChange={(e) => patch({ version: e.target.value })} /></Field>
                  <Field label="最低分" required><input className="input" type="number" step="any" value={draft.min} onChange={(e) => patch({ min: e.target.value })} /></Field>
                  <Field label="最高分" required><input className="input" type="number" step="any" value={draft.max} onChange={(e) => patch({ max: e.target.value })} /></Field>
                  <Field label="通过阈值（可选）"><input className="input" type="number" step="any" value={draft.threshold} onChange={(e) => patch({ threshold: e.target.value })} /></Field>
                </div>
              </> : <InfoBox>请选择或创建一个 agent 标注作业并运行，得到派生结果集后在此选为标注来源。</InfoBox>}
            </>}
            <div className="form-grid two">
              <Field label="预测来源（可选）" hint="缺省使用运行主结果集；可指定其他就绪结果集作为该维度待评预测。">
                <select className="select" value={draft.predictionSource} onChange={(e) => patch({ predictionSource: e.target.value })}>
                  <option value="">主结果集（默认）</option>
                  {sourceOptions.map((rs) => <option key={rs.id} value={rs.id}>{sourceLabel(rs)}</option>)}
                </select>
              </Field>
              <Field label="参考来源（可选）" hint="缺省使用数据集 label；可指定其他就绪结果集的值作为参考值。">
                <select className="select" value={draft.referenceSource} onChange={(e) => patch({ referenceSource: e.target.value })}>
                  <option value="">数据集 label（默认）</option>
                  {sourceOptions.map((rs) => <option key={rs.id} value={rs.id}>{sourceLabel(rs)}</option>)}
                </select>
              </Field>
            </div>
          </fieldset>
        );
      })}
      {drafts.length === 0 && <InfoBox>添加至少一个维度，每个维度可独立配置。</InfoBox>}
      {drafts.some((draft) => draft.method === "agent") && <InfoBox>Agent 规则评分在标注作业中完成：创建并运行 agent 标注作业才调用本机 Qoder 裁判（可能消耗额度），组合运行本身只读取已落地的派生结果集，不在运行内调用模型。</InfoBox>}
      {drafts.some((draft) => draft.method === "human" && !draft.annotationSource) && <div className="detail-note">未引用标注来源的人工维度会等待回填；运行完成后可在详情的「人工评分」页下载模板并导入。引用了标注来源的人工维度直接读取派生集评分。</div>}
      <details className="detail-details combination-config" onToggle={(e) => { setConfigOpen(e.currentTarget.open); setCopyStatus(""); }}>
        <summary>查看可复制的组合配置（JSON）</summary>
        {configError ? <ErrorBox>{configError}</ErrorBox> : config && <div className="form-stack">
          <div className="combination-toolbar">
            <span className="detail-note" role="status">{copyStatus || "仅包含组合维度，不修改项目默认指标。"}</span>
            <button className="btn btn-outline btn-sm" type="button" onClick={() => void copyConfig()}><Copy size={14} /> 复制配置</button>
          </div>
          <textarea className="textarea mono-input" aria-label="组合配置 JSON" readOnly rows={8} value={config} spellCheck={false} />
        </div>}
      </details>
    </div>
  );
}

export const REFERENCE_METRICS = {
  classification: [["classification", "分类指标"]],
  ranking: [["ranking", "排序指标"]],
  generation: [["generation", "文本匹配指标"]],
  regression: [["regression", "回归指标"]],
  rag: [["rag_retrieval", "检索召回"]],
  agent: [["agent_success", "任务成功校验"], ["agent_tools", "工具调用评测"]],
  structured: [],
} as const satisfies Record<TaskType, readonly (readonly [keyof MetricFormState, string])[]>;

export type ReferenceMetricType = (typeof REFERENCE_METRICS)[TaskType][number][0];

export function referenceMetricForm(task: TaskType, type: ReferenceMetricType, specs: MetricSpec[] = []): MetricFormState {
  const metric = specs.find((spec) => spec.type === type) ?? { type };
  return metricFormFromSpecs(task, [metric]);
}

export function MetricFormFields({
  task,
  value,
  onChange,
  referenceOnly,
}: {
  task: TaskType;
  value: MetricFormState;
  onChange: (next: MetricFormState) => void;
  referenceOnly?: ReferenceMetricType;
}) {
  const patch = <K extends keyof MetricFormState>(key: K, part: Partial<MetricFormState[K]>) =>
    onChange({ ...value, [key]: { ...value[key], ...part } });

  return (
    <div className="metric-form">
      {!referenceOnly && <div className="metric-form-head">
        <span className="metric-form-current">{TASK_DESCRIPTIONS[task]}</span>
      </div>}

      {task === "structured" && (
        <p className="field-hint">结构化任务没有参考指标插件；评测使用组合评估中的 Agent 规则 / 人工评分维度，逐对象输出打分。</p>
      )}

      {task === "classification" && (
        <div className={`option-card ${referenceOnly ? "single-metric" : ""} ${value.classification.enabled ? "checked" : ""}`}>
          {!referenceOnly && <label className="check-row">
            <input
              type="checkbox"
              checked={value.classification.enabled}
              onChange={(e) => patch("classification", { enabled: e.target.checked })}
            />
            <span>
              <strong>分类指标</strong>
              <em>Accuracy、Precision、Recall、F1、混淆矩阵</em>
            </span>
          </label>}
          {value.classification.enabled && (
            <div className="form-grid two">
              <label className="field">
                <span className="field-label">平均方式</span>
                <select
                  className="select"
                  value={value.classification.average}
                  onChange={(e) => patch("classification", { average: e.target.value })}
                >
                  <option value="macro">Macro（宏平均）</option>
                  <option value="weighted">Weighted（加权）</option>
                  <option value="micro">Micro（微平均）</option>
                  <option value="binary">Binary（正类）</option>
                </select>
              </label>
              <label className="field">
                <span className="field-label">正类标签（可选）</span>
                <input
                  className="input"
                  value={value.classification.positiveLabel}
                  placeholder="binary 时必填，如 退款"
                  onChange={(e) => patch("classification", { positiveLabel: e.target.value })}
                />
              </label>
            </div>
          )}
        </div>
      )}

      {task === "ranking" && (
        <div className={`option-card ${referenceOnly ? "single-metric" : ""} ${value.ranking.enabled ? "checked" : ""}`}>
          {!referenceOnly && <label className="check-row">
            <input
              type="checkbox"
              checked={value.ranking.enabled}
              onChange={(e) => patch("ranking", { enabled: e.target.checked })}
            />
            <span>
              <strong>排序指标</strong>
              <em>NDCG@K、MRR、Recall@K、HitRate</em>
            </span>
          </label>}
          {value.ranking.enabled && (
            <div className="form-grid two">
              <label className="field">
                <span className="field-label">K 值列表</span>
                <input
                  className="input"
                  value={value.ranking.kValues}
                  placeholder="5, 10"
                  onChange={(e) => patch("ranking", { kValues: e.target.value })}
                />
                <span className="field-hint">逗号分隔的正整数，例如 5, 10, 20</span>
              </label>
            </div>
          )}
        </div>
      )}

      {task === "generation" && (
        <>
          <div className={`option-card ${referenceOnly ? "single-metric" : ""} ${value.generation.enabled ? "checked" : ""}`}>
            {!referenceOnly && <label className="check-row">
              <input
                type="checkbox"
                checked={value.generation.enabled}
                onChange={(e) => patch("generation", { enabled: e.target.checked })}
              />
              <span>
                <strong>文本匹配指标</strong>
                <em>Exact Match 与 Token F1</em>
              </span>
            </label>}
            {value.generation.enabled && (
              <div className="form-grid two">
                <label className="field">
                  <span className="field-label">分词方式</span>
                  <select
                    className="select"
                    value={value.generation.tokenMode}
                    onChange={(e) => patch("generation", { tokenMode: e.target.value })}
                  >
                    <option value="whitespace">Whitespace（按空格）</option>
                    <option value="char">Char（按字符，适合中文）</option>
                  </select>
                </label>
                <label className="check-row inline">
                  <input
                    type="checkbox"
                    checked={value.generation.normalize}
                    onChange={(e) => patch("generation", { normalize: e.target.checked })}
                  />
                  <span>
                    <strong>文本归一化</strong>
                    <em>转小写、去标点、合并空白</em>
                  </span>
                </label>
              </div>
            )}
          </div>
          {!referenceOnly && <div className={`option-card ${value.llm_judge.enabled ? "checked" : ""}`}>
            <label className="check-row">
              <input
                type="checkbox"
                checked={value.llm_judge.enabled}
                onChange={(e) => patch("llm_judge", { enabled: e.target.checked })}
              />
              <span>
                <strong>LLM Judge</strong>
                <em>通过本地 Qoder ACP 独立裁判会话打分</em>
              </span>
            </label>
            {value.llm_judge.enabled && (
              <>
                <div className="form-grid two">
                  <div className="field">
                    <span className="field-label">裁判 Agent</span>
                    <span>Qoder CLI · ACP</span>
                    <span className="field-hint">复用 Agent 页面中的 Qoder 配置及本机登录态，无需单独的 LLM Key。</span>
                  </div>
                  <label className="field">
                    <span className="field-label">通过阈值</span>
                    <input
                      className="input"
                      value={value.llm_judge.passThreshold}
                      placeholder="8"
                      onChange={(e) => patch("llm_judge", { passThreshold: e.target.value })}
                    />
                  </label>
                </div>
                <label className="field">
                  <span className="field-label">评分标准（Rubric）</span>
                  <textarea
                    className="textarea"
                    rows={2}
                    value={value.llm_judge.rubric}
                    placeholder="留空使用默认标准：事实正确性、完整性和表达清晰度"
                    onChange={(e) => patch("llm_judge", { rubric: e.target.value })}
                  />
                </label>
                <p className="field-hint">
                  已认证的裁判进程会跨评测复用，每条样本仍创建独立会话，不复用业务对话。首次连接或失效时需要认证；服务重启会清空连接池。准备示例不启动裁判，评分可能消耗 Qoder 额度。
                </p>
              </>
            )}
          </div>}
        </>
      )}

      {task === "rag" && (
        <>
          <div className={`option-card ${referenceOnly ? "single-metric" : ""} ${value.rag_retrieval.enabled ? "checked" : ""}`}>
            {!referenceOnly && <label className="check-row">
              <input type="checkbox" checked={value.rag_retrieval.enabled} onChange={(e) => patch("rag_retrieval", { enabled: e.target.checked })} />
              <span><strong>检索召回</strong><em>按标注 ID 计算 Recall@K，不调用模型</em></span>
            </label>}
            {value.rag_retrieval.enabled && <label className="field"><span className="field-label">检索 K 值</span><input className="input" value={value.rag_retrieval.kValues} onChange={(e) => patch("rag_retrieval", { kValues: e.target.value })} /></label>}
          </div>
          {!referenceOnly && ([["rag_correctness", "回答正确性", "根据问题与参考答案判断"], ["rag_faithfulness", "忠实度", "仅根据实际检索文本判断证据支持"]] as const).map(([key, label, hint]) => (
            <div key={key} className={`option-card ${value[key].enabled ? "checked" : ""}`}>
              <label className="check-row">
                <input type="checkbox" checked={value[key].enabled} onChange={(e) => patch(key, { enabled: e.target.checked })} />
                <span><strong>{label}</strong><em>{hint} · Qoder ACP · 默认 0–10 分</em></span>
              </label>
              {value[key].enabled && <label className="field"><span className="field-label">{label}评分标准（Rubric）</span><textarea className="textarea" rows={2} value={value[key].rubric} onChange={(e) => patch(key, { rubric: e.target.value })} placeholder="留空使用该维度的默认标准" /></label>}
            </div>
          ))}
          {!referenceOnly && <p className="field-hint">只有开始评测才调用裁判，每个启用的评分维度可能消耗 Qoder 额度；缺少参考答案或检索文本时不编造分数，不自动重发评分。</p>}
        </>
      )}
      {task === "agent" && (
        <>
          {!referenceOnly && ([["agent_success", "任务成功校验", "完成状态与全部 JSON Pointer 成功条件同时满足"], ["agent_tools", "工具调用评测", "名称与参数子集一对一匹配，不要求相同执行顺序"]] as const).map(([key, label, hint]) => (
            <div key={key} className={`option-card ${value[key].enabled ? "checked" : ""}`}>
              <label className="check-row"><input type="checkbox" checked={value[key].enabled} onChange={(e) => patch(key, { enabled: e.target.checked })} /><span><strong>{label}</strong><em>{hint}</em></span></label>
            </div>
          ))}
          <p className="field-hint">{referenceOnly === "agent_tools" ? "工具调用按离线轨迹匹配，需提供 expected_tool_calls；不会重放工具。" : referenceOnly === "agent_success" ? "只校验上传的离线状态快照；适用样本的缺失、无效、失败和超时计入任务成功率分母。" : "只校验上传的最终状态快照和离线轨迹，不重放工具，也不访问真实业务系统；缺失、无效、失败、超时计入任务成功率分母。工具评测需提供 expected_tool_calls。"}</p>
        </>
      )}
      {task === "regression" && !referenceOnly && (
        <div className={`option-card ${value.regression.enabled ? "checked" : ""}`}>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.regression.enabled}
              onChange={(e) => patch("regression", { enabled: e.target.checked })}
            />
            <span>
              <strong>回归指标</strong>
              <em>MAE、RMSE、R²</em>
            </span>
          </label>
        </div>
      )}
    </div>
  );
}
