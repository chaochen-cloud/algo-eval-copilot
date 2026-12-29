import { useState } from "react";
import { RotateCcw, Save } from "lucide-react";
import type { EvalRun, ReportConfig } from "../types";
import { metricLabel } from "../format";
import { Field, Spinner } from "./ui";

type SectionKey = keyof NonNullable<ReportConfig["sections"]>;

const SECTION_LABELS: { key: SectionKey; label: string }[] = [
  { key: "basic", label: "基本信息" },
  { key: "quality", label: "数据质量" },
  { key: "metrics", label: "指标总览" },
  { key: "perClass", label: "分类别指标" },
  { key: "confusion", label: "混淆矩阵" },
  { key: "samples", label: "样本判定明细" },
  { key: "slices", label: "分桶指标" },
  { key: "warnings", label: "告警与说明" },
  { key: "scoreStatus", label: "评分状态（快照）" },
  { key: "perDimension", label: "逐列指标（快照）" },
  { key: "rubricConfig", label: "评分配置（快照）" },
  { key: "gate", label: "晋升门禁（对比）" },
];

function runMetricNames(run: EvalRun | null): string[] {
  if (!run) return [];
  if (run.summary?.combination) {
    return Array.from(new Set((run.metric_results || []).flatMap((dim) => Object.keys(dim.metrics || {}))));
  }
  return Object.keys(run.metrics || {});
}

export default function Stage4ConfigPanel({ run, initial, onSave, saving }: {
  run: EvalRun | null;
  initial?: ReportConfig | null;
  onSave: (config: ReportConfig | null) => Promise<void> | void;
  saving?: boolean;
}) {
  const [sections, setSections] = useState<Record<string, boolean>>(() => {
    const base: Record<string, boolean> = {};
    for (const { key } of SECTION_LABELS) base[key] = initial?.sections?.[key] ?? true;
    return base;
  });
  const [metrics, setMetrics] = useState<string[] | null>(initial?.metrics ?? null);
  const [sliceFields, setSliceFields] = useState<string[] | null>(initial?.sliceFields ?? null);
  const [dimensions, setDimensions] = useState<string[] | null>(initial?.dimensions ?? null);
  const [thresholds, setThresholds] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.entries(initial?.thresholds ?? {}).map(([id, value]) => [id, String(value)])));
  const [sampleLimit, setSampleLimit] = useState<string>(initial?.sampleLimit != null ? String(initial.sampleLimit) : "20");

  const metricOptions = runMetricNames(run);
  const sliceOptions = Object.keys(run?.slices || {});
  const dimensionOptions = run?.summary?.combination?.dimensions ?? [];
  const scoreableColumns = dimensionOptions.filter((dim) => dim.method === "agent" || dim.method === "human");

  const toggleSection = (key: string) => setSections((prev) => ({ ...prev, [key]: !prev[key] }));
  const toggleMetric = (name: string) => setMetrics((prev) => {
    const current = prev ?? metricOptions;
    const next = current.includes(name) ? current.filter((n) => n !== name) : [...current, name];
    return next.length === metricOptions.length ? null : next;
  });
  const toggleSlice = (name: string) => setSliceFields((prev) => {
    const current = prev ?? sliceOptions;
    const next = current.includes(name) ? current.filter((n) => n !== name) : [...current, name];
    return next.length === sliceOptions.length ? null : next;
  });

  const toggleDimension = (id: string) => setDimensions((prev) => {
    const current = prev ?? dimensionOptions.map((d) => d.id);
    const next = current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
    return next.length === dimensionOptions.length ? null : next;
  });

  const save = () => {
    const limit = Number(sampleLimit);
    const thresholdOverrides = Object.fromEntries(
      Object.entries(thresholds).filter(([, value]) => value.trim() !== "").map(([id, value]) => [id, Number(value)]),
    );
    const config: ReportConfig = {
      sections: Object.fromEntries(SECTION_LABELS.map(({ key }) => [key, sections[key] ?? true])),
      metrics,
      sliceFields,
      dimensions,
      thresholds: Object.keys(thresholdOverrides).length ? thresholdOverrides : null,
      sampleLimit: Number.isFinite(limit) && limit > 0 ? Math.floor(limit) : 20,
    };
    void onSave(config);
  };

  const resetAll = () => {
    const base: Record<string, boolean> = {};
    for (const { key } of SECTION_LABELS) base[key] = true;
    setSections(base);
    setMetrics(null);
    setSliceFields(null);
    setDimensions(null);
    setThresholds({});
    setSampleLimit("20");
    void onSave(null);
  };

  return (
    <div className="detail-card form-stack">
      <div className="detail-section-title">报告结构配置</div>
      <div className="field">
        <span className="field-label">报告板块</span>
        <div className="chip-select">
          {SECTION_LABELS.map(({ key, label }) => (
            <button key={key} type="button" className={`select-chip ${sections[key] ? "active" : ""}`} onClick={() => toggleSection(key)} disabled={saving}>{label}</button>
          ))}
        </div>
        <span className="field-hint">关闭的板块不写入生成的报告 markdown；不适用于当前运行类型的板块自动忽略。</span>
      </div>
      {metricOptions.length > 0 && (
        <div className="field">
          <span className="field-label">纳入报告的指标</span>
          <div className="chip-select">
            {metricOptions.map((name) => (
              <button key={name} type="button" className={`select-chip ${(metrics ?? metricOptions).includes(name) ? "active" : ""}`} onClick={() => toggleMetric(name)} disabled={saving}>{metricLabel(name)}</button>
            ))}
          </div>
        </div>
      )}
      {dimensionOptions.length > 0 && (
        <div className="field">
          <span className="field-label">评分列</span>
          <div className="chip-select">
            {dimensionOptions.map((dim) => (
              <button key={dim.id} type="button" className={`select-chip ${(dimensions ?? dimensionOptions.map((d) => d.id)).includes(dim.id) ? "active" : ""}`} onClick={() => toggleDimension(dim.id)} disabled={saving}>{dim.name}</button>
            ))}
          </div>
          <span className="field-hint">选中的评分列写入报告的逐列板块与样本明细，并作为宽表预览 / 导出的默认评估列；全不选等同于全选。</span>
        </div>
      )}
      {scoreableColumns.length > 0 && (
        <div className="field">
          <span className="field-label">通过阈值覆盖（仅本报告）</span>
          <div className="form-grid two">
            {scoreableColumns.map((dim) => (
              <label className="field" key={dim.id}>
                <span className="field-label">{dim.name}</span>
                <input
                  className="input"
                  type="number"
                  step="any"
                  min={dim.min_score ?? 0}
                  max={dim.max_score ?? 10}
                  value={thresholds[dim.id] ?? ""}
                  placeholder={dim.pass_threshold != null ? `作业阈值 ${dim.pass_threshold}` : "作业未设阈值"}
                  onChange={(e) => setThresholds((prev) => ({ ...prev, [dim.id]: e.target.value }))}
                  disabled={saving}
                />
              </label>
            ))}
          </div>
          <span className="field-hint">留空沿用作业阈值；填写后仅按新阈值重算本报告的通过率，不改快照存储指标与晋升门禁。阈值须在该列评分范围内。</span>
        </div>
      )}
      {sliceOptions.length > 0 && (
        <div className="field">
          <span className="field-label">纳入报告的分桶字段</span>
          <div className="chip-select">
            {sliceOptions.map((name) => (
              <button key={name} type="button" className={`select-chip ${(sliceFields ?? sliceOptions).includes(name) ? "active" : ""}`} onClick={() => toggleSlice(name)} disabled={saving}>{name}</button>
            ))}
          </div>
        </div>
      )}
      <Field label="样本判定明细条数上限" hint="结构化任务（RAG / Agent）报告中每个指标展示的判定明细条数，默认 20。">
        <input className="input" type="number" min={1} step={1} value={sampleLimit} onChange={(e) => setSampleLimit(e.target.value)} disabled={saving} />
      </Field>
      <div className="modal-actions">
        <button className="btn btn-outline btn-sm" onClick={resetAll} disabled={saving}>
          <RotateCcw size={14} /> 恢复全开（全部板块）
        </button>
        <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
          {saving ? <Spinner size={14} /> : <Save size={14} />} 保存报告配置
        </button>
      </div>
      <span className="field-hint">保存只记录配置；与已生成报告的配置不同时阶段 4 标记 stale，点击「生成报告」按新配置重新生成。</span>
    </div>
  );
}