import { useCallback, useEffect, useRef, useState } from "react";
import { Database, Globe, RefreshCw, Table2, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import type { EvalTable, EvalTableRows, Project } from "../types";
import { fmtShortDate } from "../format";
import DataTable from "./DataTable";
import { ErrorBox, Field, InfoBox, Spinner, StatusPill } from "./ui";

const PAGE_SIZE = 20;

const TABLE_STATUS_LABELS: Record<string, string> = {
  pending: "准备中",
  ready: "就绪",
  failed: "失败",
};

export default function EvalTablePanel({
  project,
  tables,
  selectedTableId,
  onSelect,
  onCreated,
  onUpdated,
  onDeleted,
  onToast,
}: {
  project: Project;
  tables: EvalTable[];
  selectedTableId: string | null;
  onSelect: (table: EvalTable) => void;
  onCreated: (table: EvalTable) => void;
  onUpdated: (table: EvalTable) => void;
  onDeleted: (id: string) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const [sourceTab, setSourceTab] = useState<"upload" | "http">("upload");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sampleIdField, setSampleIdField] = useState("sample_id");
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [method, setMethod] = useState<"GET" | "POST">("GET");
  const [headersText, setHeadersText] = useState("{}");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const selected = tables.find((t) => t.id === selectedTableId) || null;
  const [rows, setRows] = useState<EvalTableRows | null>(null);
  const [rowsLoading, setRowsLoading] = useState(false);
  const [rowsError, setRowsError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadRows = useCallback(async (tableId: string, nextOffset: number) => {
    setRowsLoading(true);
    setRowsError(null);
    try {
      const data = await api.evalTableRows(tableId, nextOffset, PAGE_SIZE);
      setRows(data);
    } catch (err: any) {
      setRowsError(err?.message || "读取数据失败");
      setRows(null);
    } finally {
      setRowsLoading(false);
    }
  }, []);

  useEffect(() => {
    setOffset(0);
    setRows(null);
    setRowsError(null);
    if (selected && selected.status === "ready") void loadRows(selected.id, 0);
  }, [selected?.id, selected?.status, loadRows]);

  // HTTP 来源异步物化：pending 时轮询状态
  useEffect(() => {
    if (!selected || selected.status !== "pending") return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      api
        .evalTable(selected.id)
        .then((table) => {
          if (!cancelled) onUpdated(table);
        })
        .catch(() => undefined);
    }, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selected?.id, selected?.status, onUpdated]);

  const changeOffset = (next: number) => {
    if (!selected) return;
    setOffset(next);
    void loadRows(selected.id, next);
  };

  const submit = async () => {
    setFormError(null);
    if (!name.trim()) {
      setFormError("请填写评测表名称");
      return;
    }
    const form = new FormData();
    form.append("name", name.trim());
    form.append("description", description.trim());
    form.append("sample_id_field", sampleIdField.trim() || "sample_id");
    if (sourceTab === "upload") {
      if (!file) {
        setFormError("请选择 csv / xlsx / json / jsonl 文件");
        return;
      }
      form.append("source_type", "upload");
      form.append("file", file);
    } else {
      if (!url.trim()) {
        setFormError("请填写 HTTP 地址");
        return;
      }
      let headers: Record<string, string>;
      try {
        const parsed = JSON.parse(headersText || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error();
        headers = Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, String(v)]));
      } catch {
        setFormError("请求头必须是 JSON 对象，例如 {\"Authorization\": \"Bearer …\"}");
        return;
      }
      form.append("source_type", "http");
      form.append("source_config", JSON.stringify({ url: url.trim(), method, headers }));
    }
    setSubmitting(true);
    try {
      const table = await api.createEvalTable(project.id, form);
      onCreated(table);
      setName("");
      setDescription("");
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      onToast("success", `评测表「${table.name}」已创建${table.status === "pending" ? "，正在拉取数据…" : ""}`);
    } catch (err: any) {
      setFormError(err?.message || "创建评测表失败");
    } finally {
      setSubmitting(false);
    }
  };

  const removeTable = async (table: EvalTable) => {
    if (!window.confirm(`删除评测表「${table.name}」（${table.row_count} 行）？删除后不可恢复；若已被执行引用将无法删除。`)) return;
    setDeletingId(table.id);
    try {
      await api.deleteEvalTable(table.id);
      onDeleted(table.id);
      onToast("success", `评测表「${table.name}」已删除`);
    } catch (err: any) {
      onToast("error", `删除失败：${err?.message || err}`);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="form-stack">
      <section className="detail-card form-stack">
        <div className="detail-section-title">已有评测表 · {tables.length}</div>
        <div className="detail-note">评测表是已含待评内容的二维表（csv / xlsx / json / jsonl），上传或 HTTP 拉取后即可预览。</div>
        {tables.length === 0 ? (
          <div className="empty-card">
            <Database size={20} />
            <div>
              <strong>还没有评测表</strong>
              <span>在下方上传原始表格，或通过 HTTP 拉取。</span>
            </div>
          </div>
        ) : (
          <div className="list-cards list-scroll-cap">
            {tables.map((table) => (
              <div key={table.id} className={`list-card ${table.id === selectedTableId ? "active" : ""}`}>
                <button className="list-card-main" onClick={() => onSelect(table)}>
                  <div className="list-card-icon">
                    <Table2 size={16} />
                  </div>
                  <div className="list-card-body">
                    <div className="list-card-title">{table.name}</div>
                    <div className="list-card-sub">
                      {table.row_count} 行 · {table.columns.length} 列 · {table.source_type === "http" ? "HTTP" : "上传"} · {fmtShortDate(table.created_at)}
                    </div>
                  </div>
                  <StatusPill status={table.status} label={TABLE_STATUS_LABELS[table.status] || table.status} pulse={table.status === "pending"} />
                </button>
                <button
                  className="mini-btn"
                  title="删除评测表"
                  disabled={deletingId === table.id}
                  onClick={() => void removeTable(table)}
                >
                  {deletingId === table.id ? <Spinner size={13} /> : <Trash2 size={14} />}
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {selected && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">数据预览 · {selected.name}</div>
          {selected.status === "failed" && <ErrorBox>数据准备失败：{selected.error || "未知错误"}</ErrorBox>}
          {selected.status === "pending" && (
            <div className="loading-row"><Spinner size={16} /> 正在拉取并解析数据，就绪后自动展示…</div>
          )}
          {selected.status === "ready" && (
            <>
              {rowsError && <ErrorBox>{rowsError}</ErrorBox>}
              <DataTable
                columns={(rows?.columns || selected.columns).map((c) => c.key)}
                rows={rows?.items || []}
                total={rows?.total ?? selected.row_count}
                offset={offset}
                limit={PAGE_SIZE}
                onOffsetChange={changeOffset}
                loading={rowsLoading}
                tall
              />
            </>
          )}
        </section>
      )}

      <section className="detail-card detail-card-primary form-stack">
        <div className="detail-section-title">新建评测表</div>
        <div className="segmented" role="tablist" aria-label="数据来源">
          <button type="button" role="tab" aria-selected={sourceTab === "upload"} className={sourceTab === "upload" ? "active" : ""} onClick={() => setSourceTab("upload")}>
            <Upload size={13} /> 上传表格
          </button>
          <button type="button" role="tab" aria-selected={sourceTab === "http"} className={sourceTab === "http" ? "active" : ""} onClick={() => setSourceTab("http")}>
            <Globe size={13} /> HTTP 拉取
          </button>
        </div>
        <div className="form-grid two">
          <Field label="名称" required>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：RFQ 询盘待评数据" disabled={submitting} />
          </Field>
          <Field label="样本 ID 列" hint="表中唯一标识每行的列名；不存在时会按行号生成。">
            <input className="input" value={sampleIdField} onChange={(e) => setSampleIdField(e.target.value)} disabled={submitting} />
          </Field>
        </div>
        <Field label="描述（可选）">
          <textarea className="textarea" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} disabled={submitting} />
        </Field>
        {sourceTab === "upload" ? (
          <Field label="数据文件" required hint="支持 .csv / .xlsx / .json / .jsonl，首行为列名（json/jsonl 为对象数组）。">
            <input
              ref={fileInputRef}
              className="input"
              type="file"
              accept=".csv,.xlsx,.json,.jsonl"
              disabled={submitting}
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </Field>
        ) : (
          <>
            <Field label="HTTP 地址" required hint="返回 csv / xlsx / json / jsonl 内容，按扩展名或内容自动识别格式。">
              <input className="input" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com/data.jsonl" disabled={submitting} />
            </Field>
            <Field label="请求方法">
              <select className="select" value={method} onChange={(e) => setMethod(e.target.value as "GET" | "POST")} disabled={submitting}>
                <option value="GET">GET</option>
                <option value="POST">POST</option>
              </select>
            </Field>
            <Field label="请求头（JSON 对象，可选）">
              <textarea className="textarea mono-input" rows={2} value={headersText} onChange={(e) => setHeadersText(e.target.value)} spellCheck={false} disabled={submitting} />
            </Field>
            <InfoBox>HTTP 拉取为异步任务：创建后状态为「准备中」，就绪后自动展示预览。</InfoBox>
          </>
        )}
        {formError && <ErrorBox>{formError}</ErrorBox>}
        <div className="form-actions sticky">
          <button className="btn btn-primary" onClick={() => void submit()} disabled={submitting}>
            {submitting ? <Spinner size={14} /> : sourceTab === "upload" ? <Upload size={14} /> : <RefreshCw size={14} />}
            {submitting ? "正在创建…" : "创建评测表"}
          </button>
        </div>
      </section>
    </div>
  );
}