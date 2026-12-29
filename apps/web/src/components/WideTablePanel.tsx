import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Download } from "lucide-react";
import { api } from "../api";
import type { EvalRun, SampleRow } from "../types";
import { runStatusLabel, stringifyValue } from "../format";
import { ErrorBox, Spinner, StatusPill } from "./ui";

const PAGE_SIZE = 50;
const OBJECT_FIELDS = ["input", "prediction", "metadata"] as const;

type Mode = "folded" | "expanded";

function leaf(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function objectKeys(rows: SampleRow[], field: string): string[] {
  const keys = new Set<string>();
  for (const row of rows) {
    const value = (row as Record<string, any>)[field];
    if (value && typeof value === "object" && !Array.isArray(value)) Object.keys(value).forEach((k) => keys.add(k));
  }
  return Array.from(keys).sort();
}

function buildHeaders(rows: SampleRow[], plan: { dimensions: { id: string }[] } | null, mode: Mode, dims: string[] | null): string[] {
  const dimIds = plan ? plan.dimensions.map((d) => d.id).filter((id) => dims === null || dims.includes(id)) : [];
  const headers: string[] = mode === "folded" ? ["sample_id", "input", "label", "prediction", "metadata"] : ["sample_id", "label"];
  if (mode === "expanded") {
    for (const field of OBJECT_FIELDS) {
      const keys = objectKeys(rows, field);
      const hasScalar = rows.some((r) => {
        const value = (r as Record<string, any>)[field];
        return value !== null && value !== undefined && typeof value !== "object";
      });
      headers.push(...keys.map((k) => `${field}.${k}`));
      if (hasScalar || !keys.length) headers.push(field);
    }
  }
  if (plan) {
    for (const id of dimIds) {
      if (mode === "folded") headers.push(id);
      else {
        headers.push(`${id}.status`, `${id}.score`, `${id}.reason`);
        const scoreKeys = new Set<string>();
        for (const row of rows) {
          const scores = (row.dimensions?.[id] as Record<string, any> | undefined)?.scores;
          if (scores && typeof scores === "object") Object.keys(scores).forEach((k) => scoreKeys.add(k));
        }
        headers.push(...Array.from(scoreKeys).sort().map((k) => `${id}.scores.${k}`));
      }
    }
  } else if (mode === "folded") headers.push("scores");
  else {
    const scoreKeys = new Set<string>();
    for (const row of rows) Object.keys(row.scores || {}).forEach((k) => scoreKeys.add(k));
    headers.push(...Array.from(scoreKeys).sort().map((k) => `scores.${k}`));
  }
  return headers;
}

function cellText(row: SampleRow, header: string, plan: { dimensions: { id: string }[] } | null, mode: Mode): string {
  if (header === "sample_id") return leaf(row.sample_id);
  if (header === "label") return leaf(row.label);
  if (header === "scores") return JSON.stringify(row.scores || {});
  if (header.startsWith("scores.")) return leaf((row.scores || {})[header.slice(7)]);
  const objField = OBJECT_FIELDS.find((f) => header === f || header.startsWith(`${f}.`));
  if (objField) {
    const value = (row as Record<string, any>)[objField];
    if (header === objField) return leaf(value);
    return value && typeof value === "object" ? leaf(value[header.slice(objField.length + 1)]) : "";
  }
  const dimIds = plan ? plan.dimensions.map((d) => d.id) : [];
  const dim = dimIds.find((id) => header === id || header.startsWith(`${id}.`));
  if (!dim) return "";
  const cell = row.dimensions?.[dim] as Record<string, any> | undefined;
  if (header === dim) return cell ? JSON.stringify(cell) : "";
  const sub = header.slice(dim.length + 1);
  if (sub.startsWith("scores.")) return leaf((cell?.scores || {})[sub.slice(7)]);
  return leaf(cell?.[sub]);
}

export default function WideTablePanel({ run, configDimensions }: {
  run: EvalRun | null;
  configDimensions?: string[] | null;
}) {
  const [mode, setMode] = useState<Mode>("folded");
  const [offset, setOffset] = useState(0);
  const [localDims, setLocalDims] = useState<string[] | null | undefined>(undefined);
  const [rows, setRows] = useState<SampleRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const plan = (run?.summary?.combination as { dimensions: { id: string; name: string }[] } | undefined) ?? null;
  const effectiveDims = localDims !== undefined ? localDims : (configDimensions ?? null);
  const dimOptions = plan?.dimensions ?? [];

  useEffect(() => {
    if (!run || run.status !== "completed") return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    api.runSamples(run.id, PAGE_SIZE, offset)
      .then((data) => {
        if (cancelled) return;
        setRows(data.items);
        setTotal(data.total);
      })
      .catch((err) => !cancelled && setError(err?.message || "读取宽表样本失败"))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [run?.id, run?.status, offset]);

  const headers = useMemo(() => buildHeaders(rows, plan, mode, effectiveDims), [rows, plan, mode, effectiveDims]);
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const page = Math.min(Math.floor(offset / PAGE_SIZE) + 1, totalPages);

  if (!run || run.status !== "completed") return null;

  const toggleDim = (id: string) => setLocalDims((prev) => {
    const current = prev !== undefined ? prev : (configDimensions ?? dimOptions.map((d) => d.id));
    const base = current ?? dimOptions.map((d) => d.id);
    const next = base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
    return next.length === dimOptions.length ? null : next;
  });

  const exportDims = effectiveDims;
  const csvUrl = api.wideTableExportUrl(run.id, { format: "csv", mode, dimensions: exportDims });
  const xlsxUrl = api.wideTableExportUrl(run.id, { format: "xlsx", mode, dimensions: exportDims });

  return (
    <div className="detail-card form-stack">
      <div className="detail-section-title">标注宽表</div>
      <div className="detail-note">
        待评数据逐行 join 各维度评估列（样本 × 评估列）；折叠形态每维度一个 JSON 对象列，展开形态拆为 status / score / reason 等多列。导出按全量样本计算列。
      </div>
      <div className="result-history-filters">
        <div className="segmented">
          <button type="button" className={mode === "folded" ? "active" : ""} onClick={() => setMode("folded")}>折叠 JSON</button>
          <button type="button" className={mode === "expanded" ? "active" : ""} onClick={() => setMode("expanded")}>展开列</button>
        </div>
        <a className="btn btn-outline btn-sm" href={csvUrl} download><Download size={14} /> 导出 CSV</a>
        <a className="btn btn-outline btn-sm" href={xlsxUrl} download><Download size={14} /> 导出 XLSX</a>
      </div>
      {dimOptions.length > 0 && (
        <div className="field">
          <span className="field-label">评估列（维度）{localDims !== undefined ? " · 临时覆盖" : " · 跟随报告配置"}</span>
          <div className="chip-select">
            {dimOptions.map((dim) => (
              <button key={dim.id} type="button" className={`select-chip ${(effectiveDims ?? dimOptions.map((d) => d.id)).includes(dim.id) ? "active" : ""}`} onClick={() => toggleDim(dim.id)}>
                {dim.name}
              </button>
            ))}
            {localDims !== undefined && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLocalDims(undefined)}>跟随报告配置</button>
            )}
          </div>
          <span className="field-hint">默认与报告配置的评估列联动；此处切换仅影响本预览与导出，不修改报告配置。展开形态的列并集按当前页样本计算，翻页可能增列。</span>
        </div>
      )}
      {error && <ErrorBox>{error}</ErrorBox>}
      {loading ? (
        <div className="loading-row"><Spinner size={16} /> 正在读取宽表…</div>
      ) : (
        <>
          <div className="table-scroll tall">
            <table className="data-table">
              <thead><tr>{headers.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={row.sample_id || index}>
                    {headers.map((h) => {
                      if (h.endsWith(".status")) {
                        const status = cellText(row, h, plan, mode);
                        return <td key={h}>{status ? <StatusPill status={status} label={runStatusLabel(status)} /> : "—"}</td>;
                      }
                      return <td key={h}><pre className="result-history-cell">{stringifyValue(cellText(row, h, plan, mode))}</pre></td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="result-history-pagination">
            <button className="btn btn-outline btn-sm" aria-label="宽表上一页" disabled={page <= 1} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={14} /></button>
            <span>{page} / {totalPages} · 共 {total} 行</span>
            <button className="btn btn-outline btn-sm" aria-label="宽表下一页" disabled={page >= totalPages} onClick={() => setOffset(offset + PAGE_SIZE)}><ChevronRight size={14} /></button>
          </div>
        </>
      )}
    </div>
  );
}