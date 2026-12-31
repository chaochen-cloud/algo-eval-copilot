import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers, Pencil, Play, RefreshCw, RotateCcw, Save, Square, Table2, Trash2 } from "lucide-react";
import { api } from "../api";
import type { EvalSpec, EvalTable, Execution, ExecutionConfig, ExecutionProgressPayload, Project, SampleEntry, SessionEvent } from "../types";
import { fmtShortDate } from "../format";
import DataTable from "./DataTable";
import ProcessViewer from "./ProcessViewer";
import AgentModelPicker, { type AgentModelChoice } from "./AgentModelPicker";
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
  executionConfig,
  onSaveExecutionConfig,
  onOpenStage,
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
  executionConfig: ExecutionConfig | null;
  onSaveExecutionConfig: (config: ExecutionConfig) => void;
  onOpenStage: (stage: number) => void;
  onSelect: (execution: Execution) => void;
  onStarted: (execution: Execution) => void;
  onUpdated: (execution: Execution) => void;
  onDeleted: (id: string) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [agentModel, setAgentModel] = useState<AgentModelChoice>({ agent_profile_id: executionConfig?.agent_profile_id || "qoder", model: executionConfig?.model || null });
  const [concurrency, setConcurrency] = useState(executionConfig?.concurrency ?? 2);
  const [simulated, setSimulated] = useState(executionConfig?.simulated ?? false);
  const [name, setName] = useState(executionConfig?.name || "");
  const [starting, setStarting] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [agentNames, setAgentNames] = useState<Record<string, string>>({});

  useEffect(() => {
    api.agents().then((list) => setAgentNames(Object.fromEntries(list.map((a) => [a.id, a.name])))).catch(() => undefined);
  }, []);

  const agentLabel = (exe: Execution) => agentNames[exe.agent_profile_id || "qoder"] || exe.agent_profile_id || "qoder";

  const current = executions.find((e) => e.id === executionId) || null;
  const [progress, setProgress] = useState<ExecutionProgressPayload | null>(null);
  const [samplePage, setSamplePage] = useState<{ items: SampleEntry[]; total: number; counts: Record<string, number> }>({ items: [], total: 0, counts: {} });
  const [sampleOffset, setSampleOffset] = useState(0);
  const [sampleFilter, setSampleFilter] = useState("");
  const [viewerSampleId, setViewerSampleId] = useState<string | null>(null);
  const [wideRows, setWideRows] = useState<{ items: Record<string, unknown>[]; total: number } | null>(null);
  const [wideOffset, setWideOffset] = useState(0);
  const [wideLoading, setWideLoading] = useState(false);

  const active = current?.status === "queued" || current?.status === "running";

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

  // 运行中定时刷新宽表与执行状态：创建响应里 session_id 尚为空，
  // 轮询回填后订阅 effect 才能接上 SSE 实时进度
  useEffect(() => {
    if (!current || !active) return;
    const timer = setInterval(() => {
      void loadWideRows(current.id, wideOffset);
      refreshExecution(current.id);
    }, 2000);
    return () => clearInterval(timer);
  }, [current?.id, active, wideOffset, loadWideRows, refreshExecution]);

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
    agent_profile_id: agentModel.agent_profile_id,
    model: agentModel.model,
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
    setStarting(true);
    onSaveExecutionConfig(currentConfig());
    try {
      const execution = await api.createExecution({
        project_id: project.id,
        eval_table_id: table.id,
        eval_spec_id: spec.id,
        name: name.trim() || undefined,
        agent_profile_id: agentModel.agent_profile_id,
        model: agentModel.model || undefined,
        simulated,
        concurrency,
      });
      onStarted(execution);
      onToast("success", `执行「${execution.name}」已发起${simulated ? "（模拟）" : ""}`);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "发起执行失败");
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
    } catch (err) {
      onToast("error", `取消失败：${err instanceof Error ? err.message : String(err)}`);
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
    } catch (err) {
      onToast("error", `重跑失败：${err instanceof Error ? err.message : String(err)}`);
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
    } catch (err) {
      onToast("error", `删除失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const changeWideOffset = (next: number) => {
    if (!current) return;
    setWideOffset(next);
    void loadWideRows(current.id, next);
  };

  const launchSection = (
    <section className="detail-card detail-card-primary form-stack">
      <div className="detail-section-title">发起执行</div>
      <div className="workflow-context" aria-label="当前评测组合">
        <button type="button" className="context-chip" onClick={() => onOpenStage(1)} title="评测表在阶段 1 选定，点击前往修改">
          <Table2 size={14} />
          <span className="context-chip-label">评测表</span>
          <strong>{table ? `${table.name}（${table.row_count} 行）` : "未选择"}</strong>
          <Pencil size={12} className="context-edit" />
        </button>
        <span className="context-x" aria-hidden="true">×</span>
        <button type="button" className="context-chip" onClick={() => onOpenStage(2)} title="标注规范在阶段 2 选定，点击前往修改">
          <Layers size={14} />
          <span className="context-chip-label">规范</span>
          <strong>{spec ? `${spec.name}（${spec.annotation_columns.length} 列 · v${spec.version}）` : "未选择"}</strong>
          <Pencil size={12} className="context-edit" />
        </button>
      </div>
      <div className="detail-note">
        {table && spec
          ? "执行会为所选 Agent（默认 Qoder）启动独立 ACP 裁判会话，可能消耗额度。组合在阶段 1 / 2 选定，点击上方卡片可跳回修改。"
          : "请先在阶段 1 选定评测表、阶段 2 保存规范，再发起执行。"}
      </div>
      <AgentModelPicker value={agentModel} onChange={setAgentModel} disabled={starting || simulated} modelLabel="执行模型" />
      <div className="form-grid two">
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
          <span className="field-hint">并行评判的样本数（1–16），等于同时运行的裁判进程数；越高越快但占用更多内存与 Agent 并发额度。</span>
        </label>
        <label className="field">
          <span className="field-label">执行名称（可选）</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={`${table?.name || "评测表"} · ${spec?.name || "规范"}`} disabled={starting} />
          <span className="field-hint">留空时默认用「评测表 · 规范」并自动追加日期时间。</span>
        </label>
      </div>
      <label className="check-row">
        <input type="checkbox" checked={simulated} onChange={(e) => setSimulated(e.target.checked)} disabled={starting} />
        <span>模拟执行（不调用真实模型，用于演示流程）</span>
      </label>
      {runError && <ErrorBox>{runError}</ErrorBox>}
      <div className="form-actions sticky">
        <button className="btn btn-outline btn-sm" onClick={saveConfig} disabled={starting}>
          <Save size={13} /> 保存配置
        </button>
        <button className="btn btn-primary" onClick={() => void run()} disabled={starting || !table || !spec || table.status !== "ready"}>
          {starting ? <Spinner size={14} /> : <Play size={14} />}
          {starting ? "正在发起…" : "发起执行"}
        </button>
      </div>
    </section>
  );

  const historySection = executions.length > 0 && (
    <section className="detail-card form-stack">
      <div className="detail-section-title">执行历史 · {executions.length}</div>
      <div className="list-cards list-scroll-cap">
        {executions.map((exe) => (
          <div key={exe.id} className={`list-card ${exe.id === executionId ? "active" : ""}`}>
            <button className="list-card-main" onClick={() => onSelect(exe)}>
              <div className="list-card-body">
                <div className="list-card-title">{exe.name}</div>
                <div className="list-card-sub">
                  {exe.processed}/{exe.total} · <span className="count-good">成功 {exe.succeeded}</span> · <span className={exe.warnings > 0 ? "count-wait" : undefined}>告警 {exe.warnings}</span> · <span className={exe.failed > 0 ? "count-danger" : undefined}>失败 {exe.failed}</span> · {exe.simulated ? "模拟" : `${agentLabel(exe)} · ${exe.model || "默认模型"}`} · {fmtShortDate(exe.created_at)}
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
        ))}
      </div>
    </section>
  );

  const progressSection = current && (
    <section className={`detail-card form-stack ${active ? "detail-card-primary" : ""}`}>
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
          {processed}/{total}（{percent}%）· <span className="count-good">成功 {succeeded}</span> · <span className={warnings > 0 ? "count-wait" : undefined}>告警 {warnings}</span> · <span className={failed > 0 ? "count-danger" : undefined}>失败 {failed}</span>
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
  );

  return (
    <div className="form-stack">
      {(!table || !spec) && <InfoBox>请先完成阶段 1（评测表）与阶段 2（标注规范），再发起执行。</InfoBox>}

      {/* 执行中把实时进度与宽表置顶，无需滚到面板底部 */}
      {active && progressSection}
      {launchSection}
      {historySection}
      {!active && progressSection}

      {viewerSampleId && current && (
        <ProcessViewer executionId={current.id} sampleId={viewerSampleId} onClose={() => setViewerSampleId(null)} />
      )}
    </div>
  );
}