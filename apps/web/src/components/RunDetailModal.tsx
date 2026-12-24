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
} from "lucide-react";
import { api } from "../api";
import type { Comparison, ComparisonMetric, EvalRun, ReportInfo, SampleRow } from "../types";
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
import { ErrorBox, InfoBox, Modal, Spinner, StatusPill } from "./ui";

type TabKey = "overview" | "samples" | "compare" | "report";

const TABS: { key: TabKey; label: string; icon: any }[] = [
  { key: "overview", label: "概览", icon: BarChart3 },
  { key: "samples", label: "样本", icon: Table2 },
  { key: "compare", label: "对比", icon: ArrowLeftRight },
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
  const [samplesLoading, setSamplesLoading] = useState(false);
  const [samplesError, setSamplesError] = useState<string | null>(null);

  const [baselineOptions, setBaselineOptions] = useState<EvalRun[]>([]);
  const [baselineId, setBaselineId] = useState<string>(initialBaselineId || "");
  const [compare, setCompare] = useState<Comparison | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [compareLoadedFor, setCompareLoadedFor] = useState<string>("");

  const [reports, setReports] = useState<ReportInfo[]>([]);
  const [selectedReport, setSelectedReport] = useState<ReportInfo | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [generating, setGenerating] = useState<"run" | "comparison" | null>(null);
  const handledInitialReport = useRef<string | null>(null);

  // load run (poll while queued/running)
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    setLoading(true);
    setLoadError(null);
    setRun(null);
    setSamples(null);
    setCompare(null);
    setSelectedReport(null);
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

  // when run completes: load baselines + reports
  useEffect(() => {
    if (!run || run.status !== "completed") return;
    let cancelled = false;
    api
      .runs({ project_id: run.project_id, dataset_id: run.dataset_id, limit: 100 })
      .then((list) => {
        if (cancelled) return;
        const options = list.filter((r) => r.id !== run.id && r.status === "completed" && r.task_type === run.task_type);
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
    api
      .reports({ run_id: run.id })
      .then((list) => {
        if (cancelled) return;
        setReports(list);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [run?.id, run?.status]);

  // initial / auto report selection
  const openReport = async (id: string) => {
    setReportLoading(true);
    try {
      const detail = await api.report(id);
      setSelectedReport(detail);
    } catch (err: any) {
      onToast("error", err?.message || "加载报告失败");
    } finally {
      setReportLoading(false);
    }
  };

  useEffect(() => {
    if (tab !== "report" || !run || run.status !== "completed") return;
    if (initialReportId && handledInitialReport.current !== initialReportId) {
      handledInitialReport.current = initialReportId;
      void openReport(initialReportId);
      return;
    }
    if (!selectedReport && reports.length > 0 && !reportLoading) {
      void openReport(reports[0].id);
    }
  }, [tab, run?.status, reports, initialReportId]);

  // samples on demand
  useEffect(() => {
    if (tab !== "samples" || !run || run.status !== "completed" || samples || samplesLoading) return;
    setSamplesLoading(true);
    setSamplesError(null);
    api
      .runSamples(run.id, 100)
      .then((res) => setSamples({ items: res.items, total: res.total }))
      .catch((err) => setSamplesError(err?.message || "加载样本失败"))
      .finally(() => setSamplesLoading(false));
  }, [tab, run?.status]);

  // compare on demand
  const loadCompare = async (baseId: string) => {
    if (!baseId) return;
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
  }, [tab, baselineId, run?.status, compareLoadedFor]);

  const generateReport = async (kind: "run" | "comparison") => {
    if (!run) return;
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
        session_id: sessionId || undefined,
      });
      onToast("success", kind === "comparison" ? "对比报告已生成" : "运行报告已生成");
      setReports((prev) => [rep, ...prev.filter((r) => r.id !== rep.id)]);
      setSelectedReport(rep);
      setTab("report");
    } catch (err: any) {
      onToast("error", err?.message || "生成报告失败");
    } finally {
      setGenerating(null);
    }
  };

  const patchRunsList = (r: EvalRun) => {
    setBaselineOptions((prev) => prev); // no-op placeholder to keep state stable
    onRunUpdated?.(r);
  };

  const baselineName = useMemo(() => baselineOptions.find((o) => o.id === baselineId)?.name, [baselineOptions, baselineId]);
  const running = Boolean(run && (run.status === "queued" || run.status === "running"));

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
          ? `${TASK_LABELS[run.task_type]} · ${run.dataset_name} · ${run.result_name} · ${run.id}`
          : `运行 ID：${runId}`
      }
      onClose={onClose}
      size="xl"
    >
      <div className="detail-tabs">
        {TABS.map((t) => {
          const Icon = t.icon;
          return (
            <button key={t.key} className={`detail-tab ${tab === t.key ? "active" : ""}`} onClick={() => setTab(t.key)}>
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
          {tab === "overview" && <OverviewTab run={run} />}
          {tab === "samples" && (
            <SamplesTab run={run} samples={samples} loading={samplesLoading} error={samplesError} />
          )}
          {tab === "compare" && (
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
              compare={compare}
              loading={compareLoading}
              error={compareError}
              onReload={() => void loadCompare(baselineId)}
              onGenerate={() => void generateReport("comparison")}
              generating={generating === "comparison"}
            />
          )}
          {tab === "report" && (
            <div className="report-tab">
              <div className="report-toolbar">
                <div className="report-toolbar-info">
                  <FileText size={16} />
                  <span>
                    报告包含 Markdown 正文与 JSON 结果包；对比报告会附带样本级结果。
                    {baselineName ? ` 当前基线：${baselineName}` : ""}
                  </span>
                </div>
                <div className="report-toolbar-actions">
                  <button
                    className="btn btn-outline btn-sm"
                    onClick={() => void generateReport("run")}
                    disabled={!!generating || run.status !== "completed"}
                  >
                    {generating === "run" ? <Spinner size={13} /> : <Play size={14} />}
                    生成运行报告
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
              {run.status !== "completed" ? (
                <InfoBox>评测运行完成后才能生成报告。</InfoBox>
              ) : reports.length === 0 ? (
                <div className="empty-card">
                  <FileText size={20} />
                  <div>
                    <strong>还没有报告</strong>
                    <span>点击上方按钮生成运行报告，或先生成对比报告总结版本差异。</span>
                  </div>
                </div>
              ) : (
                <div className="report-layout">
                  <div className="report-sidebar">
                    {reports.map((rep) => (
                      <button
                        key={rep.id}
                        className={`report-list-btn ${selectedReport?.id === rep.id ? "active" : ""}`}
                        onClick={() => void openReport(rep.id)}
                      >
                        <span className="mini-tag">{rep.kind === "comparison" ? "对比" : "运行"}</span>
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
                    ) : selectedReport ? (
                      <>
                        <div className="report-preview-head">
                          <div>
                            <strong>{selectedReport.title}</strong>
                            <span>
                              {selectedReport.kind === "comparison" ? "对比报告" : "运行报告"} · {fmtShortDate(selectedReport.created_at)}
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
