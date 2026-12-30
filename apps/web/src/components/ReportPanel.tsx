import { useEffect, useMemo, useState } from "react";
import { Download, FileText, Filter, Plus, Trash2 } from "lucide-react";
import { api } from "../api";
import type { EvalReport, Execution, FilterOp, MetricAgg, MetricConfig, Project } from "../types";
import { fmtShortDate } from "../format";
import Markdown from "./Markdown";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const AGG_OPTIONS: { value: MetricAgg; label: string }[] = [
  { value: "mean", label: "均值 mean" },
  { value: "pass_rate", label: "通过率 pass_rate" },
  { value: "distribution", label: "分布 distribution" },
  { value: "count", label: "非空计数 count" },
];

const OP_OPTIONS: { value: FilterOp; label: string }[] = [
  { value: "eq", label: "等于" },
  { value: "ne", label: "不等于" },
  { value: "in", label: "属于（逗号分隔）" },
  { value: "gt", label: "大于" },
  { value: "lt", label: "小于" },
  { value: "contains", label: "包含" },
];

interface MetricRow {
  field: string;
  agg: MetricAgg;
  threshold: string;
}

interface FilterRow {
  column: string;
  op: FilterOp;
  valueText: string;
}

export default function ReportPanel({
  project,
  execution,
  executions,
  reports,
  reportId,
  onSelectExecution,
  onSelectReport,
  onGenerated,
  onToast,
}: {
  project: Project;
  execution: Execution | null;
  executions: Execution[];
  reports: EvalReport[];
  reportId: string | null;
  onSelectExecution: (execution: Execution) => void;
  onSelectReport: (report: EvalReport) => void;
  onGenerated: (report: EvalReport) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [metricRows, setMetricRows] = useState<MetricRow[]>([]);
  const [groupBy, setGroupBy] = useState("");
  const [filters, setFilters] = useState<FilterRow[]>([]);
  const [title, setTitle] = useState("");
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<EvalReport | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [rawColumns, setRawColumns] = useState<string[]>([]);

  const annotationColumns = useMemo(
    () => execution?.spec_snapshot?.dimensions?.flatMap((d) => d.fields.map((f) => `${d.id}.${f.key}`)) || [],
    [execution],
  );

  // 读取一行宽表，推断可用的原始列
  useEffect(() => {
    setRawColumns([]);
    setMetricRows([]);
    setGroupBy("");
    setFilters([]);
    if (!execution) return;
    let cancelled = false;
    api
      .executionWideRows(execution.id, 0, 1)
      .then((data) => {
        if (cancelled) return;
        const row = data.items[0] || {};
        const ann = new Set(execution.spec_snapshot?.dimensions?.flatMap((d) => d.fields.map((f) => `${d.id}.${f.key}`)) || []);
        setRawColumns(Object.keys(row).filter((key) => !ann.has(key)));
        const first = execution.spec_snapshot?.dimensions?.[0]?.fields[0];
        if (first) {
          const dim = execution.spec_snapshot.dimensions![0];
          setMetricRows([{ field: `${dim.id}.${first.key}`, agg: first.type === "number" || first.type === "integer" ? "mean" : "distribution", threshold: "3" }]);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [execution?.id]);

  // 加载选中报告的 markdown
  useEffect(() => {
    setDetail(null);
    if (!reportId) return;
    let cancelled = false;
    setDetailLoading(true);
    api
      .evalReport(reportId)
      .then((report) => {
        if (!cancelled) setDetail(report);
      })
      .catch((err: any) => {
        if (!cancelled) setError(err?.message || "加载报告失败");
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reportId]);

  const allColumns = useMemo(() => [...rawColumns, ...annotationColumns], [rawColumns, annotationColumns]);

  const patchMetric = (index: number, patch: Partial<MetricRow>) => {
    setMetricRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  };

  const patchFilter = (index: number, patch: Partial<FilterRow>) => {
    setFilters((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  };

  const buildConfig = (): MetricConfig | string => {
    const metrics = metricRows.filter((row) => row.field);
    if (!metrics.length) return "至少配置一个度量（选择标注列与聚合方式）";
    const config: MetricConfig = {
      metrics: metrics.map((row) => ({
        field: row.field,
        agg: row.agg,
        ...(row.agg === "pass_rate" ? { params: { threshold: Number(row.threshold) || 0 } } : {}),
      })),
    };
    if (groupBy) config.group_by = [groupBy];
    const activeFilters = filters.filter((f) => f.column && f.valueText.trim());
    if (activeFilters.length) {
      config.filters = activeFilters.map((f) => ({
        column: f.column,
        op: f.op,
        value:
          f.op === "in"
            ? f.valueText.split(/[,，]/).map((s) => s.trim()).filter(Boolean)
            : f.op === "gt" || f.op === "lt"
              ? Number(f.valueText)
              : f.valueText.trim(),
      }));
    }
    return config;
  };

  const generate = async () => {
    if (!execution) return;
    const config = buildConfig();
    if (typeof config === "string") {
      setError(config);
      return;
    }
    setError(null);
    setGenerating(true);
    try {
      const report = await api.createEvalReport(execution.id, { title: title.trim() || undefined, metric_config: config });
      onGenerated(report);
      setDetail(report);
      onToast("success", `报告「${report.title}」已生成`);
    } catch (err: any) {
      setError(err?.message || "生成报告失败");
    } finally {
      setGenerating(false);
    }
  };

  const download = (format: "md" | "json" | "csv") => {
    if (!detail) return;
    window.open(api.evalReportDownloadUrl(detail.id, format), "_blank");
  };

  const finished = execution && ["succeeded", "cancelled", "failed"].includes(execution.status);

  return (
    <div className="form-stack">
      <section className="detail-card form-stack">
        <div className="detail-section-title">报告数据源</div>
        <label className="field">
          <span className="field-label">以哪份执行数据为准</span>
          <select
            className="select"
            value={execution?.id || ""}
            onChange={(e) => { const exe = executions.find((x) => x.id === e.target.value); if (exe) onSelectExecution(exe); }}
            disabled={generating || executions.length === 0}
          >
            {executions.length === 0 && <option value="">请先在阶段 3 发起执行</option>}
            {executions.map((exe) => (
              <option key={exe.id} value={exe.id}>{exe.name}（{exe.processed}/{exe.total} · {exe.status}）</option>
            ))}
          </select>
          <span className="field-hint">报告基于所选执行的标注宽表统计；切换执行会重置度量配置。仅已结束的执行可生成报告。</span>
        </label>
      </section>

      {!execution && <InfoBox>请先在阶段 3 发起执行；执行结束后即可配置度量并生成报告。</InfoBox>}
      {execution && !finished && <InfoBox>执行尚未结束（{execution.status}），结束后可生成报告。</InfoBox>}

      {execution && finished && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">度量配置 · {execution.name}</div>
          <div className="detail-note">在标注列上配置聚合度量；可按原始列分桶、按条件过滤样本。</div>

          <div className="field">
            <span className="field-label">度量</span>
            {metricRows.map((row, index) => (
              <div key={index} className="spec-field-row">
                <select className="select" value={row.field} onChange={(e) => patchMetric(index, { field: e.target.value })} disabled={generating}>
                  <option value="">选择标注列…</option>
                  {annotationColumns.map((col) => (
                    <option key={col} value={col}>{col}</option>
                  ))}
                </select>
                <select className="select" value={row.agg} onChange={(e) => patchMetric(index, { agg: e.target.value as MetricAgg })} disabled={generating}>
                  {AGG_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
                {row.agg === "pass_rate" && (
                  <input
                    className="input"
                    type="number"
                    value={row.threshold}
                    onChange={(e) => patchMetric(index, { threshold: e.target.value })}
                    placeholder="通过阈值"
                    aria-label="通过阈值"
                    disabled={generating}
                  />
                )}
                <button className="mini-btn" title="删除度量" disabled={generating} onClick={() => setMetricRows((prev) => prev.filter((_, i) => i !== index))}>
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
            <button
              className="btn btn-ghost btn-sm"
              disabled={generating || !annotationColumns.length}
              onClick={() => setMetricRows((prev) => [...prev, { field: annotationColumns[0] || "", agg: "mean", threshold: "3" }])}
            >
              <Plus size={13} /> 添加度量
            </button>
          </div>

          <div className="spec-dim-head">
            <Field label="分桶列（group_by，可选）" hint="按原始列的取值分组统计。">
              <select className="select" value={groupBy} onChange={(e) => setGroupBy(e.target.value)} disabled={generating}>
                <option value="">不分桶</option>
                {rawColumns.map((col) => (
                  <option key={col} value={col}>{col}</option>
                ))}
              </select>
            </Field>
            <Field label="报告标题（可选）">
              <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={`评测报告 · ${execution.name}`} disabled={generating} />
            </Field>
          </div>

          <div className="field">
            <span className="field-label"><Filter size={12} /> 过滤条件（可选）</span>
            {filters.map((row, index) => (
              <div key={index} className="spec-field-row">
                <select className="select" value={row.column} onChange={(e) => patchFilter(index, { column: e.target.value })} disabled={generating}>
                  <option value="">选择列…</option>
                  {allColumns.map((col) => (
                    <option key={col} value={col}>{col}</option>
                  ))}
                </select>
                <select className="select" value={row.op} onChange={(e) => patchFilter(index, { op: e.target.value as FilterOp })} disabled={generating}>
                  {OP_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
                <input className="input" value={row.valueText} onChange={(e) => patchFilter(index, { valueText: e.target.value })} placeholder="值" disabled={generating} />
                <button className="mini-btn" title="删除条件" disabled={generating} onClick={() => setFilters((prev) => prev.filter((_, i) => i !== index))}>
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
            <button className="btn btn-ghost btn-sm" disabled={generating} onClick={() => setFilters((prev) => [...prev, { column: "", op: "eq", valueText: "" }])}>
              <Plus size={13} /> 添加过滤条件
            </button>
          </div>

          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="form-actions">
            <button className="btn btn-primary btn-sm" onClick={() => void generate()} disabled={generating}>
              {generating ? <Spinner size={13} /> : <FileText size={13} />}
              {generating ? "正在生成…" : "生成报告"}
            </button>
          </div>
        </section>
      )}

      {reports.length > 0 && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">历史报告</div>
          <div className="list-cards">
            {reports.map((report) => (
              <div key={report.id} className={`list-card ${report.id === reportId ? "active" : ""}`}>
                <button className="list-card-main" onClick={() => onSelectReport(report)}>
                  <div className="list-card-icon">
                    <FileText size={16} />
                  </div>
                  <div className="list-card-body">
                    <div className="list-card-title">{report.title}</div>
                    <div className="list-card-sub">
                      {report.metrics?.filtered_rows ?? "—"} 行参与统计 · {fmtShortDate(report.created_at)}
                    </div>
                  </div>
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {detailLoading && <div className="loading-row"><Spinner size={16} /> 正在加载报告…</div>}
      {detail && (
        <section className="detail-card form-stack">
          <div className="combination-toolbar">
            <div className="detail-section-title">{detail.title}</div>
            <div className="report-toolbar-actions">
              <button className="btn btn-outline btn-sm" onClick={() => download("md")}><Download size={13} /> Markdown</button>
              <button className="btn btn-outline btn-sm" onClick={() => download("json")}><Download size={13} /> JSON</button>
              <button className="btn btn-outline btn-sm" onClick={() => download("csv")}><Download size={13} /> 宽表 CSV</button>
            </div>
          </div>
          <div className="detail-note">
            样本总数 {detail.metrics?.total_rows ?? "—"} · 过滤后 {detail.metrics?.filtered_rows ?? "—"} · 项目 {project.name}
          </div>
          {detail.markdown ? <Markdown>{detail.markdown}</Markdown> : <div className="field-hint standalone">报告内容为空。</div>}
        </section>
      )}
    </div>
  );
}