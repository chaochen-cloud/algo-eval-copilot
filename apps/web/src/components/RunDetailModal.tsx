import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowLeftRight,
  ArrowUpRight,
  BarChart3,
  Download,
  FileText,
  Info,
  Minus,
  Play,
  RefreshCw,
  Table2,
  Upload,
  ClipboardCheck,
  ShieldCheck,
} from "lucide-react";
import { api, ApiError } from "../api";
import {
  DIMENSION_METHOD_LABELS, DIMENSION_SCOPE_LABELS, DIMENSION_STATUS_LABELS,
  type CombinationChangeCell, type CombinationComparison, type Comparison, type ComparisonMetric,
  type Dimension, type DimensionCounts, type EvalRun, type MetricResult, type ReportInfo,
  type SampleDimension, type SampleRow,
} from "../types";
import {
  TASK_LABELS,
  briefValue,
  fmtDate,
  fmtNumber,
  fmtPercent,
  fmtShortDate,
  fmtSigned,
  metricLabel,
  primaryMetricName,
  runStatusLabel,
} from "../format";
import Markdown from "./Markdown";
import { ErrorBox, Field, InfoBox, Modal, Spinner, StatusPill } from "./ui";

type TabKey = "overview" | "samples" | "compare" | "review" | "report";
const SAMPLE_PAGE_SIZE = 50;

const TABS: { key: TabKey; label: string; icon: any }[] = [
  { key: "overview", label: "概览", icon: BarChart3 },
  { key: "samples", label: "样本", icon: Table2 },
  { key: "compare", label: "对比", icon: ArrowLeftRight },
  { key: "review", label: "人工评分", icon: ClipboardCheck },
  { key: "report", label: "报告", icon: FileText },
];

function VerdictBadge({ entry }: { entry: ComparisonMetric }) {
  if (entry.verdict === "better") return <span className="verdict-badge better">提升</span>;
  if (entry.verdict === "worse") return <span className="verdict-badge worse">下降</span>;
  if (entry.verdict === "same") return <span className="verdict-badge same">持平</span>;
  return <span className="verdict-badge unknown">—</span>;
}

function DeltaCell({ entry }: { entry: ComparisonMetric }) {
  const delta = entry.delta;
  if (delta === null || delta === undefined) return <span className="muted">—</span>;
  const cls = entry.verdict === "better" ? "better" : entry.verdict === "worse" ? "worse" : "same";
  const Icon = delta > 0 ? ArrowUpRight : delta < 0 ? ArrowDownRight : Minus;
  const higher = entry.direction === "higher";
  const good = entry.verdict === "better";
  const bad = entry.verdict === "worse";
  return (
    <span className={`delta-cell ${good ? "better" : bad ? "worse" : "same"}`}>
      <Icon size={14} />
      {fmtSigned(delta)}
      {entry.pct_delta !== null && entry.pct_delta !== undefined ? <em>{fmtPercent(entry.pct_delta)}</em> : null}
      {delta !== 0 && (
        <small title={higher ? "该指标越高越好" : "该指标越低越好"}>{higher ? "越高越好" : "越低越好"}</small>
      )}
    </span>
  );
}

function DataQuality({ run }: { run: EvalRun }) {
  const s = run.summary || {};
  const items = [
    { label: "数据集样本", value: s.total_samples ?? 0, tone: "plain" },
    { label: "有效配对", value: s.paired ?? 0, tone: "good" },
    { label: "缺失预测", value: s.missing ?? 0, tone: (s.missing ?? 0) > 0 ? "warn" : "plain" },
    { label: "无效预测", value: s.invalid ?? 0, tone: (s.invalid ?? 0) > 0 ? "warn" : "plain" },
    { label: "多余预测", value: s.extra ?? 0, tone: (s.extra ?? 0) > 0 ? "warn" : "plain" },
  ];
  return (
    <div className="quality-grid">
      {items.map((it) => (
        <div key={it.label} className={`quality-card tone-${it.tone}`}>
          <span>{it.label}</span>
          <strong>{it.value}</strong>
        </div>
      ))}
    </div>
  );
}

function OverviewTab({ run }: { run: EvalRun }) {
  const primary = primaryMetricName(run.task_type, run.metrics || {});
  const metricEntries = Object.entries(run.metrics || {});
  const warnings = run.summary?.warnings || [];
  const slices = Object.entries(run.slices || {});

  return (
    <div className="detail-stack">
      {run.status === "failed" && (
        <ErrorBox>
          <strong>评测运行失败：</strong>
          {run.error || "未知错误"}
        </ErrorBox>
      )}

      {metricEntries.length > 0 && (
        <section>
          <div className="detail-section-title">指标总览</div>
          <div className="kpi-grid">
            {metricEntries.map(([name, value]) => (
              <div key={name} className={`kpi-card ${name === primary ? "primary" : ""}`}>
                <div className="kpi-label">
                  {metricLabel(name)} <code>{name}</code>
                </div>
                <div className="kpi-value">{fmtNumber(value)}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section>
        <div className="detail-section-title">数据质量</div>
        <DataQuality run={run} />
        {(run.summary?.invalid_examples?.length ?? 0) > 0 && (
          <details className="detail-details">
            <summary>查看无效样本示例（{run.summary?.invalid} 条）</summary>
            <div className="mini-list">
              {run.summary!.invalid_examples!.map((ex) => (
                <div key={ex.sample_id} className="mini-list-row">
                  <code>{ex.sample_id}</code>
                  <span>{ex.reason}</span>
                  <span className="muted">预测：{ex.prediction ?? "—"}</span>
                </div>
              ))}
            </div>
          </details>
        )}
      </section>

      {warnings.length > 0 && (
        <section>
          <div className="detail-section-title">告警与说明</div>
          <div className="warning-list">
            {warnings.map((w, i) => (
              <div key={i} className="warning-item">
                <AlertTriangle size={14} />
                <span>{w}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {(run.metric_results || []).some((r) => r.error || Object.keys(r.details || {}).length > 0) && (
        <section>
          <div className="detail-section-title">明细</div>
          <div className="detail-stack tight">
            {(run.metric_results || []).map((res) => {
              if (res.error) {
                return (
                  <div key={res.type} className="warning-item">
                    <AlertTriangle size={14} />
                    <span>
                      指标 <code>{res.type}</code> 计算失败：{res.error}
                    </span>
                  </div>
                );
              }
              const details = res.details || {};
              if (res.type === "classification" && details.per_class) {
                const classes: string[] = details.classes || Object.keys(details.per_class);
                const matrix = details.confusion_matrix || {};
                return (
                  <div key={res.type} className="detail-card">
                    <div className="detail-card-title">分类别指标</div>
                    <div className="table-scroll">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>类别</th>
                            <th>Precision</th>
                            <th>Recall</th>
                            <th>F1</th>
                            <th>Support</th>
                          </tr>
                        </thead>
                        <tbody>
                          {classes.map((cls) => (
                            <tr key={cls}>
                              <td>{cls}</td>
                              <td className="num">{fmtNumber(details.per_class[cls].precision)}</td>
                              <td className="num">{fmtNumber(details.per_class[cls].recall)}</td>
                              <td className="num">{fmtNumber(details.per_class[cls].f1)}</td>
                              <td className="num">{fmtNumber(details.per_class[cls].support, 0)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {matrix.labels && matrix.matrix && (
                      <>
                        <div className="detail-card-title" style={{ marginTop: 14 }}>混淆矩阵（行：真实，列：预测）</div>
                        <div className="table-scroll">
                          <table className="data-table confusion-table">
                            <thead>
                              <tr>
                                <th>真实 \ 预测</th>
                                {matrix.labels.map((label: string) => (
                                  <th key={label}>{label}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {matrix.labels.map((label: string, i: number) => (
                                <tr key={label}>
                                  <td>{label}</td>
                                  {matrix.matrix[i].map((v: number, j: number) => (
                                    <td key={j} className="num">
                                      {v}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </>
                    )}
                  </div>
                );
              }
              if (details.sample_details) {
                return <div key={res.type} className="detail-card"><div className="detail-card-title">{metricLabel(res.type)} · 评测样本 {details.count ?? 0}{details.total !== undefined ? ` / ${details.total}` : ""}</div><p className="detail-note">逐样本的评分理由、校验条件、检索证据和工具匹配结果可在「样本」页展开查看。</p></div>;
              }
              if (res.type === "llm_judge" && details.reasons) {
                return (
                  <div key={res.type} className="detail-card">
                    <div className="detail-card-title">LLM Judge 评分理由（裁判 Agent：{details.agent_name || "Qoder CLI"} · ACP）</div>
                    <div className="mini-list">
                      {details.reasons.slice(0, 8).map((r: any) => (
                        <div key={r.sample_id} className="judge-row">
                          <code>{r.sample_id}</code>
                          <span className="judge-score">{fmtNumber(r.score)}</span>
                          <span>{r.reason || "—"}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              }
              return null;
            })}
          </div>
        </section>
      )}

      {slices.length > 0 && (
        <section>
          <div className="detail-section-title">分桶指标</div>
          <div className="detail-stack tight">
            {slices.map(([field, block]) => {
              const values = block.values || [];
              const metricNames = values.length ? Object.keys(values[0].metrics || {}) : [];
              return (
                <div key={field} className="detail-card">
                  <div className="detail-card-title">
                    {field}
                    {block.truncated && <span className="muted">（展示前 {values.length} / {block.total_values} 个取值）</span>}
                  </div>
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>取值</th>
                          <th>样本数</th>
                          {metricNames.map((m) => (
                            <th key={m}>{metricLabel(m)}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {values.map((row) => (
                          <tr key={row.value}>
                            <td>{row.value}</td>
                            <td className="num">{row.count}</td>
                            {metricNames.map((m) => (
                              <td key={m} className="num">
                                {fmtNumber(row.metrics?.[m])}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}

const COUNT_COLUMNS: [keyof DimensionCounts, string][] = [
  ["total", "总样本"], ["applicable", "适用"],
  ...Object.entries(DIMENSION_STATUS_LABELS) as [keyof DimensionCounts, string][],
];

function scopeLabel(dimension: Dimension): string {
  const scope = dimension.scope;
  if (!scope) return "—";
  return scope.kind === "metadata" ? `${scope.field} = ${JSON.stringify(scope.value)}` : DIMENSION_SCOPE_LABELS[scope.kind];
}

function DimensionMetrics({ result }: { result: MetricResult | undefined }) {
  const entries = Object.entries(result?.metrics || {});
  const error = result?.error || result?.details?.error;
  if (error && !entries.length) return <span className="muted">{error}</span>;
  if (entries.length === 0) return <span className="muted">暂无指标值</span>;
  return (
    <div className="combination-metrics">
      {error && <span className="muted">{error}</span>}
      {entries.map(([key, value]) => {
        const denominator = result?.denominators?.[key];
        const reason = result?.unavailable_reasons?.[key];
        return <div key={key}>
          <span>{metricLabel(key)}</span>
          <strong className="mono">{fmtNumber(value)}</strong>
          <span className="muted">{denominator !== undefined ? `分母 ${denominator}` : ""}
            {value == null ? `${denominator !== undefined ? " · " : ""}${typeof reason === "string" ? reason : denominator === 0 ? "没有可计入的样本" : "无可用值"}` : ""}</span>
        </div>;
      })}
    </div>
  );
}

function DimensionTable({ entries, label, showBuckets = false }: {
  entries: { id: string; dimension?: Dimension; result?: MetricResult; bucket?: string; count?: number }[];
  label: string;
  showBuckets?: boolean;
}) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={label}>
    <table className="data-table combination-table">
      <thead><tr>
        {showBuckets && <th scope="col">取值 / 样本数</th>}
        <th scope="col">维度</th>
        {COUNT_COLUMNS.map(([key, title]) => <th key={key} scope="col" className="combination-count">{title}</th>)}
        <th scope="col">指标 / 实际分母</th>
      </tr></thead>
      <tbody>{entries.map(({ id, dimension, result, bucket, count }, index) => {
        const method = dimension?.method ?? result?.method;
        return <tr key={`${index}:${id}`}>
          {showBuckets && <td>{bucket}<div className="muted">{count} 条</div></td>}
          <td>
            <strong>{result?.name || dimension?.name || id}</strong>
            <div className="detail-note"><code>{id}</code>{method ? ` · ${DIMENSION_METHOD_LABELS[method]}` : ""}</div>
            {!showBuckets && dimension && <div className="detail-note">范围：{scopeLabel(dimension)}</div>}
          </td>
          {COUNT_COLUMNS.map(([key]) => <td key={key} className="num">{result?.counts?.[key] ?? "—"}</td>)}
          <td><DimensionMetrics result={result} /></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

function dimensionEntries(run: EvalRun, dimensions: Dimension[]) {
  const results = new Map((run.metric_results || []).map((result) => [result.id, result]));
  return dimensions.map((dimension) => ({ id: dimension.id, dimension, result: results.get(dimension.id) }));
}

function CombinationOverview({ run }: { run: EvalRun }) {
  const dimensions = run.summary?.combination?.dimensions || [];
  const dimensionsById = new Map(dimensions.map((dimension) => [dimension.id, dimension]));
  const slices = Object.entries(run.slices || {});
  return <div className="detail-stack">
    {run.status === "failed" && <ErrorBox><strong>评测运行失败：</strong>{run.error || "未知错误"}</ErrorBox>}
    <section className="detail-stack tight">
      <div className="detail-section-head">
        <h3 className="detail-section-title">维度结果</h3>
        <span className="mini-tag">修订 {run.summary?.combination?.revision ?? "—"}</span>
      </div>
      <div className="detail-note">各维度独立统计，不计算总分。待评、不适用和无法评分的样本不当作零分；离线任务成功率按原有失败计数口径计算。「对比」页提供逐单元回归清单与晋升门禁。</div>
      {dimensions.length > 0 ? <DimensionTable label="维度结果" entries={dimensionEntries(run, dimensions)} /> : <InfoBox>暂无维度配置。</InfoBox>}
      {dimensions.length > 0 && <details className="detail-details combination-config">
        <summary>查看维度配置与评分规则</summary>
        <div className="mini-list">{dimensions.map((item) => <div key={item.id} className="mini-list-row combination-rule">
          <strong>{item.name} · <code>{item.id}</code> · {DIMENSION_METHOD_LABELS[item.method]}</strong>
          <span>范围：{scopeLabel(item)}{item.method === "reference" && item.metric ? ` · 指标 ${item.metric.type}` : ""}{item.method !== "reference" ? ` · 规则 ${item.rule_version || "—"} · ${fmtNumber(item.min_score)} 至 ${fmtNumber(item.max_score)}${item.pass_threshold != null ? ` · 通过阈值 ${fmtNumber(item.pass_threshold)}` : ""}` : ""}</span>
          {item.method !== "reference" && item.rubric ? <p>{item.rubric}</p> : null}
        </div>)}</div>
      </details>}
    </section>
    {slices.length > 0 && <section className="detail-stack tight">
      <h3 className="detail-section-title">分桶指标</h3>
      {slices.map(([field, block]) => {
        const values = block.values || [];
        const entries = values.flatMap((bucket) => (bucket.dimensions || []).map((result) => ({
          id: result.id || result.type, dimension: dimensionsById.get(result.id || ""), result,
          bucket: typeof bucket.value === "string" ? bucket.value : JSON.stringify(bucket.value), count: bucket.count,
        })));
        return <div className="detail-stack tight" key={field}>
          <div className="detail-card-title">{field}{block.truncated && <span className="muted">（展示前 {values.length} / {block.total_values} 个取值）</span>}</div>
          {entries.length ? <DimensionTable label={`按 ${field} 分桶的维度结果`} entries={entries} showBuckets /> : <InfoBox>此字段没有分桶维度结果。</InfoBox>}
        </div>;
      })}
    </section>}
    {!!run.summary?.warnings?.length && <div className="warning-list">{run.summary.warnings.map((warning, i) => <div key={i} className="warning-item"><AlertTriangle size={14} />{warning}</div>)}</div>}
  </div>;
}

function SampleDimensionCell({ cell }: { cell: SampleDimension | undefined }) {
  if (!cell) return <span className="muted">暂无状态</span>;
  const scores = Object.entries(cell.scores || {});
  return <div className="combination-sample-cell">
    <div className="score-chips">
      <StatusPill status={cell.status === "scored" ? "completed" : cell.status} label={DIMENSION_STATUS_LABELS[cell.status] || cell.status} />
      {cell.score != null && <span className="score-chip">得分 <strong>{fmtNumber(cell.score)}</strong></span>}
      {scores.map(([name, value]) => <span className="score-chip" key={name}>{metricLabel(name)} <strong>{fmtNumber(value)}</strong></span>)}
    </div>
    {cell.reason ? <div>{cell.reason}</div> : null}
    <div className="detail-note">
      {[cell.reason_code, cell.source && `来源 ${DIMENSION_METHOD_LABELS[cell.source as Dimension["method"]] ?? cell.source}`, cell.reviewer && `评审人 ${cell.reviewer}`, cell.rule_version && `规则 ${cell.rule_version}`].filter(Boolean).join(" · ")}
    </div>
    {cell.provenance && (
      <div className="detail-note">
        标注：{cell.provenance.annotator === "agent" ? "Agent" : cell.provenance.annotator === "human" ? "人工" : cell.provenance.annotator}
        {cell.provenance.job_name ? ` · ${cell.provenance.job_name}` : ""}
        {cell.provenance.revision != null ? ` · 修订 ${cell.provenance.revision}` : ""}
        {cell.provenance.rule_version ? ` · 规则 ${cell.provenance.rule_version}` : ""}
        {cell.provenance.simulated ? " · 模拟" : ""}
      </div>
    )}
  </div>;
}

function CombinationSamples({ run, samples, loading, error, offset, onPage, onRetry }: {
  run: EvalRun;
  samples: { items: SampleRow[]; total: number } | null;
  loading: boolean;
  error: string | null;
  offset: number;
  onPage: (offset: number) => void;
  onRetry: () => void;
}) {
  const dimensions = run.summary?.combination?.dimensions || [];
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const dimension = selectedId === "" ? undefined : dimensions.find((item) => item.id === selectedId) ?? dimensions[0];
  if (run.status !== "completed") return <InfoBox>评测运行完成后才能查看样本级结果。</InfoBox>;
  return <div className="detail-stack tight">
    <div className="combination-toolbar">
      <label className="compare-baseline"><span>查看维度</span>
        <select className="select select-sm" value={dimension?.id || ""} onChange={(e) => setSelectedId(e.target.value)}>
          <option value="">全部维度</option>
          {dimensions.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}
        </select>
      </label>
      {samples && samples.total > 0 && <div className="combination-pagination">
        <span className="detail-note" role="status">{offset + 1}–{offset + samples.items.length} / {samples.total} 条</span>
        <button type="button" className="btn btn-outline btn-sm" disabled={loading || offset === 0} onClick={() => onPage(Math.max(0, offset - SAMPLE_PAGE_SIZE))}>上一页</button>
        <button type="button" className="btn btn-outline btn-sm" disabled={loading || offset + SAMPLE_PAGE_SIZE >= samples.total} onClick={() => onPage(offset + SAMPLE_PAGE_SIZE)}>下一页</button>
      </div>}
    </div>
    {error ? <>
      <ErrorBox>{error}</ErrorBox>
      <div><button className="btn btn-outline btn-sm" onClick={onRetry}><RefreshCw size={14} /> 重新加载样本</button></div>
    </> : loading || !samples ? <div className="loading-row"><Spinner size={16} /> 正在加载样本结果…</div>
      : samples.items.length === 0 ? <InfoBox>没有样本级结果。</InfoBox>
      : <div className="table-scroll tall" tabIndex={0} role="region" aria-label="组合评估样本">
        <table className="data-table combination-table combination-samples">
          <thead><tr><th scope="col">样本 ID</th><th scope="col" className="combination-sample-result">维度结果</th><th scope="col">参考值</th><th scope="col">预测</th></tr></thead>
          <tbody>{samples.items.map((row) => <tr key={row.sample_id}>
            <td>
              <code>{row.sample_id}</code>
              <details className="combination-sample-data"><summary>样本内容</summary>
                <pre>{JSON.stringify({ input: row.input, label: row.label, prediction: row.prediction, metadata: row.metadata }, null, 2)}</pre>
              </details>
            </td>
            <td>{dimension ? <SampleDimensionCell cell={row.dimensions?.[dimension.id]} /> : (
              <div className="combination-sample-list">{dimensions.map((item) => <div key={item.id}>
                <strong>{item.name}</strong> <code className="muted">{item.id}</code>
                <SampleDimensionCell cell={row.dimensions?.[item.id]} />
              </div>)}</div>
            )}</td>
            <td>{row.label == null ? <span className="muted">无参考值</span> : briefValue(row.label, 100)}</td>
            <td>{briefValue(row.prediction, 100)}</td>
          </tr>)}</tbody>
        </table>
      </div>}
  </div>;
}

function downloadHumanTemplate(runId: string, dimensions: Dimension[]) {
  const columns = ["sample_id", "dimension_id", "status", "score", "reason", "reviewer"];
  const quote = (value: string) => `"${value.replaceAll('"', '""')}"`;
  const rows = dimensions.map((dimension) => ["", quote(dimension.id), "scored", "", "", ""].join(","));
  const url = URL.createObjectURL(new Blob([[columns.join(","), ...rows, ""].join("\r\n")], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${runId}-human-scores.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReviewTab({ run, busy, error, success, revisionConflict, onImport, onRefresh, onSamples, onReport }: {
  run: EvalRun;
  busy: "upload" | "refresh" | "report" | null;
  error: string | null;
  success: string | null;
  revisionConflict: boolean;
  onImport: (file: File) => Promise<boolean>;
  onRefresh: () => void;
  onSamples: () => void;
  onReport: () => void;
}) {
  const combination = run.summary?.combination;
  const dimensions = (combination?.dimensions || []).filter((item) => item.method === "human" && !item.annotation_source);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  if (run.status !== "completed") return <InfoBox>评测运行完成后才能导入人工评分。</InfoBox>;
  if (!dimensions.length) return <InfoBox>此运行没有人工评分维度。</InfoBox>;
  const submit = async () => {
    if (!file) return;
    if (!/\.(csv|jsonl|json)$/i.test(file.name) || file.size === 0) {
      setFileError("请选择非空的 CSV、JSONL 或 JSON 文件。");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setFileError("人工评分文件不能超过 5 MiB。");
      return;
    }
    setFileError(null);
    if (await onImport(file)) {
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
    }
  };
  return <div className="detail-stack">
    <section className="detail-stack tight">
      <div className="detail-section-head">
        <h3 className="detail-section-title">人工评分维度</h3>
        <button className="btn btn-outline btn-sm" onClick={onSamples}><Table2 size={14} /> 查看样本 ID</button>
      </div>
      <DimensionTable label="人工评分维度" entries={dimensionEntries(run, dimensions)} />
      <details className="detail-details combination-config">
        <summary>查看评分规则</summary>
        <div className="mini-list">{dimensions.map((item) => <div key={item.id} className="mini-list-row combination-rule">
          <strong>{item.name} · <code>{item.id}</code></strong>
          <span>规则 {item.rule_version || "—"} · {fmtNumber(item.min_score)} 至 {fmtNumber(item.max_score)}{item.pass_threshold != null ? ` · 通过阈值 ${fmtNumber(item.pass_threshold)}` : ""}</span>
          <p>{item.rubric}</p>
        </div>)}</div>
      </details>
    </section>
    <section className="detail-card form-stack">
      <div className="combination-toolbar">
        <h3 className="detail-section-title">导入人工评分</h3>
        <span className="mini-tag">当前修订 {combination?.revision ?? "—"}</span>
      </div>
      <div className="detail-note">支持 CSV、JSONL、JSON（不超过 5 MiB）。填写实际 <code>sample_id</code> 和 <code>dimension_id</code>，删除模板中未使用的行。成功评分填 <code>score</code>；失败行填 <code>status=failed</code> 和 <code>reason</code>；<code>reviewer</code> 可选。已有成功评分不会被覆盖，任一行无效会拒绝整批。</div>
      <Field label="选择人工评分文件">
        <input ref={fileInput} className="input combination-file" type="file" accept=".csv,.jsonl,.json" disabled={!!busy} onChange={(e) => { setFile(e.target.files?.[0] || null); setFileError(null); }} />
      </Field>
      {(fileError || error) && <div role="alert"><ErrorBox>{fileError || error}</ErrorBox></div>}
      {revisionConflict && <InfoBox>请先刷新当前修订，在样本页核对更新，再重新提交文件。</InfoBox>}
      {success && <div className="combination-toolbar" role="status">
        <span className="detail-note">{success}</span>
        {combination?.report_id && <button className="btn btn-outline btn-sm" onClick={onReport}><FileText size={14} /> 查看当前报告</button>}
      </div>}
      <div className="combination-toolbar">
        <button className="btn btn-outline btn-sm" onClick={() => downloadHumanTemplate(run.id, dimensions)}><Download size={14} /> 下载导入模板（CSV）</button>
        <div className="report-toolbar-actions">
          <button className="btn btn-outline btn-sm" disabled={!!busy} onClick={onRefresh}>{busy === "refresh" ? <Spinner size={14} /> : <RefreshCw size={14} />} 刷新修订</button>
          <button className="btn btn-primary btn-sm" disabled={!file || !!busy || revisionConflict || typeof combination?.revision !== "number"} onClick={() => void submit()}>
            {busy === "upload" ? <Spinner size={14} /> : <Upload size={14} />} {busy === "upload" ? "正在导入…" : "导入评分"}
          </button>
        </div>
      </div>
    </section>
  </div>;
}

function SamplesTab({
  run,
  samples,
  loading,
  error,
}: {
  run: EvalRun;
  samples: { items: SampleRow[]; total: number } | null;
  loading: boolean;
  error: string | null;
}) {
  const primary = primaryMetricName(run.task_type, run.metrics || {});
  if (run.status !== "completed") {
    return <InfoBox>评测运行完成后才能查看样本级结果。</InfoBox>;
  }
  if (loading) {
    return (
      <div className="loading-row">
        <Spinner size={16} /> 正在加载样本结果…
      </div>
    );
  }
  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!samples || samples.items.length === 0) return <InfoBox>没有样本级结果。</InfoBox>;
  return (
    <div className="detail-stack">
      <div className="detail-note">
        共 {samples.total} 条{run.task_type === "rag" || run.task_type === "agent" ? "评测样本（包含失败和缺失结果）" : "有效样本"}，当前展示前 {samples.items.length} 条
        {primary ? `；主指标为 ${metricLabel(primary)}` : ""}。
      </div>
      <div className="table-scroll tall">
        <table className="data-table">
          <thead>
            <tr>
              <th>样本 ID</th>
              <th>标注</th>
              <th>预测</th>
              <th>分桶 / 元数据</th>
              <th>样本得分</th>
              {(run.task_type === "rag" || run.task_type === "agent") && <th>证据 / 轨迹</th>}
            </tr>
          </thead>
          <tbody>
            {samples.items.map((row) => (
              <tr key={row.sample_id}>
                <td className="mono nowrap">{row.sample_id}</td>
                <td title={briefValue(row.label, 400)}>{briefValue(row.label, 60)}</td>
                <td title={briefValue(row.prediction, 400)}>{briefValue(row.prediction, 60)}</td>
                <td title={briefValue(row.metadata, 400)} className="muted">
                  {briefValue(row.metadata, 48)}
                </td>
                <td>
                  <div className="score-chips">
                    {Object.entries(row.scores || {})
                      .slice(0, 4)
                      .map(([k, v]) => (
                        <span key={k} className={`score-chip ${k === primary ? "primary" : ""}`}>
                          {metricLabel(k)} <strong>{fmtNumber(v)}</strong>
                        </span>
                      ))}
                  </div>
                </td>
                {(run.task_type === "rag" || run.task_type === "agent") && <td>
                  {row.error && <span className="warning-item">{row.error}</span>}
                  <details><summary>查看证据 / 轨迹</summary><pre style={{ maxWidth: 520, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify({ input: row.input, prediction: row.prediction, scores: row.scores, details: row.details, error: row.error }, null, 2)}</pre></details>
                </td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CompareTab({
  run,
  baselineOptions,
  baselineId,
  setBaselineId,
  compare,
  loading,
  error,
  onReload,
  onGenerate,
  generating,
}: {
  run: EvalRun;
  baselineOptions: EvalRun[];
  baselineId: string;
  setBaselineId: (id: string) => void;
  compare: Comparison | null;
  loading: boolean;
  error: string | null;
  onReload: () => void;
  onGenerate: () => void;
  generating: boolean;
}) {
  const [sliceField, setSliceField] = useState("");
  useEffect(() => {
    if (compare && compare.slices) {
      const fields = Object.keys(compare.slices);
      if (fields.length && !fields.includes(sliceField)) setSliceField(fields[0]);
    }
  }, [compare]);

  if (run.status !== "completed") {
    return <InfoBox>评测运行完成后才能与基线对比。</InfoBox>;
  }
  if (baselineOptions.length === 0) {
    return (
      <div className="empty-card">
        <ArrowLeftRight size={20} />
        <div>
          <strong>暂无可对比的基线运行</strong>
          <span>同一数据集下至少需要两次已完成的评测运行。先使用另一份结果集运行一次基线版本。</span>
        </div>
      </div>
    );
  }

  const outcomes = compare?.sample_outcomes;
  const sliceRows = compare?.slices && sliceField ? compare.slices[sliceField] || [] : [];
  const sliceFields = compare?.slices ? Object.keys(compare.slices) : [];

  return (
    <div className="detail-stack">
      <div className="compare-toolbar">
        <label className="compare-baseline">
          <span>基线运行</span>
          <select className="select" value={baselineId} onChange={(e) => setBaselineId(e.target.value)}>
            {baselineOptions.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} · {fmtShortDate(r.finished_at || r.created_at)}
              </option>
            ))}
          </select>
        </label>
        <div className="compare-toolbar-actions">
          <button className="btn btn-outline btn-sm" onClick={onReload} disabled={loading || !baselineId}>
            {loading ? <Spinner size={13} /> : <RefreshCw size={14} />}
            重新对比
          </button>
          <button className="btn btn-primary btn-sm" onClick={onGenerate} disabled={!compare || generating || loading}>
            {generating ? <Spinner size={13} /> : <FileText size={14} />}
            生成对比报告
          </button>
        </div>
      </div>

      {error && <ErrorBox>{error}</ErrorBox>}
      {loading && !compare && (
        <div className="loading-row">
          <Spinner size={16} /> 正在计算对比结果…
        </div>
      )}

      {compare && (
        <>
          <div className="compare-overview">
            <div className="compare-run side">
              <span>基线</span>
              <strong>{compare.baseline_run.name}</strong>
              <em>{fmtShortDate(compare.baseline_run.created_at)}</em>
            </div>
            <ArrowLeftRight size={18} className="compare-arrow" />
            <div className="compare-run side">
              <span>候选</span>
              <strong>{compare.candidate_run.name}</strong>
              <em>{fmtShortDate(compare.candidate_run.created_at)}</em>
            </div>
            {outcomes && outcomes.total > 0 && (
              <div className="outcome-stats">
                <div className="outcome-stat win">
                  <strong>{outcomes.wins}</strong>
                  <span>候选更优</span>
                </div>
                <div className="outcome-stat lose">
                  <strong>{outcomes.losses}</strong>
                  <span>基线更优</span>
                </div>
                <div className="outcome-stat tie">
                  <strong>{outcomes.ties}</strong>
                  <span>持平</span>
                </div>
                <div className="outcome-stat total">
                  <strong>{outcomes.total}</strong>
                  <span>可比较样本</span>
                </div>
              </div>
            )}
          </div>

          <section>
            <div className="detail-section-title">指标对比</div>
            <div className="table-scroll">
              <table className="data-table compare-table">
                <thead>
                  <tr>
                    <th>指标</th>
                    <th>基线</th>
                    <th>候选</th>
                    <th>变化</th>
                    <th>结论</th>
                  </tr>
                </thead>
                <tbody>
                  {compare.metrics.map((entry) => (
                    <tr key={entry.name}>
                      <td>
                        <div className="metric-name-cell">
                          <strong>{metricLabel(entry.name)}</strong>
                          <code>{entry.name}</code>
                        </div>
                      </td>
                      <td className="num">{fmtNumber(entry.baseline)}</td>
                      <td className="num strong">{fmtNumber(entry.candidate)}</td>
                      <td>
                        <DeltaCell entry={entry} />
                      </td>
                      <td>
                        <VerdictBadge entry={entry} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {outcomes?.primary_metric && (
              <div className="detail-note" style={{ marginTop: 8 }}>
                样本胜负按主指标 <code>{outcomes.primary_metric}</code> 计算（{outcomes.higher_is_better ? "越高越好" : "越低越好"}）。
              </div>
            )}
          </section>

          {sliceFields.length > 0 && (
            <section>
              <div className="detail-section-head">
                <div className="detail-section-title">分桶对比</div>
                {sliceFields.length > 1 && (
                  <select className="select select-sm" value={sliceField} onChange={(e) => setSliceField(e.target.value)}>
                    {sliceFields.map((f) => (
                      <option key={f} value={f}>
                        {f}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              {sliceRows.length === 0 ? (
                <InfoBox>该分桶字段没有对比数据。</InfoBox>
              ) : (
                <div className="table-scroll">
                  <table className="data-table compare-table">
                    <thead>
                      <tr>
                        <th>{sliceField}</th>
                        <th>样本数</th>
                        {sliceRows[0].metrics.map((m) => (
                          <th key={m.name}>{metricLabel(m.name)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sliceRows.map((row) => (
                        <tr key={row.value}>
                          <td>{row.value}</td>
                          <td className="num">{row.count}</td>
                          {row.metrics.map((m) => (
                            <td key={m.name}>
                              <div className="slice-metric-cell">
                                <span className="slice-values">
                                  {fmtNumber(m.baseline)} <span className="arrow">→</span> <strong>{fmtNumber(m.candidate)}</strong>
                                </span>
                                {m.delta !== null && (
                                  <span className={`slice-delta ${m.verdict === "better" ? "better" : m.verdict === "worse" ? "worse" : "same"}`}>
                                    {fmtSigned(m.delta)}
                                  </span>
                                )}
                              </div>
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {outcomes && (outcomes.wins_examples.length > 0 || outcomes.losses_examples.length > 0) && (
            <section>
              <div className="detail-section-title">样本变化示例</div>
              <div className="examples-grid">
                {outcomes.wins_examples.length > 0 && (
                  <div className="examples-card better">
                    <div className="examples-title">候选更优</div>
                    {outcomes.wins_examples.map((ex) => (
                      <div key={ex.sample_id} className="example-row">
                        <code>{ex.sample_id}</code>
                        <div className="example-preds">
                          <span>
                            <em>标注</em> {briefValue(ex.label, 48)}
                          </span>
                          <span>
                            <em>基线</em> {briefValue(ex.baseline_prediction, 48)}（{fmtNumber(ex.baseline_score)}）
                          </span>
                          <span>
                            <em>候选</em> {briefValue(ex.candidate_prediction, 48)}（{fmtNumber(ex.candidate_score)}）
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {outcomes.losses_examples.length > 0 && (
                  <div className="examples-card worse">
                    <div className="examples-title">基线更优</div>
                    {outcomes.losses_examples.map((ex) => (
                      <div key={ex.sample_id} className="example-row">
                        <code>{ex.sample_id}</code>
                        <div className="example-preds">
                          <span>
                            <em>标注</em> {briefValue(ex.label, 48)}
                          </span>
                          <span>
                            <em>基线</em> {briefValue(ex.baseline_prediction, 48)}（{fmtNumber(ex.baseline_score)}）
                          </span>
                          <span>
                            <em>候选</em> {briefValue(ex.candidate_prediction, 48)}（{fmtNumber(ex.candidate_score)}）
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </section>
          )}

          {compare.warnings.length > 0 && (
            <div className="warning-list">
              {compare.warnings.map((w, i) => (
                <div key={i} className="warning-item">
                  <Info size={14} />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function scoresText(scores: Record<string, number> | undefined): string {
  const entries = Object.entries(scores || {});
  if (!entries.length) return "—";
  return entries.map(([name, value]) => `${metricLabel(name)} ${fmtNumber(value)}`).join("、");
}

function ChangeCellTable({ title, items, emptyText }: { title: string; items: CombinationChangeCell[]; emptyText: string }) {
  return (
    <section>
      <div className="detail-section-title">{title}（{items.length}）</div>
      {items.length === 0 ? <div className="detail-note">{emptyText}</div> : (
        <div className="table-scroll" tabIndex={0} role="region" aria-label={title}>
          <table className="data-table">
            <thead>
              <tr><th>样本</th><th>维度</th><th>状态转移</th><th>基线得分</th><th>候选得分</th><th>原因</th></tr>
            </thead>
            <tbody>
              {items.map((item, index) => (
                <tr key={`${item.sample_id}:${item.dimension_id}:${index}`}>
                  <td className="mono nowrap">{item.sample_id}</td>
                  <td>{item.dimension_name || item.dimension_id || "—"}</td>
                  <td className="nowrap">
                    {DIMENSION_STATUS_LABELS[item.baseline_status ?? "pending"] || item.baseline_status || "—"}
                    {" → "}
                    {DIMENSION_STATUS_LABELS[item.candidate_status ?? "pending"] || item.candidate_status || "—"}
                  </td>
                  <td>{scoresText(item.baseline_scores)}</td>
                  <td>{scoresText(item.candidate_scores)}</td>
                  <td className="muted">{item.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function CombinationCompareTab({
  run, baselineOptions, baselineId, setBaselineId, compare, loading, error,
  onReload, onGenerate, generating, onApproved,
}: {
  run: EvalRun;
  baselineOptions: EvalRun[];
  baselineId: string;
  setBaselineId: (id: string) => void;
  compare: CombinationComparison | null;
  loading: boolean;
  error: string | null;
  onReload: () => void;
  onGenerate: () => void;
  generating: boolean;
  onApproved: (run: EvalRun) => void;
}) {
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState("");
  const [approving, setApproving] = useState<"approve" | "revoke" | null>(null);
  const [approvalError, setApprovalError] = useState<string | null>(null);

  if (run.status !== "completed") return <InfoBox>评测运行完成后才能与基线对比。</InfoBox>;
  if (baselineOptions.length === 0) {
    return (
      <div className="empty-card">
        <ArrowLeftRight size={20} />
        <div>
          <strong>暂无可对比的组合评估基线</strong>
          <span>同一数据集下至少需要两次已完成的组合评估运行。先用另一份结果集运行一次基线版本。</span>
        </div>
      </div>
    );
  }

  const submitApproval = async (approved: boolean) => {
    if (!reviewer.trim()) {
      setApprovalError("请填写批准人");
      return;
    }
    setApprovalError(null);
    setApproving(approved ? "approve" : "revoke");
    try {
      const updated = await api.setPromotion(run.id, { approved, reviewer: reviewer.trim(), note: note.trim() || undefined });
      onApproved(updated);
    } catch (err: any) {
      setApprovalError(err?.message || "记录批准失败");
    } finally {
      setApproving(null);
    }
  };

  const gate = compare?.gate;
  const counts = compare?.counts;
  return (
    <div className="detail-stack">
      <div className="compare-toolbar">
        <label className="compare-baseline">
          <span>基线运行</span>
          <select className="select" value={baselineId} onChange={(e) => setBaselineId(e.target.value)}>
            {baselineOptions.map((r) => (
              <option key={r.id} value={r.id}>{r.name} · {fmtShortDate(r.finished_at || r.created_at)}</option>
            ))}
          </select>
        </label>
        <div className="compare-toolbar-actions">
          <button className="btn btn-outline btn-sm" onClick={onReload} disabled={loading || !baselineId}>
            {loading ? <Spinner size={13} /> : <RefreshCw size={14} />} 重新对比
          </button>
          <button className="btn btn-primary btn-sm" onClick={onGenerate} disabled={!compare || generating || loading}>
            {generating ? <Spinner size={13} /> : <FileText size={14} />} 生成对比报告
          </button>
        </div>
      </div>

      {error && <ErrorBox>{error}</ErrorBox>}
      {loading && !compare && <div className="loading-row"><Spinner size={16} /> 正在计算组合回归对比…</div>}

      {compare && gate && counts && (
        <>
          <section className="detail-card form-stack">
            <div className="detail-section-head">
              <h3 className="detail-section-title">晋升门禁</h3>
              <span className={`verdict-badge ${gate.passed ? "better" : "worse"}`}>{gate.passed ? "通过" : "未通过"}</span>
            </div>
            <div className="detail-note">
              门禁要求：零回归单元 + 当前修订（{gate.revision}）的人工批准。回归 = 基线已评分单元在候选中评分失败或得分下降；待评 / 不适用不计为回归。
            </div>
            {gate.passed ? (
              <div className="combination-toolbar" role="status"><ShieldCheck size={16} /><span>零回归且已获批准，可将该候选晋升为新基线。</span></div>
            ) : (
              <div className="warning-list">
                {gate.reasons.map((reason, i) => <div key={i} className="warning-item"><AlertTriangle size={14} /><span>{reason}</span></div>)}
              </div>
            )}
            {gate.promotion && (
              <div className="detail-note">
                最近批准：{gate.promotion.reviewer} · {gate.promotion.approved ? "批准" : "撤销"} · 修订 {gate.promotion.revision} · {fmtShortDate(gate.promotion.approved_at)}
                {gate.promotion.note ? ` · ${gate.promotion.note}` : ""}
              </div>
            )}
            <div className="form-grid two">
              <Field label="批准人" required><input className="input" value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="评审人姓名或工号" disabled={!!approving} /></Field>
              <Field label="批准备注（可选）"><input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="结论、依据或遗留风险" disabled={!!approving} /></Field>
            </div>
            {approvalError && <ErrorBox>{approvalError}</ErrorBox>}
            <div className="combination-toolbar">
              <span className="detail-note">批准绑定当前修订；人工回填产生新修订后需重新批准。</span>
              <div className="report-toolbar-actions">
                <button className="btn btn-outline btn-sm" disabled={!!approving || !gate.promotion?.approved} onClick={() => void submitApproval(false)}>
                  {approving === "revoke" ? <Spinner size={13} /> : null} 撤销批准
                </button>
                <button className="btn btn-primary btn-sm" disabled={!!approving} onClick={() => void submitApproval(true)}>
                  {approving === "approve" ? <Spinner size={13} /> : <ClipboardCheck size={14} />} 记录人工批准
                </button>
              </div>
            </div>
          </section>

          <section>
            <div className="detail-section-title">变化统计（样本 × 维度）</div>
            <div className="quality-grid">
              <div className={`quality-card tone-${counts.regression > 0 ? "warn" : "good"}`}><span>回归</span><strong>{counts.regression}</strong></div>
              <div className={`quality-card tone-${counts.fix > 0 ? "good" : "plain"}`}><span>修复 / 提升</span><strong>{counts.fix}</strong></div>
              <div className="quality-card tone-plain"><span>输出变化</span><strong>{counts.changed_output}</strong></div>
              <div className="quality-card tone-plain"><span>新增单元 / 样本</span><strong>{counts.new}</strong></div>
              <div className="quality-card tone-plain"><span>移除单元 / 样本</span><strong>{counts.removed}</strong></div>
            </div>
          </section>

          <section>
            <div className="detail-section-title">逐维度指标对比</div>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="逐维度指标对比">
              <table className="data-table compare-table">
                <thead><tr><th>维度 / 指标</th><th>基线</th><th>候选</th><th>变化</th><th>结论</th></tr></thead>
                <tbody>
                  {compare.dimensions.flatMap((dim) => dim.metrics.map((entry, index) => (
                    <tr key={`${dim.id}:${entry.name}`}>
                      <td>
                        <div className="metric-name-cell">
                          <strong>{index === 0 ? `${dim.name} · ` : ""}{metricLabel(entry.name)}</strong>
                          <code>{dim.id}{!dim.in_baseline ? " · 仅候选" : !dim.in_candidate ? " · 仅基线" : ""}</code>
                        </div>
                      </td>
                      <td className="num">{fmtNumber(entry.baseline)}</td>
                      <td className="num strong">{fmtNumber(entry.candidate)}</td>
                      <td><DeltaCell entry={entry} /></td>
                      <td><VerdictBadge entry={entry} /></td>
                    </tr>
                  )))}
                </tbody>
              </table>
            </div>
          </section>

          <ChangeCellTable title="回归清单" items={compare.changes.regression} emptyText="没有回归单元。" />
          <ChangeCellTable title="修复 / 提升清单" items={compare.changes.fix} emptyText="没有修复或提升单元。" />

          <section>
            <div className="detail-section-title">输出变化（得分未回归 / 未提升）（{compare.changes.changed_output.length}）</div>
            {compare.changes.changed_output.length === 0 ? <div className="detail-note">没有仅输出变化的样本。</div> : (
              <div className="table-scroll" tabIndex={0} role="region" aria-label="输出变化清单">
                <table className="data-table">
                  <thead><tr><th>样本</th><th>基线预测</th><th>候选预测</th></tr></thead>
                  <tbody>
                    {compare.changes.changed_output.map((item) => (
                      <tr key={item.sample_id}>
                        <td className="mono nowrap">{item.sample_id}</td>
                        <td title={item.baseline_prediction}>{item.baseline_prediction || "—"}</td>
                        <td title={item.candidate_prediction}>{item.candidate_prediction || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {(compare.changes.new.length > 0 || compare.changes.removed.length > 0) && (
            <section>
              <div className="detail-section-title">新增 / 移除单元</div>
              <div className="mini-list">
                {compare.changes.new.map((item, index) => (
                  <div key={`new:${index}`} className="mini-list-row"><code>{item.sample_id}</code><span>新增 · {item.dimension_name || item.dimension_id || "整条样本"}</span></div>
                ))}
                {compare.changes.removed.map((item, index) => (
                  <div key={`removed:${index}`} className="mini-list-row"><code>{item.sample_id}</code><span>移除 · {item.dimension_name || item.dimension_id || "整条样本"}</span></div>
                ))}
              </div>
            </section>
          )}

          {compare.warnings.length > 0 && (
            <div className="warning-list">
              {compare.warnings.map((w, i) => <div key={i} className="warning-item"><Info size={14} /><span>{w}</span></div>)}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function RunDetailModal({
  runId,
  initialTab,
  initialReportId,
  initialBaselineId,
  sessionId,
  onClose,
  onToast,
  onRunUpdated,
}: {
  runId: string;
  initialTab?: TabKey;
  initialReportId?: string | null;
  initialBaselineId?: string | null;
  sessionId: string | null;
  onClose: () => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onRunUpdated?: (run: EvalRun) => void;
}) {
  const [tab, setTab] = useState<TabKey>(initialTab || "overview");
  const [run, setRun] = useState<EvalRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [samples, setSamples] = useState<{ items: SampleRow[]; total: number } | null>(null);
  const [sampleOffset, setSampleOffset] = useState(0);
  const [sampleReload, setSampleReload] = useState(0);
  const [samplesLoading, setSamplesLoading] = useState(false);
  const [samplesError, setSamplesError] = useState<string | null>(null);

  const [baselineOptions, setBaselineOptions] = useState<EvalRun[]>([]);
  const [baselineId, setBaselineId] = useState<string>(initialBaselineId || "");
  const [compare, setCompare] = useState<Comparison | CombinationComparison | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [compareLoadedFor, setCompareLoadedFor] = useState<string>("");

  const [reports, setReports] = useState<ReportInfo[]>([]);
  const [selectedReport, setSelectedReport] = useState<ReportInfo | null>(null);
  const [selectedReportId, setSelectedReportId] = useState<string | null>(initialReportId || null);
  const [reportReload, setReportReload] = useState(0);
  const [reportError, setReportError] = useState<string | null>(null);
  const [reportListError, setReportListError] = useState<string | null>(null);
  const [reportListLoading, setReportListLoading] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const [generating, setGenerating] = useState<"run" | "comparison" | null>(null);
  const [reviewBusy, setReviewBusy] = useState<"upload" | "refresh" | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reviewSuccess, setReviewSuccess] = useState<string | null>(null);
  const [revisionConflict, setRevisionConflict] = useState(false);
  const combination = run?.summary?.combination;
  const revision = combination?.revision;
  const reportPointer = combination?.report_id;
  const currentReportId = reportPointer || (combination ? reports[0]?.id : undefined);
  const hasHuman = (combination?.dimensions || []).some((item) => item.method === "human" && !item.annotation_source);

  // load run (poll while queued/running)
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    setLoading(true);
    setLoadError(null);
    setRun(null);
    setSamples(null);
    setSampleOffset(0);
    setCompare(null);
    setBaselineOptions([]);
    setSelectedReport(null);
    setSelectedReportId(initialReportId || null);
    setReviewBusy(null);
    setReviewError(null);
    setReviewSuccess(null);
    setRevisionConflict(false);
    setReports([]);
    setCompareLoadedFor("");
    setTab(initialTab || "overview");
    setBaselineId(initialBaselineId || "");

    const load = async () => {
      try {
        const r = await api.run(runId);
        if (cancelled) return;
        setRun(r);
        setLoading(false);
        onRunUpdated?.(r);
        if (r.status === "queued" || r.status === "running") {
          timer = setTimeout(load, 1000);
        }
      } catch (err: any) {
        if (cancelled) return;
        setLoadError(err?.message || "加载评测运行失败");
        setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [runId]);

  // Baseline options must match the candidate's evaluation mode (combination vs legacy).
  useEffect(() => {
    if (!run || run.status !== "completed") return;
    let cancelled = false;
    api
      .runs({ project_id: run.project_id, dataset_id: run.dataset_id, limit: 100 })
      .then((list) => {
        if (cancelled) return;
        const options = list.filter((r) => r.id !== run.id && r.status === "completed" && r.task_type === run.task_type && Boolean(r.summary?.combination) === Boolean(combination));
        setBaselineOptions(options);
        setBaselineId((prev) => {
          if (prev && options.some((o) => o.id === prev)) return prev;
          if (initialBaselineId && options.some((o) => o.id === initialBaselineId)) return initialBaselineId;
          return options[0]?.id || "";
        });
      })
      .catch(() => {
        /* baseline options are optional */
      });
    return () => { cancelled = true; };
  }, [run?.id, run?.status, Boolean(combination)]);

  useEffect(() => {
    if (!run || run.status !== "completed") return;
    let cancelled = false;
    setReportListLoading(true);
    setReportListError(null);
    api.reports({ run_id: run.id })
      .then((list) => { if (!cancelled) setReports(list); })
      .catch((err) => { if (!cancelled) setReportListError(err?.message || "加载报告列表失败"); })
      .finally(() => { if (!cancelled) setReportListLoading(false); });
    return () => { cancelled = true; };
  }, [run?.id, run?.status, revision, reportPointer, reportReload]);

  useEffect(() => {
    if (tab === "report" && run?.status === "completed" && !selectedReportId) {
      setSelectedReportId(currentReportId || reports[0]?.id || null);
    }
  }, [tab, run?.status, reports, currentReportId, selectedReportId]);

  useEffect(() => {
    if (!selectedReportId || run?.status !== "completed") return;
    let cancelled = false;
    setReportLoading(true);
    setReportError(null);
    api.report(selectedReportId)
      .then((detail) => { if (!cancelled) setSelectedReport(detail); })
      .catch((err) => { if (!cancelled) setReportError(err?.message || "加载报告失败"); })
      .finally(() => { if (!cancelled) setReportLoading(false); });
    return () => { cancelled = true; };
  }, [run?.id, run?.status, selectedReportId, reportReload]);

  // Reload the visible page when pagination or the combination revision changes.
  useEffect(() => {
    if (tab !== "samples" || !run || run.status !== "completed") return;
    let cancelled = false;
    setSamplesLoading(true);
    setSamplesError(null);
    api.runSamples(run.id, combination ? SAMPLE_PAGE_SIZE : 100, sampleOffset)
      .then((res) => { if (!cancelled) setSamples({ items: res.items, total: res.total }); })
      .catch((err) => { if (!cancelled) setSamplesError(err?.message || "加载样本失败"); })
      .finally(() => { if (!cancelled) setSamplesLoading(false); });
    return () => { cancelled = true; };
  }, [tab, run?.id, run?.status, revision, sampleOffset, sampleReload]);

  // compare on demand
  const loadCompare = async (baseId: string) => {
    if (!baselineOptions.some((option) => option.id === baseId)) return;
    setCompareLoading(true);
    setCompareError(null);
    try {
      const result = await api.compare(runId, baseId);
      setCompare(result);
      setCompareLoadedFor(baseId);
    } catch (err: any) {
      setCompareError(err?.message || "对比失败");
      setCompare(null);
    } finally {
      setCompareLoading(false);
    }
  };

  useEffect(() => {
    if (tab !== "compare" || !run || run.status !== "completed") return;
    if (!baselineId) return;
    if (compareLoadedFor === baselineId) return;
    void loadCompare(baselineId);
  }, [tab, baselineId, baselineOptions, run?.status, compareLoadedFor]);

  const generateReport = async (kind: "run" | "comparison") => {
    if (!run || reviewBusy) return;
    if (kind === "comparison" && !baselineId) {
      onToast("error", "请先选择用于对比的基线运行");
      return;
    }
    setGenerating(kind);
    try {
      const rep = await api.createReport({
        project_id: run.project_id,
        kind,
        run_id: run.id,
        baseline_run_id: kind === "comparison" ? baselineId : null,
        title: combination && kind === "run" ? `组合评估报告 · ${run.name} · 修订 ${revision ?? "—"}` : undefined,
        session_id: sessionId || undefined,
      });
      onToast("success", kind === "comparison" ? "对比报告已生成" : "运行报告已生成");
      setReports((prev) => [rep, ...prev.filter((r) => r.id !== rep.id)]);
      setSelectedReport(rep);
      setSelectedReportId(rep.id);
      setTab("report");
    } catch (err: any) {
      onToast("error", err?.message || "生成报告失败");
    } finally {
      setGenerating(null);
    }
  };

  const updateAfterReview = (updated: EvalRun, followCurrentReport: boolean) => {
    setRun(updated);
    onRunUpdated?.(updated);
    setSamples(null);
    setSampleReload((prev) => prev + 1);
    setReportReload((prev) => prev + 1);
    const nextReportId = updated.summary?.combination?.report_id;
    if (nextReportId && followCurrentReport) setSelectedReportId(nextReportId);
  };

  const importScores = async (file: File): Promise<boolean> => {
    if (!run || typeof revision !== "number" || reviewBusy || generating || revisionConflict) return false;
    setReviewBusy("upload");
    setReviewError(null);
    setReviewSuccess(null);
    try {
      const updated = await api.importHumanScores(run.id, file, revision);
      const nextRevision = updated.summary?.combination?.revision;
      updateAfterReview(updated, true);
      setReviewSuccess(nextRevision === revision ? `导入成功，未产生新修订（修订 ${revision}）。` : `导入成功，当前修订 ${nextRevision ?? "—"}。`);
      return true;
    } catch (err) {
      setRevisionConflict(err instanceof ApiError && err.status === 409);
      setReviewError(err instanceof Error ? err.message : "导入评分失败");
      return false;
    } finally {
      setReviewBusy(null);
    }
  };

  const refreshRevision = async () => {
    if (!run || reviewBusy || generating) return;
    setReviewBusy("refresh");
    setReviewError(null);
    setReviewSuccess(null);
    try {
      const updated = await api.run(run.id);
      updateAfterReview(updated, updated.summary?.combination?.report_id !== currentReportId);
      setRevisionConflict(false);
      setReviewSuccess(`已刷新至修订 ${updated.summary?.combination?.revision ?? "—"}。`);
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "刷新修订失败");
    } finally {
      setReviewBusy(null);
    }
  };

  const baselineName = useMemo(() => baselineOptions.find((o) => o.id === baselineId)?.name, [baselineOptions, baselineId]);
  const running = Boolean(run && (run.status === "queued" || run.status === "running"));

  const visibleTab = tab;
  const sortedReports = currentReportId ? [...reports].sort((a, b) => Number(b.id === currentReportId) - Number(a.id === currentReportId)) : reports;
  const reportLabel = (rep: ReportInfo) => {
    if (rep.id === currentReportId) return `当前报告 · 修订 ${revision ?? "—"}`;
    if (rep.kind === "comparison") return "对比报告";
    return combination && currentReportId ? "历史报告" : "运行报告";
  };

  return (
    <Modal
      title={
        <span className="detail-modal-title">
          {run ? run.name : "评测运行"}
          {run && <StatusPill status={run.status} label={runStatusLabel(run.status)} pulse={running} />}
        </span>
      }
      subtitle={
        run
          ? `${TASK_LABELS[run.task_type]}${combination ? " · 组合评估" : ""} · ${run.dataset_name} · ${run.result_name} · ${run.id}`
          : `运行 ID：${runId}`
      }
      onClose={onClose}
      ariaLabel="评测运行详情"
      size="xl"
    >
      <div className="detail-tabs">
        {TABS.filter((t) => (t.key !== "compare" || run) && (t.key !== "review" || hasHuman)).map((t) => {
          const Icon = t.icon;
          return (
            <button key={t.key} className={`detail-tab ${visibleTab === t.key ? "active" : ""}`} aria-pressed={visibleTab === t.key} onClick={() => setTab(t.key)}>
              <Icon size={15} />
              {t.label}
            </button>
          );
        })}
        <div className="detail-tab-meta">
          {run && (
            <>
              <span>创建于 {fmtDate(run.created_at)}</span>
              {run.finished_at && <span>完成于 {fmtDate(run.finished_at)}</span>}
            </>
          )}
        </div>
      </div>

      {loading && !run && (
        <div className="loading-row big">
          <Spinner size={20} /> 正在加载评测运行…
        </div>
      )}
      {loadError && <ErrorBox>{loadError}</ErrorBox>}

      {run && (
        <>
          {running && (
            <div className="running-banner">
              <Spinner size={15} />
              <span>评测正在计算中，页面会自动刷新结果…</span>
            </div>
          )}
          {visibleTab === "overview" && (combination ? <CombinationOverview run={run} /> : <OverviewTab run={run} />)}
          {visibleTab === "samples" && (combination ? <CombinationSamples
            run={run} samples={samples} loading={samplesLoading} error={samplesError} offset={sampleOffset}
            onPage={(offset) => { setSamples(null); setSampleOffset(offset); }}
            onRetry={() => setSampleReload((prev) => prev + 1)}
          /> : <SamplesTab run={run} samples={samples} loading={samplesLoading} error={samplesError} />)}
          {visibleTab === "review" && hasHuman && <ReviewTab
            run={run} busy={reviewBusy || (generating ? "report" : null)} error={reviewError} success={reviewSuccess} revisionConflict={revisionConflict}
            onImport={importScores} onRefresh={() => void refreshRevision()} onSamples={() => setTab("samples")}
            onReport={() => { if (currentReportId) setSelectedReportId(currentReportId); setTab("report"); }}
          />}
          {visibleTab === "compare" && (combination ? (
            <CombinationCompareTab
              run={run}
              baselineOptions={baselineOptions}
              baselineId={baselineId}
              setBaselineId={(id) => {
                setBaselineId(id);
                if (id !== compareLoadedFor) {
                  setCompare(null);
                  setCompareLoadedFor("");
                }
              }}
              compare={compare && "gate" in compare ? compare : null}
              loading={compareLoading}
              error={compareError}
              onReload={() => void loadCompare(baselineId)}
              onGenerate={() => void generateReport("comparison")}
              generating={generating === "comparison"}
              onApproved={(updated) => {
                setRun(updated);
                onRunUpdated?.(updated);
                void loadCompare(baselineId);
              }}
            />
          ) : (
            <CompareTab
              run={run}
              baselineOptions={baselineOptions}
              baselineId={baselineId}
              setBaselineId={(id) => {
                setBaselineId(id);
                if (id !== compareLoadedFor) {
                  setCompare(null);
                  setCompareLoadedFor("");
                }
              }}
              compare={compare && !("gate" in compare) ? compare : null}
              loading={compareLoading}
              error={compareError}
              onReload={() => void loadCompare(baselineId)}
              onGenerate={() => void generateReport("comparison")}
              generating={generating === "comparison"}
            />
          ))}
          {visibleTab === "report" && (
            <div className="report-tab">
              <div className="report-toolbar">
                <div className="report-toolbar-info">
                  <FileText size={16} />
                  <span>
                    {combination ? "报告记录各维度结果和分母；对比报告附带回归清单与晋升门禁。人工评分回填后会生成新修订，历史报告包可继续下载。" : "报告包含 Markdown 正文与 JSON 结果包；对比报告会附带样本级结果。"}
                    {!combination && baselineName ? ` 当前基线：${baselineName}` : ""}
                  </span>
                </div>
                <div className="report-toolbar-actions">
                  <button
                    className={`btn ${combination ? "btn-primary" : "btn-outline"} btn-sm`}
                    onClick={() => combination && currentReportId ? setSelectedReportId(currentReportId) : void generateReport("run")}
                    disabled={!!generating || !!reviewBusy || run.status !== "completed" || (!!currentReportId && selectedReportId === currentReportId)}
                  >
                    {generating === "run" ? <Spinner size={13} /> : <Play size={14} />}
                    {combination && currentReportId ? "查看当前报告" : "生成运行报告"}
                  </button>
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={() => void generateReport("comparison")}
                    disabled={!!generating || run.status !== "completed" || !baselineId}
                    title={!baselineId ? "请先在「对比」页选择基线运行" : "生成对比报告"}
                  >
                    {generating === "comparison" ? <Spinner size={13} /> : <FileText size={14} />}
                    生成对比报告
                  </button>
                </div>
              </div>
              {reportListError && <div className="form-stack">
                <ErrorBox>{reportListError}</ErrorBox>
                <div><button className="btn btn-outline btn-sm" onClick={() => setReportReload((prev) => prev + 1)}>重新加载报告列表</button></div>
              </div>}
              {run.status !== "completed" ? (
                <InfoBox>评测运行完成后才能生成报告。</InfoBox>
              ) : reportListLoading && sortedReports.length === 0 && !selectedReportId ? <div className="loading-row"><Spinner size={16} /> 正在加载报告列表…</div>
                : sortedReports.length === 0 && !currentReportId && !selectedReportId ? (
                <div className="empty-card">
                  <FileText size={20} />
                  <div>
                    <strong>还没有报告</strong>
                    <span>{combination ? "点击上方按钮生成当前修订的运行报告。" : "点击上方按钮生成运行报告，或先生成对比报告总结版本差异。"}</span>
                  </div>
                </div>
              ) : (
                <div className="report-layout">
                  <div className="report-sidebar">
                    {currentReportId && !sortedReports.some((rep) => rep.id === currentReportId) && <button
                      className={`report-list-btn ${selectedReportId === currentReportId ? "active" : ""}`}
                      aria-pressed={selectedReportId === currentReportId}
                      onClick={() => setSelectedReportId(currentReportId)}
                    ><span className="mini-tag accent">当前</span><strong>修订 {revision ?? "—"} 的报告</strong></button>}
                    {sortedReports.map((rep) => (
                      <button
                        key={rep.id}
                        className={`report-list-btn ${selectedReportId === rep.id ? "active" : ""}`}
                        aria-pressed={selectedReportId === rep.id}
                        onClick={() => setSelectedReportId(rep.id)}
                      >
                        <span className={`mini-tag ${rep.id === currentReportId ? "accent" : ""}`}>{rep.id === currentReportId ? "当前" : rep.kind === "comparison" ? "对比" : combination && currentReportId ? "历史" : "运行"}</span>
                        <div>
                          <strong>{rep.title}</strong>
                          <em>{fmtShortDate(rep.created_at)}</em>
                        </div>
                      </button>
                    ))}
                  </div>
                  <div className="report-preview">
                    {reportLoading ? (
                      <div className="loading-row">
                        <Spinner size={16} /> 正在加载报告…
                      </div>
                    ) : reportError ? <div className="form-stack">
                      <ErrorBox>{reportError}</ErrorBox>
                      <div><button className="btn btn-outline btn-sm" onClick={() => setReportReload((prev) => prev + 1)}>重新加载报告</button></div>
                    </div> : selectedReport && selectedReport.id === selectedReportId ? (
                      <>
                        <div className="report-preview-head">
                          <div>
                            <strong>{selectedReport.title}</strong>
                            <span>
                              {reportLabel(selectedReport)} · {fmtShortDate(selectedReport.created_at)}
                            </span>
                          </div>
                          <a className="btn btn-primary btn-sm" href={selectedReport.download_url} download>
                            <Download size={14} />
                            下载报告包
                          </a>
                        </div>
                        <div className="report-markdown">
                          <Markdown>{selectedReport.markdown || ""}</Markdown>
                        </div>
                      </>
                    ) : (
                      <div className="panel-placeholder">选择左侧报告查看内容</div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </Modal>
  );
}
