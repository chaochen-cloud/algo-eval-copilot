import { useEffect, useMemo, useState } from "react";
import { Layers, Network, Plus, Save, Sparkles, Trash2 } from "lucide-react";
import { api } from "../api";
import type { EvalSpec, EvalTable, Project, SpecDimension, SpecField, SpecFieldType, SpecWidePreview } from "../types";
import { fmtShortDate } from "../format";
import DataTable from "./DataTable";
import AgentModelPicker, { type AgentModelChoice } from "./AgentModelPicker";
import SpecMindMap from "./SpecMindMap";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const FIELD_TYPES: { value: SpecFieldType; label: string }[] = [
  { value: "number", label: "数值 number" },
  { value: "integer", label: "整数 integer" },
  { value: "boolean", label: "布尔 boolean" },
  { value: "string", label: "文本 string" },
  { value: "enum", label: "枚举 enum" },
  { value: "array", label: "数组 array" },
];

function emptyField(): SpecField {
  return { key: "", type: "number", score_range: [0, 5], description: "" };
}

function emptyDimension(index: number): SpecDimension {
  return { id: `dim_${index}`, name: "", rules: "", fields: [emptyField()] };
}

function cleanId(text: string): string {
  return text.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
}

export default function SpecEditor({
  project,
  table,
  specs,
  currentSpecId,
  onSelectSpec,
  onSaved,
  onDeleted,
  onToast,
}: {
  project: Project;
  table: EvalTable | null;
  specs: EvalSpec[];
  currentSpecId: string | null;
  onSelectSpec: (spec: EvalSpec) => void;
  onSaved: (spec: EvalSpec) => void;
  onDeleted: (id: string) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const current = specs.find((s) => s.id === currentSpecId) || null;
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [rules, setRules] = useState("");
  const [dimensions, setDimensions] = useState<SpecDimension[]>([emptyDimension(1)]);
  const [inputColumns, setInputColumns] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<SpecWidePreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [mindMapSpec, setMindMapSpec] = useState<EvalSpec | null>(null);
  const [aiDescription, setAiDescription] = useState("");
  const [aiAgentModel, setAiAgentModel] = useState<AgentModelChoice>({ agent_profile_id: "qoder", model: null });
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);

  const generateWithAI = async () => {
    if (!aiDescription.trim()) {
      setAiError("请先描述你要评估的内容与关心的要点");
      return;
    }
    setAiGenerating(true);
    setAiError(null);
    try {
      const draft = await api.generateSpec({
        project_id: project.id,
        description: aiDescription.trim(),
        eval_table_id: table?.id,
        agent_profile_id: aiAgentModel.agent_profile_id,
        model: aiAgentModel.model || undefined,
      });
      setEditingId(null);
      setName(draft.name || "AI 生成规范");
      setRules(draft.rules || "");
      setDimensions(draft.dimensions?.length ? draft.dimensions.map((d) => ({ ...d, fields: d.fields.map((f) => ({ ...f })) })) : [emptyDimension(1)]);
      setInputColumns(draft.input_columns || []);
      setError(null);
      onToast("success", "AI 规范草稿已生成，请审阅修改后保存");
    } catch (err: any) {
      setAiError(err?.message || "AI 生成规范失败");
    } finally {
      setAiGenerating(false);
    }
  };

  const loadSpecIntoEditor = (spec: EvalSpec) => {
    setEditingId(spec.id);
    setName(spec.name);
    setDescription(spec.description || "");
    setRules(spec.rules || "");
    setDimensions(spec.dimensions.length ? spec.dimensions.map((d) => ({ ...d, fields: d.fields.map((f) => ({ ...f })) })) : [emptyDimension(1)]);
    setInputColumns(spec.input_columns || []);
    setError(null);
  };

  useEffect(() => {
    if (current) loadSpecIntoEditor(current);
  }, [current?.id, current?.version]);

  useEffect(() => {
    setPreview(null);
    if (!current || !table || table.status !== "ready") return;
    let cancelled = false;
    setPreviewLoading(true);
    api
      .specWidePreview(current.id, table.id)
      .then((data) => {
        if (!cancelled) setPreview(data);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [current?.id, current?.version, table?.id, table?.status]);

  const annotationColumns = useMemo(
    () => dimensions.flatMap((dim) => dim.fields.filter((f) => f.key.trim()).map((f) => `${dim.id}.${f.key.trim()}`)),
    [dimensions],
  );

  const resetEditor = () => {
    setEditingId(null);
    setName("");
    setDescription("");
    setRules("");
    setDimensions([emptyDimension(1)]);
    setInputColumns(table ? table.columns.map((c) => c.key).filter((k) => k !== "sample_id") : []);
    setError(null);
  };

  const patchDimension = (index: number, patch: Partial<SpecDimension>) => {
    setDimensions((prev) => prev.map((d, i) => (i === index ? { ...d, ...patch } : d)));
  };

  const patchField = (dimIndex: number, fieldIndex: number, patch: Partial<SpecField>) => {
    setDimensions((prev) =>
      prev.map((d, i) =>
        i === dimIndex ? { ...d, fields: d.fields.map((f, j) => (j === fieldIndex ? { ...f, ...patch } : f)) } : d,
      ),
    );
  };

  const toggleInputColumn = (key: string) => {
    setInputColumns((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const validate = (): string | null => {
    if (!name.trim()) return "请填写规范名称";
    if (!dimensions.length || dimensions.length > 20) return "需要 1–20 个标注维度";
    const ids = new Set<string>();
    for (const dim of dimensions) {
      const id = cleanId(dim.id);
      if (!id) return "每个维度需要英文 ID（字母 / 数字 / 下划线）";
      if (ids.has(id)) return `维度 ID 重复：${id}`;
      ids.add(id);
      if (!dim.name.trim()) return `维度 ${id} 需要名称`;
      if (!dim.fields.length || dim.fields.length > 32) return `维度 ${id} 需要 1–32 个标注字段`;
      const keys = new Set<string>();
      for (const field of dim.fields) {
        const key = cleanId(field.key);
        if (!key) return `维度 ${id} 的每个字段需要 key`;
        if (keys.has(key)) return `维度 ${id} 字段 key 重复：${key}`;
        keys.add(key);
        if (field.type === "enum" && !(field.enum || []).length) return `维度 ${id} 字段 ${key} 的枚举值不能为空`;
        if ((field.type === "number" || field.type === "integer") && field.score_range && field.score_range[0] >= field.score_range[1]) {
          return `维度 ${id} 字段 ${key} 的分数范围须 min < max`;
        }
      }
    }
    return null;
  };

  const save = async () => {
    const problem = validate();
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    const payload = {
      name: name.trim(),
      description: description.trim(),
      rules,
      dimensions: dimensions.map((dim) => ({
        ...dim,
        id: cleanId(dim.id),
        name: dim.name.trim(),
        fields: dim.fields.map((field) => {
          const next: SpecField = { key: cleanId(field.key), type: field.type, description: field.description || "" };
          if ((field.type === "number" || field.type === "integer") && field.score_range) next.score_range = field.score_range;
          if (field.type === "enum") next.enum = field.enum || [];
          return next;
        }),
      })),
      input_columns: inputColumns,
    };
    setSaving(true);
    try {
      const spec = editingId ? await api.updateEvalSpec(editingId, payload) : await api.createEvalSpec(project.id, payload);
      onSaved(spec);
      loadSpecIntoEditor(spec);
      onToast("success", `规范「${spec.name}」已保存（v${spec.version}），产出 ${spec.annotation_columns.length} 个标注列`);
    } catch (err: any) {
      setError(err?.message || "保存规范失败");
    } finally {
      setSaving(false);
    }
  };

  const removeSpec = async (spec: EvalSpec) => {
    if (!window.confirm(`删除规范「${spec.name}」（${spec.annotation_columns.length} 个标注列）？删除后不可恢复；若已被执行引用将无法删除。`)) return;
    setDeletingId(spec.id);
    try {
      await api.deleteEvalSpec(spec.id);
      onDeleted(spec.id);
      if (editingId === spec.id) resetEditor();
      onToast("success", `规范「${spec.name}」已删除`);
    } catch (err: any) {
      onToast("error", `删除失败：${err?.message || err}`);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="form-stack">
      {!table && <InfoBox>请先在阶段 1 上传或选用评测表，规范需要基于评测表的列选择输入列。</InfoBox>}

      <section className="detail-card form-stack">
        <div className="detail-section-title">已有规范 · {specs.length}</div>
        {specs.length === 0 ? (
          <div className="field-hint standalone">还没有规范，在下方编辑并保存第一个标注规范。</div>
        ) : (
          <div className="list-cards list-scroll-cap">
            {specs.map((spec) => (
              <div key={spec.id} className={`list-card ${spec.id === currentSpecId ? "active" : ""}`}>
                <button
                  className="list-card-main"
                  onClick={() => {
                    onSelectSpec(spec);
                    loadSpecIntoEditor(spec);
                  }}
                >
                  <div className="list-card-icon">
                    <Layers size={16} />
                  </div>
                  <div className="list-card-body">
                    <div className="list-card-title">{spec.name}</div>
                    <div className="list-card-sub">
                      v{spec.version} · {spec.dimensions.length} 个维度 · {spec.annotation_columns.length} 个标注列 · {fmtShortDate(spec.updated_at)}
                    </div>
                  </div>
                </button>
                <button className="mini-btn" title="查看规范思维导图" onClick={() => setMindMapSpec(spec)}>
                  <Network size={14} />
                </button>
                <button className="mini-btn" title="删除规范" disabled={deletingId === spec.id} onClick={() => void removeSpec(spec)}>
                  {deletingId === spec.id ? <Spinner size={13} /> : <Trash2 size={14} />}
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="detail-card detail-card-primary form-stack">
        <div className="detail-section-title">AI 生成规范</div>
        <div className="detail-note">用自然语言描述你要评估的内容与关心的要点，AI 自动生成结构化规范草稿（维度/字段/规则），填入下方编辑器供你审阅修改后保存。</div>
        <Field label="评估诉求描述" required>
          <textarea
            className="textarea"
            rows={4}
            value={aiDescription}
            onChange={(e) => setAiDescription(e.target.value)}
            placeholder="例如：评估客服回答的质量，关心是否准确回应问题、信息是否完整、是否给出可操作的下一步，按 0–10 打分并判定是否合格。"
            disabled={aiGenerating}
          />
        </Field>
        <AgentModelPicker value={aiAgentModel} onChange={setAiAgentModel} disabled={aiGenerating} modelLabel="生成模型" />
        <span className="field-hint standalone">{table ? `将参考评测表「${table.name}」的列生成 input_columns。` : "未选评测表时不约束输入列。"}</span>
        {aiError && <ErrorBox>{aiError}</ErrorBox>}
        <div className="form-actions sticky">
          <button className="btn btn-primary" onClick={() => void generateWithAI()} disabled={aiGenerating || !aiDescription.trim()}>
            {aiGenerating ? <Spinner size={14} /> : <Sparkles size={14} />}
            {aiGenerating ? "AI 生成中…" : "AI 生成规范"}
          </button>
        </div>
      </section>

      <section className="detail-card form-stack">
        <div className="combination-toolbar">
          <div className="detail-section-title">{editingId ? "编辑规范" : "新建规范"}</div>
          <button className="btn btn-ghost btn-sm" onClick={resetEditor} disabled={saving}>
            <Plus size={13} /> 新建规范
          </button>
        </div>
        <Field label="规范名称" required>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：RFQ 结构化质量评判" disabled={saving} />
        </Field>
        <Field label="描述（可选）">
          <textarea className="textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} disabled={saving} />
        </Field>
        <Field label="全局规则（自然语言）" hint="适用于所有维度的总体要求，会随每个样本一起发送给评判模型。">
          <textarea className="textarea" rows={4} value={rules} onChange={(e) => setRules(e.target.value)} placeholder="例如：只依据输入内容判断；输出必须是 JSON 对象；不确定时给低分并说明理由。" disabled={saving} />
        </Field>

        <div className="field">
          <span className="field-label">输入列（来自评测表）</span>
          {table ? (
            <div className="chip-select">
              {table.columns.map((col) => (
                <button
                  key={col.key}
                  type="button"
                  className={`select-chip ${inputColumns.includes(col.key) ? "active" : ""}`}
                  onClick={() => toggleInputColumn(col.key)}
                  disabled={saving}
                >
                  {col.key}
                </button>
              ))}
            </div>
          ) : (
            <span className="field-hint">选择评测表后可勾选输入列。</span>
          )}
          <span className="field-hint">勾选的列会作为评判输入；未勾选时默认发送整行。</span>
        </div>

        {dimensions.map((dim, dimIndex) => (
          <div key={dimIndex} className="spec-dim-card">
            <div className="combination-toolbar">
              <strong>维度 {dimIndex + 1}</strong>
              <button
                className="mini-btn"
                title="删除维度"
                disabled={saving || dimensions.length <= 1}
                onClick={() => setDimensions((prev) => prev.filter((_, i) => i !== dimIndex))}
              >
                <Trash2 size={14} />
              </button>
            </div>
            <div className="spec-dim-head">
              <Field label="维度 ID" required hint="标注列前缀，如 relevance。">
                <input className="input" value={dim.id} onChange={(e) => patchDimension(dimIndex, { id: e.target.value })} disabled={saving} />
              </Field>
              <Field label="维度名称" required>
                <input className="input" value={dim.name} onChange={(e) => patchDimension(dimIndex, { name: e.target.value })} placeholder="例如：相关性" disabled={saving} />
              </Field>
            </div>
            <Field label="维度规则（自然语言）">
              <textarea
                className="textarea"
                rows={3}
                value={dim.rules}
                onChange={(e) => patchDimension(dimIndex, { rules: e.target.value })}
                placeholder="描述该维度的判断标准、打分尺度与边界情况…"
                disabled={saving}
              />
            </Field>
            <div className="field">
              <span className="field-label">标注字段（输出列 {dim.id || "dim"}.*）</span>
              {dim.fields.map((field, fieldIndex) => (
                <div key={fieldIndex} className="spec-field-row">
                  <input
                    className="input"
                    value={field.key}
                    onChange={(e) => patchField(dimIndex, fieldIndex, { key: e.target.value })}
                    placeholder="key，如 score"
                    disabled={saving}
                  />
                  <select
                    className="select"
                    value={field.type}
                    onChange={(e) => {
                      const type = e.target.value as SpecFieldType;
                      const patch: Partial<SpecField> = { type };
                      if ((type === "number" || type === "integer") && !field.score_range) patch.score_range = [0, 5];
                      if (type === "enum" && !field.enum) patch.enum = [];
                      patchField(dimIndex, fieldIndex, patch);
                    }}
                    disabled={saving}
                  >
                    {FIELD_TYPES.map((t) => (
                      <option key={t.value} value={t.value}>{t.label}</option>
                    ))}
                  </select>
                  {(field.type === "number" || field.type === "integer") && (
                    <span className="spec-range">
                      <input
                        className="input"
                        type="number"
                        value={field.score_range?.[0] ?? 0}
                        onChange={(e) => patchField(dimIndex, fieldIndex, { score_range: [Number(e.target.value), field.score_range?.[1] ?? 5] })}
                        disabled={saving}
                        aria-label="最小值"
                      />
                      <span>–</span>
                      <input
                        className="input"
                        type="number"
                        value={field.score_range?.[1] ?? 5}
                        onChange={(e) => patchField(dimIndex, fieldIndex, { score_range: [field.score_range?.[0] ?? 0, Number(e.target.value)] })}
                        disabled={saving}
                        aria-label="最大值"
                      />
                    </span>
                  )}
                  {field.type === "enum" && (
                    <input
                      className="input"
                      value={(field.enum || []).join(", ")}
                      onChange={(e) => patchField(dimIndex, fieldIndex, { enum: e.target.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean) })}
                      placeholder="枚举值，逗号分隔"
                      disabled={saving}
                    />
                  )}
                  <input
                    className="input"
                    value={field.description || ""}
                    onChange={(e) => patchField(dimIndex, fieldIndex, { description: e.target.value })}
                    placeholder="字段说明（可选）"
                    disabled={saving}
                  />
                  <button
                    className="mini-btn"
                    title="删除字段"
                    disabled={saving || dim.fields.length <= 1}
                    onClick={() => patchDimension(dimIndex, { fields: dim.fields.filter((_, j) => j !== fieldIndex) })}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
              <button
                className="btn btn-ghost btn-sm"
                disabled={saving || dim.fields.length >= 32}
                onClick={() => patchDimension(dimIndex, { fields: [...dim.fields, emptyField()] })}
              >
                <Plus size={13} /> 添加字段
              </button>
            </div>
          </div>
        ))}
        <button
          className="btn btn-outline btn-sm"
          disabled={saving || dimensions.length >= 20}
          onClick={() => setDimensions((prev) => [...prev, emptyDimension(prev.length + 1)])}
        >
          <Plus size={13} /> 添加维度
        </button>

        {annotationColumns.length > 0 && (
          <div className="field">
            <span className="field-label">将产出的标注列</span>
            <div className="chip-select">
              {annotationColumns.map((col) => (
                <span key={col} className="select-chip active">{col}</span>
              ))}
            </div>
          </div>
        )}

        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="form-actions sticky">
          <button className="btn btn-primary" onClick={() => void save()} disabled={saving}>
            {saving ? <Spinner size={14} /> : <Save size={14} />}
            {saving ? "正在保存…" : editingId ? "保存修改" : "创建规范"}
          </button>
        </div>
      </section>

      {current && table && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">宽表骨架预览</div>
          <div className="detail-note">原始列 + 标注列（{"{维度}.{字段}"}），标注值在执行后填入。</div>
          {previewLoading ? (
            <div className="loading-row"><Spinner size={16} /> 正在生成宽表骨架…</div>
          ) : preview ? (
            <DataTable
              columns={[...preview.raw_columns.map((c) => c.key), ...preview.annotation_columns]}
              rows={preview.rows}
              total={preview.rows.length}
              offset={0}
              limit={Math.max(1, preview.rows.length)}
              onOffsetChange={() => undefined}
              highlightColumns={preview.annotation_columns}
              emptyText="评测表暂无数据行"
              tall
            />
          ) : (
            <div className="field-hint standalone">保存规范后可预览宽表骨架。</div>
          )}
        </section>
      )}
      {mindMapSpec && <SpecMindMap spec={mindMapSpec} onClose={() => setMindMapSpec(null)} />}
    </div>
  );
}