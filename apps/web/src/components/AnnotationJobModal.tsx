import { useCallback, useEffect, useRef, useState } from "react";
import { Pencil, Play, Plus, RefreshCw, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, Project, ResultSet } from "../types";
import { fmtShortDate, runStatusLabel } from "../format";
import { MULTIFIELD_PROMPT, MULTIFIELD_SCHEMA } from "../multifieldExample";
import { ErrorBox, Field, InfoBox, Modal, Spinner, StatusPill } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function AnnotationStagePanel({ project, dataset, resultSets, onChanged, onClose, initialJobId, modeLock }: {
  project: Project;
  dataset: Dataset;
  resultSets: ResultSet[];
  onChanged?: () => void;
  onClose?: () => void;
  initialJobId?: string | null;
  modeLock?: "generate";
}) {
  const [jobs, setJobs] = useState<AnnotationJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [annotator, setAnnotator] = useState<"agent" | "human">("agent");
  const [mode, setMode] = useState<"judge" | "generate">(modeLock === "generate" ? "generate" : "judge");
  const [rubric, setRubric] = useState("");
  const [schemaText, setSchemaText] = useState('{\n  "title": "string",\n  "quantity": "integer"\n}');
  const [version, setVersion] = useState("v1");
  const [min, setMin] = useState("0");
  const [max, setMax] = useState("10");
  const [threshold, setThreshold] = useState("");
  const [sourceRs, setSourceRs] = useState("");
  const [creating, setCreating] = useState(false);
  const [editingJobId, setEditingJobId] = useState<string | null>(null);
  const [deletingJob, setDeletingJob] = useState<string | null>(null);
  const [busyJob, setBusyJob] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const importRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const prefilledJobRef = useRef<string | null>(null);

  const effectiveMode = modeLock === "generate" ? "generate" : annotator === "human" ? "judge" : mode;
  const editingHuman = !!initialJobId && jobs.find((j) => j.id === initialJobId)?.annotator_type === "human";

  const prefillFromJob = (list: AnnotationJob[]) => {
    if (!initialJobId || prefilledJobRef.current === initialJobId) return;
    const job = list.find((j) => j.id === initialJobId);
    if (!job) return;
    prefilledJobRef.current = initialJobId;
    setName(job.name);
    setAnnotator(modeLock === "generate" ? "agent" : job.annotator_type === "human" ? "human" : "agent");
    setMode(modeLock === "generate" ? "generate" : job.mode === "generate" ? "generate" : "judge");
    setRubric(job.rubric || "");
    setVersion(job.rule_version || "v1");
    setMin(String(job.min_score ?? 0));
    setMax(String(job.max_score ?? 10));
    setThreshold(job.pass_threshold == null ? "" : String(job.pass_threshold));
    setSourceRs(job.source_result_set_id || "");
    if (job.mode === "generate" && job.output_schema) setSchemaText(JSON.stringify(job.output_schema, null, 2));
  };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.annotations({ project_id: project.id, dataset_id: dataset.id });
      setJobs(list);
      prefillFromJob(list);
    } catch (err: any) {
      setError(err?.message || "加载标注作业失败");
    } finally {
      setLoading(false);
    }
  }, [project.id, dataset.id, initialJobId]);

  useEffect(() => { void load(); }, [load]);

  const resetForm = () => {
    setName(""); setRubric(""); setVersion("v1"); setMin("0"); setMax("10"); setThreshold(""); setSourceRs("");
    setSchemaText('{\n  "title": "string",\n  "quantity": "integer"\n}');
    setAnnotator("agent"); setMode(modeLock === "generate" ? "generate" : "judge");
  };

  const startEdit = (job: AnnotationJob) => {
    setEditingJobId(job.id);
    setError(null); setSuccess(null);
    setName(job.name);
    setAnnotator(job.annotator_type === "human" ? "human" : "agent");
    setMode(job.mode === "generate" ? "generate" : "judge");
    setRubric(job.rubric || "");
    setVersion(job.rule_version || "v1");
    setMin(String(job.min_score ?? 0));
    setMax(String(job.max_score ?? 10));
    setThreshold(job.pass_threshold == null ? "" : String(job.pass_threshold));
    setSourceRs(job.source_result_set_id || "");
    if (job.mode === "generate" && job.output_schema) setSchemaText(JSON.stringify(job.output_schema, null, 2));
  };

  const cancelEdit = () => {
    setEditingJobId(null);
    resetForm();
  };

  const deleteJob = async (job: AnnotationJob) => {
    if (!window.confirm(`删除作业「${job.name}」？\n若已被历史快照或其他作业引用，将改为归档（保留记录、不再可选）；否则物理删除及其派生结果集。历史修订不会被单独删改。`)) return;
    setDeletingJob(job.id);
    setError(null); setSuccess(null);
    try {
      const result = await api.deleteAnnotation(job.id);
      if (editingJobId === job.id) cancelEdit();
      setSuccess(result.archived ? `作业「${job.name}」已被引用，已归档（保留历史记录）` : `作业「${job.name}」及其派生结果集已删除`);
      await load();
      onChanged?.();
    } catch (err: any) {
      setError(err?.message || "删除标注作业失败");
    } finally {
      setDeletingJob(null);
    }
  };

  const createJob = async () => {
    if (!name.trim()) { setError("请填写作业名称"); return; }
    setError(null);
    setCreating(true);
    try {
      if (editingJobId) {
        if (effectiveMode === "generate") {
          let schema: Record<string, any>;
          try { schema = JSON.parse(schemaText || "{}"); } catch { throw new Error("output_schema 必须是合法 JSON 对象"); }
          await api.updateAnnotation(editingJobId, { name: name.trim(), rubric: rubric.trim(), rule_version: version.trim() || "v1", output_schema: schema });
        } else {
          if (!rubric.trim()) throw new Error("请填写评分规则");
          await api.updateAnnotation(editingJobId, {
            name: name.trim(), rubric: rubric.trim(), rule_version: version.trim() || "v1",
            min_score: Number(min) || 0, max_score: Number(max) || 10,
            pass_threshold: threshold.trim() ? Number(threshold) : null,
          });
        }
        setSuccess("作业配置已更新；历史修订不变，重跑后新规则才生效");
        setEditingJobId(null);
        resetForm();
        await load();
        onChanged?.();
        return;
      }
      const base = { project_id: project.id, dataset_id: dataset.id, name: name.trim(), annotator_type: annotator, rule_version: version.trim() || "v1" };
      if (effectiveMode === "generate") {
        let schema: Record<string, any>;
        try { schema = JSON.parse(schemaText || "{}"); } catch { throw new Error("output_schema 必须是合法 JSON 对象"); }
        await api.createAnnotation({ ...base, mode: "generate", output_schema: schema, rubric: rubric.trim() });
      } else {
        if (!rubric.trim()) throw new Error("请填写评分规则");
        await api.createAnnotation({
          ...base, mode: "judge", rubric: rubric.trim(),
          min_score: Number(min) || 0, max_score: Number(max) || 10,
          pass_threshold: threshold.trim() ? Number(threshold) : null,
          source_result_set_id: annotator === "agent" && sourceRs ? sourceRs : null,
        });
      }
      setName(""); setRubric(""); setSuccess("标注作业已创建");
      await load();
      onChanged?.();
    } catch (err: any) {
      setError(err?.message || (editingJobId ? "更新标注作业失败" : "创建标注作业失败"));
    } finally {
      setCreating(false);
    }
  };

  const runJob = async (job: AnnotationJob) => {
    setBusyJob(job.id);
    setError(null);
    setSuccess(null);
    try {
      await api.runAnnotation(job.id);
      let current = await api.annotation(job.id);
      while (current.status === "running" || current.status === "pending") {
        await sleep(700);
        current = await api.annotation(job.id);
      }
      if (current.status !== "ready") throw new Error(current.error || "标注作业运行失败");
      setSuccess(`作业「${job.name}」就绪，修订 ${current.revision}，派生结果集 ${current.revisions[current.revisions.length - 1]?.result_set_id}`);
      await load();
      onChanged?.();
    } catch (err: any) {
      setError(err?.message || "运行标注作业失败");
    } finally {
      setBusyJob(null);
    }
  };

  const importJob = async (job: AnnotationJob, file: File) => {
    setBusyJob(job.id);
    setError(null);
    setSuccess(null);
    try {
      const result = await api.importAnnotation(job.id, file);
      setSuccess(`人工标注已导入「${job.name}」，修订 ${result.job.revision}，派生结果集 ${result.result_set.id}`);
      await load();
      onChanged?.();
    } catch (err: any) {
      setError(err?.message || "导入人工标注失败");
    } finally {
      setBusyJob(null);
      const ref = importRefs.current[job.id];
      if (ref) ref.value = "";
    }
  };

  return (
    <div className="form-stack">
      <section className="detail-card form-stack">
        <div className="detail-section-title">{editingJobId ? "编辑标注作业" : "新建标注作业"}</div>
        <div className="form-grid two">
          <Field label="作业名称" required><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：清晰性标注" disabled={creating} /></Field>
          {!modeLock && (
            <Field label="标注者">
              <div className="segmented">
                <button type="button" className={annotator === "agent" ? "active" : ""} onClick={() => setAnnotator("agent")} disabled={creating || !!editingJobId}>Agent（Qoder）</button>
                {editingHuman && (
                  <button type="button" className={annotator === "human" ? "active" : ""} onClick={() => { setAnnotator("human"); setMode("judge"); }} disabled={creating || !!editingJobId}>Human（导入）</button>
                )}
              </div>
            </Field>
          )}
        </div>
        {annotator === "agent" && !modeLock && (
          <Field label="模式" hint="judge 评判标注产出评分派生集；generate 按 output_schema 生产结构化预测派生集。">
            <div className="segmented">
              <button type="button" className={mode === "judge" ? "active" : ""} onClick={() => setMode("judge")} disabled={creating || !!editingJobId}>judge 评判</button>
              <button type="button" className={mode === "generate" ? "active" : ""} onClick={() => setMode("generate")} disabled={creating || !!editingJobId}>generate 生成</button>
            </div>
          </Field>
        )}
        {effectiveMode === "generate" ? (
          <>
            <Field label="任务/评分规则（可选）" hint="自定义任务或评分规则文本，会拼入生成提示词；留空则用通用处理指令。输入内容一律视为待评数据（防注入）。">
              <textarea className="textarea" rows={4} value={rubric} onChange={(e) => setRubric(e.target.value)} placeholder="例如：按清晰度/完整性/准确性/可执行性逐字段打分并给出总判定…" disabled={creating} />
            </Field>
            <div className="combination-toolbar">
              <button type="button" className="btn btn-outline btn-sm" disabled={creating} onClick={() => { setRubric(MULTIFIELD_PROMPT); setSchemaText(JSON.stringify(MULTIFIELD_SCHEMA, null, 2)); if (!name.trim()) setName("多字段评分"); }}>
                载入示例（多字段评分）
              </button>
              <span className="detail-note">一键预填多字段评分提示词全文与配套 output_schema。</span>
            </div>
            <Field label="输出模式 output_schema（JSON）" required hint="1–32 个字段；字段名以字母开头，类型限 string/number/integer/boolean/object/array/null。">
              <textarea className="textarea mono-input" rows={5} value={schemaText} onChange={(e) => setSchemaText(e.target.value)} disabled={creating} spellCheck={false} />
            </Field>
          </>
        ) : (
          <>
            <Field label="评分规则（Rubric）" required hint={annotator === "agent" ? "运行作业时发送给本机 Qoder 裁判；只接收样本输入、待评预测和规则。" : "用于人工导入评分时的口径说明。"}>
              <textarea className="textarea" rows={3} value={rubric} onChange={(e) => setRubric(e.target.value)} placeholder="说明如何根据待评输出给分" disabled={creating} />
            </Field>
            <div className="form-grid combination-score-grid">
              <Field label="规则版本" required><input className="input mono-input" value={version} onChange={(e) => setVersion(e.target.value)} disabled={creating} /></Field>
              <Field label="最低分" required><input className="input" type="number" step="any" value={min} onChange={(e) => setMin(e.target.value)} disabled={creating} /></Field>
              <Field label="最高分" required><input className="input" type="number" step="any" value={max} onChange={(e) => setMax(e.target.value)} disabled={creating} /></Field>
              <Field label="通过阈值（可选）"><input className="input" type="number" step="any" value={threshold} onChange={(e) => setThreshold(e.target.value)} disabled={creating} /></Field>
            </div>
            {annotator === "agent" && (
              <Field label="预测上下文结果集（可选）" hint="提供待评预测；作业逐样本读取该结果集的值作为 prediction。">
                <select className="select" value={sourceRs} onChange={(e) => setSourceRs(e.target.value)} disabled={creating}>
                  <option value="">无（仅按输入评分）</option>
                  {resultSets.filter((rs) => rs.status === "ready").map((rs) => <option key={rs.id} value={rs.id}>{rs.name} · {rs.row_count} 行</option>)}
                </select>
              </Field>
            )}
          </>
        )}
        {annotator === "agent" && <InfoBox>只有点击「运行」才调用本机 Qoder，可能消耗额度；失败逐样本隔离为 failed，不自动重试。</InfoBox>}
        {editingJobId && <InfoBox>编辑只改作业当前配置，历史修订与已冻结快照不变；改规则后需重跑作业，新快照才会使用新规则。</InfoBox>}
        <div className="modal-actions">
          {editingJobId && <button className="btn btn-ghost btn-sm" onClick={cancelEdit} disabled={creating}>取消编辑</button>}
          <button className="btn btn-primary btn-sm" onClick={() => void createJob()} disabled={creating}>
            {creating ? <Spinner size={14} /> : editingJobId ? <Pencil size={14} /> : <Plus size={14} />} {editingJobId ? "保存修改" : "创建作业"}
          </button>
        </div>
      </section>

      {error && <ErrorBox>{error}</ErrorBox>}
      {success && <div className="combination-toolbar" role="status"><span className="detail-note">{success}</span></div>}

      <section className="detail-stack tight">
        <div className="detail-section-head">
          <div className="detail-section-title">此数据集的标注作业</div>
          <button className="btn btn-outline btn-sm" onClick={() => void load()} disabled={loading}><RefreshCw size={14} /> 刷新</button>
        </div>
        {loading ? <div className="loading-row"><Spinner size={16} /> 正在加载标注作业…</div>
          : jobs.length === 0 ? <InfoBox>还没有标注作业。创建一个 agent（judge / generate）作业并运行，得到派生结果集后即可在阶段③勾选为评分列；human 作业可查看与导入。</InfoBox>
          : jobs.map((job) => (
            <div className="detail-card form-stack" key={job.id}>
              <div className="combination-toolbar">
                <strong>{job.name} <code className="muted">{job.id}</code></strong>
                <StatusPill status={job.status} label={`${job.annotator_type === "agent" ? "Agent" : "Human"} · ${job.mode === "generate" ? "生成" : "评判"} · ${runStatusLabel(job.status)}`} pulse={job.status === "running"} />
              </div>
              <div className="detail-note">模式 {job.mode} · 规则 {job.rule_version}{job.mode !== "generate" ? ` · ${job.min_score} 至 ${job.max_score}${job.pass_threshold != null ? ` · 通过阈值 ${job.pass_threshold}` : ""}` : ""} · 当前修订 {job.revision}</div>
              {job.config_stale && <div className="detail-note" role="status">⚠ 规则已修改但尚未重跑，最新修订仍是旧规则；重跑后新规则才生效。</div>}
              {job.mode === "generate"
                ? <p className="detail-note">output_schema：{JSON.stringify(job.output_schema)}</p>
                : <p className="detail-note">{job.rubric}</p>}
              {job.error && <ErrorBox>{job.error}</ErrorBox>}
              {job.revisions.length > 0 && (
                <div className="mini-list">
                  {job.revisions.map((rev) => (
                    <div key={rev.revision} className="mini-list-row">
                      <span>修订 {rev.revision}</span>
                      <code>{rev.result_set_id}</code>
                      <span className="muted">{rev.provenance.annotator}{rev.provenance.mode === "generate" ? " · 生成" : ""}{rev.provenance.simulated ? " · 模拟" : ""} · {fmtShortDate(rev.created_at)}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="combination-toolbar">
                {job.annotator_type === "agent" ? (
                  <button className="btn btn-primary btn-sm" onClick={() => void runJob(job)} disabled={busyJob === job.id || job.status === "running"}>
                    {busyJob === job.id ? <Spinner size={14} /> : <Play size={14} />} {job.revision > 0 ? "重跑（新修订）" : "运行"}
                  </button>
                ) : (
                  <>
                    <input ref={(el) => { importRefs.current[job.id] = el; }} type="file" accept=".csv,.xlsx,.json,.jsonl" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void importJob(job, f); }} />
                    <button className="btn btn-primary btn-sm" onClick={() => importRefs.current[job.id]?.click()} disabled={busyJob === job.id}>
                      {busyJob === job.id ? <Spinner size={14} /> : <Upload size={14} />} 导入评分（新修订）
                    </button>
                  </>
                )}
                <span className="detail-note">每次运行 / 导入产生新修订与新派生结果集，旧集不可变可读。</span>
                <button className="btn btn-outline btn-sm" onClick={() => startEdit(job)} disabled={busyJob === job.id || deletingJob === job.id || job.status === "running"}>
                  <Pencil size={14} /> 编辑
                </button>
                <button className="btn btn-ghost btn-sm btn-danger-text" onClick={() => void deleteJob(job)} disabled={busyJob === job.id || deletingJob === job.id || job.status === "running"}>
                  {deletingJob === job.id ? <Spinner size={14} /> : <Trash2 size={14} />} 删除
                </button>
              </div>
            </div>
          ))}
      </section>

      {onClose && <div className="modal-actions"><button className="btn btn-ghost" onClick={onClose}>关闭</button></div>}
    </div>
  );
}

export default function AnnotationJobModal({ project, dataset, resultSets, onClose, onChanged }: {
  project: Project;
  dataset: Dataset;
  resultSets: ResultSet[];
  onClose: () => void;
  onChanged?: () => void;
}) {
  return (
    <Modal title="标注作业" subtitle={`${project.name} · 数据集 ${dataset.name} · 把 agent 评分或生成落地为可复用派生结果集（旧 human 作业可读/可导入）`} onClose={onClose} size="lg" ariaLabel="标注作业">
      <AnnotationStagePanel project={project} dataset={dataset} resultSets={resultSets} onChanged={onChanged} onClose={onClose} />
    </Modal>
  );
}