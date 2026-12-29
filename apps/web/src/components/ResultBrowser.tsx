import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Database, Pencil, RefreshCw, Search } from "lucide-react";
import { api } from "../api";
import type { Dataset, Project, ResultSet, ResultSetPreview } from "../types";
import { fmtDate, runStatusLabel, stringifyValue } from "../format";
import { ErrorBox, InfoBox, Spinner, StatusPill } from "./ui";

const LIST_PAGE_SIZE = 8;
const PREVIEW_PAGE_SIZE = 20;
const PROVIDER_LABELS: Record<string, string> = { upload: "上传文件", command: "本机命令", http: "HTTP 接口", annotation: "标注派生", generation: "Agent 生成" };

export default function ResultBrowser({ project, datasets, currentDatasetId, initialSelectedId, onSelect, disabled }: {
  project: Project;
  datasets: Dataset[];
  currentDatasetId?: string | null;
  initialSelectedId?: string | null;
  onSelect: (rs: ResultSet) => void;
  disabled?: boolean;
}) {
  const [results, setResults] = useState<ResultSet[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [datasetId, setDatasetId] = useState(currentDatasetId || "");
  const [provider, setProvider] = useState("");
  const [listPage, setListPage] = useState(1);
  const [focusId, setFocusId] = useState(initialSelectedId || "");
  const [preview, setPreview] = useState<ResultSetPreview | null>(null);
  const [previewOffset, setPreviewOffset] = useState(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [refreshCount, setRefreshCount] = useState(0);
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [renameBusy, setRenameBusy] = useState(false);
  const [renameError, setRenameError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setListError(null);
    api.results({ project_id: project.id })
      .then((rows) => !cancelled && setResults(rows))
      .catch((err) => !cancelled && setListError(err?.message || "加载结果集失败"))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [project.id, refreshCount]);

  const datasetNames = useMemo(() => new Map(datasets.map((d) => [d.id, d.name])), [datasets]);
  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase();
    return results.filter((result) =>
      (!datasetId || result.dataset_id === datasetId) &&
      (!provider || result.provider_type === provider) &&
      (!text || [result.name, result.id, result.provider_config.filename || "", datasetNames.get(result.dataset_id) || ""]
        .some((value) => String(value).toLowerCase().includes(text))),
    );
  }, [results, datasetId, provider, query, datasetNames]);
  const totalPages = Math.max(1, Math.ceil(filtered.length / LIST_PAGE_SIZE));
  const page = Math.min(listPage, totalPages);
  const pageResults = useMemo(() => filtered.slice((page - 1) * LIST_PAGE_SIZE, page * LIST_PAGE_SIZE), [filtered, page]);
  const focused = results.find((r) => r.id === focusId) || null;

  const saveRename = async () => {
    if (!focused) return;
    const name = renameValue.trim();
    if (!name) { setRenameError("名称不能为空"); return; }
    setRenameBusy(true);
    setRenameError(null);
    try {
      await api.updateResult(focused.id, { name });
      setRenaming(false);
      setRefreshCount((v) => v + 1);
    } catch (err: any) {
      setRenameError(err?.message || "重命名失败");
    } finally {
      setRenameBusy(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    setRenaming(false);
    setRenameError(null);
    setPreview(null);
    setPreviewError(null);
    if (!focused || focused.status !== "ready") {
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    api.resultPreview(focused.id, previewOffset, PREVIEW_PAGE_SIZE)
      .then((data) => !cancelled && setPreview(data))
      .catch((err) => !cancelled && setPreviewError(err?.message || "读取结果集失败"))
      .finally(() => !cancelled && setPreviewLoading(false));
    return () => { cancelled = true; };
  }, [focused, previewOffset, refreshCount]);

  return (
    <div className="result-history">
      <div className="result-history-filters">
        <label className="result-history-search">
          <Search size={15} />
          <input className="input" placeholder="搜索名称、ID 或文件名" value={query} onChange={(e) => { setQuery(e.target.value); setListPage(1); }} />
        </label>
        <select className="select" aria-label="筛选数据集" value={datasetId} onChange={(e) => { setDatasetId(e.target.value); setListPage(1); }}>
          <option value="">全部数据集</option>
          {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
        <select className="select" aria-label="筛选结果来源" value={provider} onChange={(e) => { setProvider(e.target.value); setListPage(1); }}>
          <option value="">全部来源</option>
          <option value="upload">上传文件</option>
          <option value="command">本机命令</option>
          <option value="http">HTTP 接口</option>
          <option value="annotation">标注派生</option>
          <option value="generation">Agent 生成</option>
        </select>
        <button className="btn btn-outline btn-sm" onClick={() => setRefreshCount((v) => v + 1)} disabled={loading}>
          {loading ? <Spinner size={14} /> : <RefreshCw size={14} />} 刷新
        </button>
      </div>
      <div className="detail-note">含 failed / pending 记录；仅 ready 结果集可用作待评数据。点击条目预览，再点「用作待评结果」。</div>
      {listError && <ErrorBox>{listError}</ErrorBox>}
      {loading ? (
        <div className="loading-row"><Spinner size={16} /> 正在加载结果集…</div>
      ) : !filtered.length ? (
        <div className="empty-card">
          <Database size={20} />
          <div><strong>{results.length ? "没有符合筛选条件的结果集" : "这个项目还没有结果集"}</strong><span>可切换其他获取方式产出结果，或清除筛选条件。</span></div>
        </div>
      ) : (
        <div className="result-history-layout">
          <div className="result-history-list">
            <div className="detail-note">共 {filtered.length} 个结果集，按创建时间倒序。</div>
            {pageResults.map((result) => (
              <button
                className={`result-history-item ${focusId === result.id ? "active" : ""}`}
                key={result.id}
                onClick={() => { setFocusId(result.id); setPreviewOffset(0); }}
              >
                <div className="result-history-item-head"><strong>{result.name}</strong><StatusPill status={result.status} label={runStatusLabel(result.status)} /></div>
                <span>{datasetNames.get(result.dataset_id) || result.dataset_id}</span>
                <span>{PROVIDER_LABELS[result.provider_type] || result.provider_type} · {result.row_count} 行 · {fmtDate(result.created_at)}</span>
                <code>{result.id}</code>
              </button>
            ))}
            <div className="result-history-pagination">
              <button className="btn btn-outline btn-sm" aria-label="上一页结果集" disabled={page <= 1} onClick={() => setListPage(page - 1)}><ChevronLeft size={14} /></button>
              <span>{page} / {totalPages}</span>
              <button className="btn btn-outline btn-sm" aria-label="下一页结果集" disabled={page >= totalPages} onClick={() => setListPage(page + 1)}><ChevronRight size={14} /></button>
            </div>
          </div>
          <div className="result-history-detail">
            {focused ? (
              <>
                <div className="result-history-detail-head">
                  <div><strong>{focused.name}</strong><code>{focused.id}</code></div>
                  <div className="report-toolbar-actions">
                    <StatusPill status={focused.status} label={runStatusLabel(focused.status)} />
                    {!renaming && (
                      <button className="btn btn-outline btn-sm" onClick={() => { setRenaming(true); setRenameValue(focused.name); setRenameError(null); }}>
                        <Pencil size={13} /> 重命名
                      </button>
                    )}
                  </div>
                </div>
                {renaming && (
                  <div className="form-stack">
                    <div className="result-history-filters">
                      <input
                        className="input"
                        aria-label="结果集名称"
                        value={renameValue}
                        maxLength={200}
                        disabled={renameBusy}
                        onChange={(e) => setRenameValue(e.target.value)}
                        onKeyDown={(e) => { if (e.key === "Enter") void saveRename(); if (e.key === "Escape") setRenaming(false); }}
                      />
                      <button className="btn btn-primary btn-sm" disabled={renameBusy} onClick={() => void saveRename()}>
                        {renameBusy ? <Spinner size={14} /> : null} 保存
                      </button>
                      <button className="btn btn-outline btn-sm" disabled={renameBusy} onClick={() => setRenaming(false)}>取消</button>
                    </div>
                    {renameError && <ErrorBox>{renameError}</ErrorBox>}
                  </div>
                )}
                <dl className="result-history-metadata">
                  <div><dt>数据集</dt><dd>{preview?.dataset_name || datasetNames.get(focused.dataset_id) || focused.dataset_id}</dd></div>
                  <div><dt>来源</dt><dd>{PROVIDER_LABELS[focused.provider_type] || focused.provider_type}</dd></div>
                  <div><dt>匹配 / 缺失 / 多余</dt><dd>{focused.summary.matched ?? "—"} / {focused.summary.missing ?? "—"} / {focused.summary.extra ?? "—"}</dd></div>
                  <div><dt>ID 字段 / 输出字段</dt><dd>{focused.sample_id_field} / {focused.value_field}</dd></div>
                </dl>
                {focused.status === "failed" ? <ErrorBox>{focused.error || "结果集准备失败"}</ErrorBox> : focused.status !== "ready" ? <InfoBox>结果集仍在准备中，完成后刷新列表即可预览与选用。</InfoBox> : previewLoading ? (
                  <div className="loading-row"><Spinner size={16} /> 正在读取结果集…</div>
                ) : previewError ? <ErrorBox>{previewError}</ErrorBox> : preview && (
                  <>
                    <div className="result-history-preview-label">
                      <span className="mini-tag">{preview.view === "original" ? "上传原始记录" : "规范化记录"}</span>
                      <span>共 {preview.total} 行；当前显示 {preview.items.length ? preview.offset + 1 : 0}–{preview.offset + preview.items.length} 行</span>
                    </div>
                    <div className="table-scroll result-history-table">
                      <table className="data-table">
                        <thead><tr>{preview.fields.map((field) => <th scope="col" key={field}>{preview.view === "normalized" && field === "value" ? "产品输出" : field}</th>)}</tr></thead>
                        <tbody>{preview.items.map((row, index) => (
                          <tr key={preview.offset + index}>{preview.fields.map((field) => {
                            const value = Object.hasOwn(row, field) ? row[field] : undefined;
                            const text = value === null ? "null" : value === undefined ? "—" : value === "" ? '""' : stringifyValue(value);
                            return <td key={field}><pre className="result-history-cell">{text}</pre></td>;
                          })}</tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <div className="result-history-pagination">
                      <button className="btn btn-outline btn-sm" aria-label="上一页预览" disabled={preview.offset === 0} onClick={() => setPreviewOffset(Math.max(0, preview.offset - PREVIEW_PAGE_SIZE))}><ChevronLeft size={14} /> 上一页</button>
                      <span>每页最多 {PREVIEW_PAGE_SIZE} 行</span>
                      <button className="btn btn-outline btn-sm" aria-label="下一页预览" disabled={preview.offset + preview.items.length >= preview.total} onClick={() => setPreviewOffset(preview.offset + PREVIEW_PAGE_SIZE)}>下一页 <ChevronRight size={14} /></button>
                    </div>
                  </>
                )}
                <div className="modal-actions">
                  <button className="btn btn-primary btn-sm" disabled={disabled || focused.status !== "ready"} onClick={() => onSelect(focused)}>用作待评结果</button>
                </div>
              </>
            ) : <InfoBox>点击左侧条目查看详情与预览。</InfoBox>}
          </div>
        </div>
      )}
    </div>
  );
}