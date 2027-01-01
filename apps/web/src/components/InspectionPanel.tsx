import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, ClipboardCheck, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../api";
import type { Execution, InspectionCounters, InspectionState, Project } from "../types";
import { briefValue, fmtPercentPlain, fmtShortDate } from "../format";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const VERDICTS = [
  { key: "correct", label: "正确", tone: "good" },
  { key: "partial", label: "部份正确", tone: "wait" },
  { key: "wrong", label: "错误", tone: "danger" },
] as const;

const FILTERS = [
  { key: "", label: "全部" },
  { key: "pending", label: "未评" },
  { key: "correct", label: "正确" },
  { key: "partial", label: "部份正确" },
  { key: "wrong", label: "错误" },
];

const EMPTY_COUNTERS: InspectionCounters = { sample_size: 0, reviewed: 0, correct: 0, partial: 0, wrong: 0, pending: 0 };

export default function InspectionPanel({
  project,
  execution,
  executions,
  inspection,
  onSelectExecution,
  onInspectionChanged,
  onSaveInspectionConfig,
  onToast,
}: {
  project: Project;
  execution: Execution | null;
  executions: Execution[];
  inspection: InspectionState | null;
  onSelectExecution: (execution: Execution) => void;
  onInspectionChanged: () => void;
  onSaveInspectionConfig: (config: { ratio: number; name?: string }) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [ratio, setRatio] = useState(project.workflow?.inspectionConfig?.ratio ?? 0.1);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [items, setItems] = useState<Record<string, any>[]>([]);
  const [counts, setCounts] = useState<InspectionCounters>(EMPTY_COUNTERS);
  const [loadingItems, setLoadingItems] = useState(false);
  const [filter, setFilter] = useState("");
  const [cursor, setCursor] = useState(0);
  const [note, setNote] = useState("");
  const [scoring, setScoring] = useState(false);

  const finished = execution && ["succeeded", "cancelled", "failed"].includes(execution.status);
  const meta = inspection?.meta;
  const summary = inspection?.summary;

  const annotationColumns = useMemo(
    () => execution?.spec_snapshot?.dimensions?.flatMap((d) => d.fields.map((f) => `${d.id}.${f.key}`)) || [],
    [execution],
  );

  const loadItems = useCallback(async (executionId: string, verdict: string) => {
    setLoadingItems(true);
    setError(null);
    try {
      const all: Record<string, any>[] = [];
      let offset = 0;
      let total = 0;
      let counters: InspectionCounters = EMPTY_COUNTERS;
      do {
        const page = await api.inspectionItems(executionId, { offset, limit: 200, verdict: verdict || undefined });
        all.push(...page.items);
        total = page.total;
        counters = (page.counts as InspectionCounters) || EMPTY_COUNTERS;
        offset += 200;
      } while (all.length < total && offset < 10000);
      setItems(all);
      setCounts(counters);
      setCursor(0);
    } catch (err: any) {
      setError(err?.message || "加载抽检样本失败");
    } finally {
      setLoadingItems(false);
    }
  }, []);

  useEffect(() => {
    if (execution && meta) {
      void loadItems(execution.id, filter);
    } else {
      setItems([]);
      setCounts(EMPTY_COUNTERS);
    }
  }, [execution?.id, meta?.created_at, filter, loadItems]);

  const current = items[cursor] || null;

  useEffect(() => {
    setNote(current ? String(current["inspection.note"] || "") : "");
  }, [cursor, current?.sample_id]);

  const create = async () => {
    if (!execution) return;
    setCreating(true);
    setError(null);
    try {
      await api.createInspection(execution.id, { ratio, name: name.trim() || undefined });
      onSaveInspectionConfig({ ratio, name: name.trim() || undefined });
      setName("");
      onInspectionChanged();
      onToast("success", "抽检已创建，开始逐条打分");
    } catch (err: any) {
      setError(err?.message || "创建抽检失败");
    } finally {
      setCreating(false);
    }
  };

  const score = async (verdict: string) => {
    if (!execution || !current) return;
    setScoring(true);
    setError(null);
    try {
      const sampleId = String(current.sample_id);
      const state = await api.scoreInspectionItem(execution.id, sampleId, { verdict, note });
      setItems((prev) => prev.map((r) => String(r.sample_id) === sampleId
        ? { ...r, "inspection.verdict": verdict, "inspection.note": note }
        : r));
      if (state.counters) setCounts(state.counters);
      onInspectionChanged();
      if (cursor < items.length - 1) setCursor((c) => c + 1);
    } catch (err: any) {
      setError(err?.message || "打分失败");
    } finally {
      setScoring(false);
    }
  };

  const remove = async () => {
    if (!execution || !meta) return;
    if (!window.confirm(`删除抽检「${meta.name}」？将清除宽表中的人工打标列，不可恢复。`)) return;
    try {
      await api.deleteInspection(execution.id);
      setItems([]);
      setCounts(EMPTY_COUNTERS);
      onInspectionChanged();
      onToast("success", "抽检已删除");
    } catch (err: any) {
      onToast("error", `删除失败：${err?.message || err}`);
    }
  };

  const rawColumns = useMemo(() => {
    if (!current) return [];
    return Object.keys(current).filter((k) => k !== "sample_id" && !k.startsWith("inspection.") && !annotationColumns.includes(k));
  }, [current, annotationColumns]);

  const reviewed = counts.reviewed;
  const percent = counts.sample_size > 0 ? Math.round((reviewed / counts.sample_size) * 100) : 0;

  return (
    <div className="form-stack">
      <section className="detail-card form-stack">
        <div className="detail-section-title">抽检数据源</div>
        <label className="field">
          <span className="field-label">以哪份执行数据为准</span>
          <select
            className="select"
            value={execution?.id || ""}
            onChange={(e) => { const exe = executions.find((x) => x.id === e.target.value); if (exe) onSelectExecution(exe); }}
            disabled={creating || executions.length === 0}
          >
            {executions.length === 0 && <option value="">请先在阶段 3 发起执行</option>}
            {executions.map((exe) => (
              <option key={exe.id} value={exe.id}>{exe.name}（{exe.processed}/{exe.total} · {exe.status}）</option>
            ))}
          </select>
          <span className="field-hint">抽检从所选执行的宽表中随机抽样，人工逐条判定机器标注是否正确。</span>
        </label>
      </section>

      {!execution && <InfoBox>请先在阶段 3 发起执行；执行结束后即可抽检。</InfoBox>}
      {execution && !finished && <InfoBox>执行尚未结束（{execution.status}），结束后可抽检。</InfoBox>}

      {execution && finished && !meta && (
        <section className="detail-card detail-card-primary form-stack">
          <div className="detail-section-title">创建人工抽检</div>
          <div className="detail-note">按比例随机抽样（1%–100%，保底 1 条），抽中的行会在宽表后追加 inspection.* 打标列；记录随机种子，抽样可复现。</div>
          <div className="spec-dim-head">
            <Field label="抽样比例" hint={`当前约 ${Math.max(1, Math.round((execution.total || 0) * ratio))} 条`}>
              <input className="input" type="number" min={0.01} max={1} step={0.01} value={ratio} onChange={(e) => setRatio(Number(e.target.value))} disabled={creating} />
            </Field>
            <Field label="抽检名称（可选）">
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={`人工抽检 · ${execution.name}`} disabled={creating} />
            </Field>
          </div>
          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="form-actions sticky">
            <button className="btn btn-primary" onClick={() => void create()} disabled={creating || !(ratio > 0)}>
              {creating ? <Spinner size={14} /> : <ClipboardCheck size={14} />}
              {creating ? "创建中…" : "创建抽检"}
            </button>
          </div>
        </section>
      )}

      {execution && finished && meta && (
        <section className="detail-card detail-card-primary form-stack">
          <div className="combination-toolbar">
            <div className="detail-section-title">{meta.name}</div>
            <div className="report-toolbar-actions">
              <button className="btn btn-outline btn-sm" onClick={() => void loadItems(execution.id, filter)} disabled={loadingItems}>
                {loadingItems ? <Spinner size={13} /> : <RefreshCw size={13} />} 刷新
              </button>
              <button className="btn btn-outline btn-sm" onClick={() => void remove()}><Trash2 size={13} /> 删除抽检</button>
            </div>
          </div>
          <div className="detail-note">
            抽样 {meta.sample_size} 条（比例 {fmtPercentPlain(meta.ratio)} · 种子 {meta.seed}）· 已评 {reviewed}/{meta.sample_size} · {meta.status === "completed" ? "已完成" : "进行中"} · {fmtShortDate(meta.created_at)}
          </div>
          <div className="exec-progress-track"><div className="exec-progress-fill" style={{ width: `${percent}%` }} /></div>
          <div className="chip-select">
            {FILTERS.map((f) => {
              const count = f.key === "" ? counts.sample_size : f.key === "pending" ? counts.pending : (counts as any)[f.key];
              return (
                <button key={f.key} type="button" className={`select-chip ${filter === f.key ? "active" : ""}`} onClick={() => setFilter(f.key)}>
                  {f.label}{typeof count === "number" ? ` ${count}` : ""}
                </button>
              );
            })}
          </div>

          {summary && reviewed > 0 && (
            <div className="detail-note">
              严格正确率 {fmtPercentPlain(summary.correct_rate)} · 加权正确率 {fmtPercentPlain(summary.weighted_rate)}（部份正确按 0.5 计）· 正确 {counts.correct} / 部份 {counts.partial} / 错误 {counts.wrong}
            </div>
          )}

          {error && <ErrorBox>{error}</ErrorBox>}
          {loadingItems && <div className="loading-row"><Spinner size={16} /> 正在加载抽检样本…</div>}

          {!loadingItems && items.length === 0 && <InfoBox>当前筛选下没有样本。</InfoBox>}

          {!loadingItems && current && (
            <div className="inspection-item form-stack">
              <div className="combination-toolbar">
                <span className="field-label">样本 {cursor + 1} / {items.length} · {String(current.sample_id)}</span>
                <div className="report-toolbar-actions">
                  <button className="btn btn-outline btn-sm" onClick={() => setCursor((c) => Math.max(0, c - 1))} disabled={cursor === 0}><ChevronLeft size={13} /> 上一条</button>
                  <button className="btn btn-outline btn-sm" onClick={() => setCursor((c) => Math.min(items.length - 1, c + 1))} disabled={cursor >= items.length - 1}>下一条 <ChevronRight size={13} /></button>
                </div>
              </div>

              <div className="inspection-fields">
                <div className="inspection-field-group">
                  <div className="field-label">原始内容</div>
                  {rawColumns.length === 0 && <div className="field-hint standalone">无原始列</div>}
                  {rawColumns.map((col) => (
                    <div key={col} className="inspection-field">
                      <span className="inspection-field-key">{col}</span>
                      <span className="inspection-field-val">{briefValue(current[col], 300)}</span>
                    </div>
                  ))}
                </div>
                <div className="inspection-field-group">
                  <div className="field-label">机器标注</div>
                  {annotationColumns.map((col) => (
                    <div key={col} className="inspection-field">
                      <span className="inspection-field-key">{col}</span>
                      <span className="inspection-field-val">{briefValue(current[col], 300)}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="inspection-score-bar">
                <Field label={`人工备注（可选） · 第 ${cursor + 1} / ${items.length} 条`}>
                  <textarea className="textarea" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="记录判定依据或问题说明" disabled={scoring} />
                </Field>

                <div className="inspection-verdicts">
                  {VERDICTS.map((v) => (
                    <button
                      key={v.key}
                      className={`btn btn-sm inspection-verdict tone-${v.tone} ${current["inspection.verdict"] === v.key ? "selected" : ""}`}
                      onClick={() => void score(v.key)}
                      disabled={scoring}
                    >
                      {v.label}
                    </button>
                  ))}
                  {current["inspection.verdict"] && current["inspection.verdict"] !== "pending" && (
                    <span className="field-hint standalone">已判：{VERDICTS.find((v) => v.key === current["inspection.verdict"])?.label || current["inspection.verdict"]}</span>
                  )}
                  <span className="inspection-nav">
                    <button className="btn btn-outline btn-sm" onClick={() => setCursor((c) => Math.max(0, c - 1))} disabled={cursor === 0 || scoring}>
                      <ChevronLeft size={13} /> 上一条
                    </button>
                    <button className="btn btn-outline btn-sm" onClick={() => setCursor((c) => Math.min(items.length - 1, c + 1))} disabled={cursor >= items.length - 1 || scoring}>
                      下一条 <ChevronRight size={13} />
                    </button>
                  </span>
                </div>
              </div>
            </div>
          )}

          {meta.status === "completed" && (
            <InfoBox>抽检已完成，可前往阶段 5 生成报告；报告将附带人工抽检正确率作为参考。</InfoBox>
          )}
        </section>
      )}
    </div>
  );
}