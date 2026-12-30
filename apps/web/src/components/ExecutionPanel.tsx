import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Play, RefreshCw, RotateCcw, Save, Square, Trash2 } from "lucide-react";
import { api } from "../api";
import type { EvalSpec, EvalTable, Execution, ExecutionConfig, ExecutionProgressPayload, ExecutionSamplePayload, Project, SampleEntry, SessionEvent } from "../types";
import { fmtShortDate } from "../format";
import DataTable from "./DataTable";
import ProcessViewer from "./ProcessViewer";
import { ErrorBox, InfoBox, Spinner, StatusPill } from "./ui";

const EXEC_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const SAMPLE_STATUS_LABELS: Record<string, string> = {
  succeeded: "成功",
  succeeded_with_errors: "有告警",
  failed: "失败",
  pending: "待处理",
};

const WIDE_PAGE_SIZE = 20;
const SAMPLE_PAGE_SIZE = 50;

export default function ExecutionPanel({
  project,
  table,
  spec,
  executions,
  executionId,
  specs,
  tables,
  executionConfig,
  onSaveExecutionConfig,
  onSelectSpec,
  onSelectTable,
  onSelect,
  onStarted,
  onUpdated,
  onDeleted,
  onToast,
}: {
  project: Project;
  table: EvalTable | null;
  spec: EvalSpec | null;
  executions: Execution[];
  executionId: string | null;
  specs: EvalSpec[];
  tables: EvalTable[];
  executionConfig: ExecutionConfig | null;
  onSaveExecutionConfig: (config: ExecutionConfig) => void;
  onSelectSpec: (spec: EvalSpec) => void;
  onSelectTable: (table: EvalTable) => void;
  onSelect: (execution: Execution) => void;
  onStarted: (execution: Execution) => void;
  onUpdated: (execution: Execution) => void;
  onDeleted: (id: string) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [models, setModels] = useState<string[]>([]);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelChoice, setModelChoice] = useState(executionConfig?.model || "");
  const [customModel, setCustomModel] = useState("");
  const [concurrency, setConcurrency] = useState(executionConfig?.concurrency ?? 2);
  const [simulated, setSimulated] = useState(executionConfig?.simulated ?? false);
  const [name, setName] = useState(executionConfig?.name || "");
  const [starting, setStarting] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [retrying, setRetrying] = useState(false);

  const current = executions.find((e) => e.id === executionId) || null;
  const [progress, setProgress] = useState<ExecutionProgressPayload | null>(null);
  const [samplePage, setSamplePage] = useState<{ items: SampleEntry[]; total: number; counts: Record<string, number> }>({ items: [], total: 0, counts: {} });
  const [sampleOffset, setSampleOffset] = useState(0);
  const [sampleFilter, setSampleFilter] = useState("");
  const [viewerSampleId, setViewerSampleId] = useState<string | null>(null);
  const [wideRows, setWideRows] = useState<{ items: Record<string, any>[]; total: number } | null>(null);
  const [wideOffset, setWideOffset] = useState(0);
  const [wideLoading, setWideLoading] = useState(false);

  const active = current?.status === "queued" || current?.status === "running";

  const loadModels = useCallback(() => {
    setModelsLoading(true);
    setModelsError(null);
    api
      .qoderModels()
      .then((data) => {
        setModels(data.models || []);
        if (data.error) setModelsError(data.error);
      })
      .catch((err: any) => setModelsError(err?.message || "无法获取模型列表"))
      .finally(() => setModelsLoading(false));
  }, []);

  useEffect(() => {
    loadModels();
  }, [loadModels]);

  // 已保存的模型若不在下拉列表中，回填为自定义模型
  useEffect(() => {
    if (models.length === 0) return;
    if (modelChoice && modelChoice !== "__custom" && !models.includes(modelChoice)) {
      setCustomModel(modelChoice);
      setModelChoice("__custom");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [models]);

  const loadSamples = useCallback(async (id: string, offset: number, filter: string) => {
    try {
      const data = await api.executionSamples(id, { offset, limit: SAMPLE_PAGE_SIZE, status: filter });
      setSamplePage({ items: data.items, total: data.total, counts: data.counts || {} });
    } catch {
      setSamplePage({ items: [], total: 0, counts: {} });
    }
  }, []);

  const refreshExecution = useCallback(
    (id: string) => {
      api
        .execution(id)
        .then((exe) => onUpdated(exe))
        .catch(() => undefined);
    },
    [onUpdated],
  );

  const loadWideRows = useCallback(async (id: string, offset: number) => {
    setWideLoading(true);
    try {
      const data = await api.executionWideRows(id, offset, WIDE_PAGE_SIZE);
      setWideRows({ items: data.items, total: data.total });
    } catch {
      setWideRows(null);
    } finally {
      setWideLoading(false);
    }
  }, []);

  // 订阅当前执行的会话事件流：回放历史 + SSE 实时进度
  useEffect(() => {
    setProgress(null);
    setWideRows(null);
    setWideOffset(0);
    setSampleOffset(0);
    setSampleFilter("");
    if (!current) return;
    const exeId = current.id;
    const sid = current.session_id;
    if (!sid) return;
    let cancelled = false;
    let source: EventSource | null = null;

    const handleEvent = (event: SessionEvent) => {
      const p = event.payload || {};
      if (p.execution_id && p.execution_id !== exeId) return;
      if (event.type === "execution.progress") {
        setProgress(p as ExecutionProgressPayload);
      } else if (event.type === "execution.status") {
        refreshExecution(exeId);
      }
    };

    api
      .events(sid, 0)
      .then((list) => {
        if (cancelled) return;
        list.forEach(handleEvent);
        const lastSeq = list.length ? list[list.length - 1].seq : 0;
        source = new EventSource(`/api/sessions/${sid}/stream?after=${lastSeq}`);
        source.onmessage = (ev) => {
          if (cancelled) return;
          try {
            handleEvent(JSON.parse(ev.data) as SessionEvent);
          } catch {
            // ignore malformed event
          }
        };
      })
      .catch(() => undefined);

    return () => {
      cancelled = true;
      source?.close();
    };
  }, [current?.id, current?.session_id, refreshExecution]);

  // 加载宽表结果（运行中实时刷新，结束后以过程文件为权威）
  useEffect(() => {
    if (!current) return;
    void loadWideRows(current.id, wideOffset);
    if (!active) refreshExecution(current.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.id, current?.status, wideOffset]);

  // 运行中定时刷新宽表，实时展示已完成的样本行
  useEffect(() => {
    if (!current || !active) return;
    const timer = setInterval(() => {
      void loadWideRows(current.id, wideOffset);
    }, 2000);
    return () => clearInterval(timer);
  }, [current?.id, active, wideOffset, loadWideRows]);

  // 样本列表分页加载（以过程文件为权威）；切换执行/页码/筛选时重载
  useEffect(() => {
    if (!current) return;
    void loadSamples(current.id, sampleOffset, sampleFilter);
  }, [current?.id, current?.status, sampleOffset, sampleFilter, loadSamples]);

  // 运行中定时刷新样本页，反映新完成的样本
  useEffect(() => {
    if (!current || !active) return;
    const timer = setInterval(() => {
      void loadSamples(current.id, sampleOffset, sampleFilter);
    }, 2000);
    return () => clearInterval(timer);
  }, [current?.id, active, sampleOffset, sampleFilter, loadSamples]);

  const total = active ? (progress?.total ?? current?.total ?? 0) : (current?.total ?? 0);
  const processed = active ? (progress?.processed ?? current?.processed ?? 0) : (current?.processed ?? 0);
  const succeeded = active ? (progress?.succeeded ?? current?.succeeded ?? 0) : (current?.succeeded ?? 0);
  const warnings = active ? (progress?.warnings ?? current?.warnings ?? 0) : (current?.warnings ?? 0);
  const failed = active ? (progress?.failed ?? current?.failed ?? 0) : (current?.failed ?? 0);
  const percent = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
  const sampleCounts = samplePage.counts;
  const sampleTotalAll = (sampleCounts.succeeded || 0) + (sampleCounts.succeeded_with_errors || 0) + (sampleCounts.failed || 0) + (sampleCounts.pending || 0);

  const wideColumns = useMemo(() => {
    const keys: string[] = [];
    (wideRows?.items || []).forEach((row) => {
      Object.keys(row).forEach((key) => {
        if (!keys.includes(key)) keys.push(key);
      });
    });
    return keys;
  }, [wideRows]);

  const annotationColumns = useMemo(() => current?.spec_snapshot?.dimensions?.flatMap((d) => d.fields.map((f) => `${d.id}.${f.key}`)) || [], [current]);

  const currentConfig = (): ExecutionConfig => ({
    model: (modelChoice === "__custom" ? customModel.trim() : modelChoice) || null,
    concurrency,
    simulated,
    name: name.trim() || null,
  });

  const saveConfig = () => {
    onSaveExecutionConfig(currentConfig());
    onToast("success", "执行配置已保存，下次发起自动沿用");
  };

  const run = async () => {
    if (!table || !spec) return;
    setRunError(null);
    const model = modelChoice === "__custom" ? customModel.trim() : modelChoice;
    setStarting(true);
    onSaveExecutionConfig(currentConfig());
    try {
      const execution = await api.createExecution({
        project_id: project.id,
        eval_table_id: table.id,
        eval_spec_id: spec.id,
        name: name.trim() || undefined,
        model: model || undefined,
        simulated,
        concurrency,
      });
      onStarted(execution);
      onToast("success", `执行「${execution.name}」已发起${simulated ? "（模拟）" : ""}`);
    } catch (err: any) {
      setRunError(err?.message || "发起执行失败");
    } finally {
      setStarting(false);
    }
  };

  const cancel = async () => {
    if (!current) return;
    setCancelling(true);
    try {
      const exe = await api.cancelExecution(current.id);
      onUpdated(exe);
      onToast("info", "已请求取消执行");
    } catch (err: any) {
      onToast("error", `取消失败：${err?.message || err}`);
    } finally {
      setCancelling(false);
    }
  };

  const retryFailed = async () => {
    if (!current) return;
    setRetrying(true);
    try {
      const exe = await api.retryFailedExecution(current.id);
      onUpdated(exe);
      onToast("success", `已在原执行上重跑失败样本（保留已成功 ${current.succeeded} 条）`);
    } catch (err: any) {
      onToast("error", `重跑失败：${err?.message || err}`);
    } finally {
      setRetrying(false);
    }
  };

  const removeExecution = async (exe: Execution) => {
    if (!window.confirm(`删除执行「${exe.name}」？将同时删除其宽表、过程记录与关联报告，不可恢复。`)) return;
    try {
      await api.deleteExecution(exe.id);
      onDeleted(exe.id);
      onToast("success", "执行已删除");
    } catch (err: any) {
      onToast("error", `删除失败：${err?.message || err}`);
    }
  };

  const changeWideOffset = (next: number) => {
    if (!current) return;
    setWideOffset(next);
    void loadWideRows(current.id, next);
  };

  return (
    <div className="form-stack">
      {(!table || !spec) && <InfoBox>请先完成阶段 1（评测表）与阶段 2（标注规范），再发起执行。</InfoBox>}

      <section className="detail-card form-stack">
        <div className="detail-section-title">发起执行</div>
        <div className="detail-note">
          {table && spec
            ? `评测表「${table.name}」（${table.row_count} 行）× 规范「${spec.name}」（${spec.annotation_columns.length} 个标注列）。执行会为本机 Qoder 启动独立 ACP 裁判会话，可能消耗额度。`
            : "选择评测表与规范后可发起执行。"}
        </div>
        <label className="field">
          <span className="field-label">评测表</span>
          <select
            className="select"
            value={table?.id || ""}
            onChange={(e) => { const t = tables.find((x) => x.id === e.target.value); if (t) onSelectTable(t); }}
            disabled={starting || tables.length === 0}
          >
            {tables.length === 0 && <option value="">请先在阶段 1 创建评测表</option>}
            {tables.map((t) => (
              <option key={t.id} value={t.id}>{t.name}（{t.row_count} 行）</option>
            ))}
          </select>
          <span className="field-hint">选择本次执行要评测的表；切换评测表会清空下游执行/报告指针。评测表在阶段 1 创建与管理。</span>
        </label>
        <label className="field">
          <span className="field-label">标注规范</span>
          <select
            className="select"
            value={spec?.id || ""}
            onChange={(e) => { const s = specs.find((x) => x.id === e.target.value); if (s) onSelectSpec(s); }}
            disabled={starting || specs.length === 0}
          >
            {specs.length === 0 && <option value="">请先在阶段 2 创建规范</option>}
            {specs.map((s) => (
              <option key={s.id} value={s.id}>{s.name}（{s.annotation_columns.length} 列 · v{s.version}）</option>
            ))}
          </select>
          <span className="field-hint">选择本次执行使用的规范；切换规范会清空下游执行/报告指针。规范在阶段 2 创建与管理。</span>
        </label>
        <div className="spec-dim-head">
          <label className="field">
            <span className="field-label">Qoder 模型</span>
            <div className="mode-select-row">
              <select className="select" value={modelChoice} onChange={(e) => setModelChoice(e.target.value)} disabled={starting || simulated}>
                <option value="">默认模型</option>
                {models.map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
                <option value="__custom">自定义…</option>
              </select>
              <button className="icon-btn" title="刷新模型列表" onClick={loadModels} disabled={modelsLoading}>
                {modelsLoading ? <Spinner size={14} /> : <RefreshCw size={14} />}
              </button>
            </div>
            {modelChoice === "__custom" && (
              <input className="input" value={customModel} onChange={(e) => setCustomModel(e.target.value)} placeholder="输入模型名称" disabled={starting || simulated} />
            )}
            {modelsError && <span className="field-hint">模型列表不可用（{modelsError}），可选择「自定义…」手动输入。</span>}
          </label>
          <label className="field">
            <span className="field-label">并发数</span>
            <input
              className="input"
              type="number"
              min={1}
              max={16}
              value={concurrency}
              onChange={(e) => setConcurrency(Math.max(1, Math.min(16, Number(e.target.value) || 1)))}
              disabled={starting}
            />
            <span className="field-hint">同时评判的样本数（1–16）。</span>
          </label>
        </div>
        <label className="field">
          <span className="field-label">执行名称（可选）</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={`${table?.name || "评测表"} · ${spec?.name || "规范"}`} disabled={starting} />
          <span className="field-hint">留空时默认用「评测表 · 规范」并自动追加日期时间，便于区分多次执行。</span>
        </label>
        <label className="check-row">
          <input type="checkbox" checked={simulated} onChange={(e) => setSimulated(e.target.checked)} disabled={starting} />
          <span>模拟执行（不调用真实模型，用于演示流程）</span>
        </label>
        {runError && <ErrorBox>{runError}</ErrorBox>}
        <div className="form-actions">
          <button className="btn btn-outline btn-sm" onClick={saveConfig} disabled={starting}>
            <Save size={13} /> 保存配置
          </button>
          <button className="btn btn-primary btn-sm" onClick={() => void run()} disabled={starting || !table || !spec || table.status !== "ready"}>
            {starting ? <Spinner size={13} /> : <Play size={13} />}
            {starting ? "正在发起…" : "发起执行"}
          </button>
        </div>
      </section>

      {executions.length > 0 && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">执行历史 · {executions.length}</div>
          <div className="list-cards list-scroll-cap">
            {executions.map((exe) => {
              const issue = exe.warnings > 0 || exe.failed > 0;
              return (
              <div key={exe.id} className={`list-card ${exe.id === executionId ? "active" : ""}`}>
                <button className="list-card-main" onClick={() => onSelect(exe)}>
                  <div className="list-card-body">
                    <div className="list-card-title">{exe.name}</div>
                    <div className="list-card-sub">
                      {exe.processed}/{exe.total} · <span className={issue ? "count-good" : undefined}>成功 {exe.succeeded}</span> · <span className={issue ? "count-wait" : undefined}>告警 {exe.warnings}</span> · <span className={issue ? "count-danger" : undefined}>失败 {exe.failed}</span> · {exe.simulated ? "模拟" : exe.model || "默认模型"} · {fmtShortDate(exe.created_at)}
                    </div>
                  </div>
                  <StatusPill status={exe.status === "succeeded" ? "completed" : exe.status} label={EXEC_STATUS_LABELS[exe.status] || exe.status} pulse={exe.status === "running" || exe.status === "queued"} />
                </button>
                <button
                  className="icon-btn list-card-delete"
                  title="删除执行"
                  aria-label={`删除执行 ${exe.name}`}
                  onClick={() => void removeExecution(exe)}
                  disabled={exe.status === "queued" || exe.status === "running"}
                >
                  <Trash2 size={14} />
                </button>
              </div>
              );
            })}
          </div>
        </section>
      )}

      {current && (
        <section className="detail-card form-stack">
          <div className="combination-toolbar">
            <div className="detail-section-title">执行进度 · {current.name}</div>
            <div className="report-toolbar-actions">
              {active && (
                <button className="btn btn-outline btn-sm" onClick={() => void cancel()} disabled={cancelling}>
                  {cancelling ? <Spinner size={13} /> : <Square size={13} />} 取消执行
                </button>
              )}
              {!active && (current.failed > 0 || current.warnings > 0 || current.processed < current.total) && (
                <button className="btn btn-outline btn-sm" onClick={() => void retryFailed()} disabled={retrying}>
                  {retrying ? <Spinner size={13} /> : <RotateCcw size={13} />} 重跑失败/告警
                </button>
              )}
              <button className="btn btn-ghost btn-sm" onClick={() => refreshExecution(current.id)}>
                <RefreshCw size={13} /> 刷新
              </button>
            </div>
          </div>
          <div className="exec-progress">
            <div className="exec-progress-track">
              <div className={`exec-progress-fill ${active ? "active" : ""} ${current.status === "failed" ? "failed" : ""}`} style={{ width: `${percent}%` }} />
            </div>
            <span className="exec-progress-text">
              {processed}/{total}（{percent}%）· <span className="count-good">成功 {succeeded}</span> · <span className="count-wait">告警 {warnings}</span> · <span className="count-danger">失败 {failed}</span>
            </span>
          </div>
          {current.error && <ErrorBox>{current.error}</ErrorBox>}

          {sampleTotalAll > 0 && (
            <div className="field">
              <span className="field-label">样本状态（点击查看评判过程）</span>
              <div className="chip-select">
                {[
                  { key: "", label: "全部", n: sampleTotalAll },
                  { key: "succeeded", label: "成功", n: sampleCounts.succeeded || 0 },
                  { key: "succeeded_with_errors", label: "告警", n: sampleCounts.succeeded_with_errors || 0 },
                  { key: "failed", label: "失败", n: sampleCounts.failed || 0 },
                ].map((f) => (
                  <button key={f.key || "all"} type="button" className={`select-chip ${sampleFilter === f.key ? "active" : ""}`} onClick={() => { setSampleFilter(f.key); setSampleOffset(0); }}>
                    {f.label} {f.n}
                  </button>
                ))}
              </div>
              <div className="sample-list">
                {samplePage.items.map((sample) => (
                  <button key={sample.sample_id} className="sample-item" onClick={() => setViewerSampleId(sample.sample_id)} title={sample.error || undefined}>
                    <span className="sample-id">{sample.sample_id}</span>
                    <StatusPill
                      status={sample.status === "succeeded" ? "completed" : sample.status === "succeeded_with_errors" ? "waiting_permission" : sample.status}
                      label={SAMPLE_STATUS_LABELS[sample.status] || sample.status}
                    />
                  </button>
                ))}
              </div>
              {samplePage.total > SAMPLE_PAGE_SIZE && (
                <div className="combination-pagination">
                  <span className="detail-note" role="status">{sampleOffset + 1}–{Math.min(sampleOffset + SAMPLE_PAGE_SIZE, samplePage.total)} / {samplePage.total}</span>
                  <button className="btn btn-outline btn-sm" disabled={sampleOffset === 0} onClick={() => setSampleOffset(Math.max(0, sampleOffset - SAMPLE_PAGE_SIZE))}>上一页</button>
                  <button className="btn btn-outline btn-sm" disabled={sampleOffset + SAMPLE_PAGE_SIZE >= samplePage.total} onClick={() => setSampleOffset(sampleOffset + SAMPLE_PAGE_SIZE)}>下一页</button>
                </div>
              )}
            </div>
          )}

          {wideRows && wideRows.total > 0 && (
            <div className="field">
              <span className="field-label">执行宽表（原始列 + 标注列）{active ? " · 实时" : ""}</span>
              <DataTable
                columns={wideColumns}
                rows={wideRows.items}
                total={wideRows.total}
                offset={wideOffset}
                limit={WIDE_PAGE_SIZE}
                onOffsetChange={changeWideOffset}
                loading={wideLoading}
                highlightColumns={annotationColumns}
                onRowClick={(row) => row.sample_id !== undefined && setViewerSampleId(String(row.sample_id))}
                tall
              />
            </div>
          )}
          {!active && current.status === "succeeded" && (
            <InfoBox>执行已完成，可前往阶段 4 人工抽检，或阶段 5 生成报告。</InfoBox>
          )}
        </section>
      )}

      {viewerSampleId && current && (
        <ProcessViewer executionId={current.id} sampleId={viewerSampleId} onClose={() => setViewerSampleId(null)} />
      )}
    </div>
  );
}