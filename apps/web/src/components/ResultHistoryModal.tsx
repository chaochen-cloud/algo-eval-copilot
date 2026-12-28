import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Database, RefreshCw, Search } from "lucide-react";
import { api } from "../api";
import type { Dataset, Project, ResultSet, ResultSetPreview } from "../types";
import { fmtDate, runStatusLabel, stringifyValue } from "../format";
import { ErrorBox, InfoBox, Modal, Spinner, StatusPill } from "./ui";

const LIST_PAGE_SIZE = 10;
const PREVIEW_PAGE_SIZE = 50;
const PROVIDER_LABELS: Record<string, string> = { upload: "上传文件", command: "本机命令", http: "HTTP 接口", annotation: "标注派生", generation: "Agent 生成" };

export default function ResultHistoryModal({
  project,
  datasets,
  onClose,
}: {
  project: Project;
  datasets: Dataset[];
  onClose: () => void;
}) {
  const [results, setResults] = useState<ResultSet[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [provider, setProvider] = useState("");
  const [listPage, setListPage] = useState(1);
  const [selectedId, setSelectedId] = useState("");
  const [preview, setPreview] = useState<ResultSetPreview | null>(null);
  const [previewOffset, setPreviewOffset] = useState(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [refreshCount, setRefreshCount] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setListError(null);
    api.results({ project_id: project.id })
      .then((rows) => !cancelled && setResults(rows))
      .catch((err) => !cancelled && setListError(err?.message || "加载历史结果集失败"))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [project.id, refreshCount]);

  const datasetNames = useMemo(() => new Map(datasets.map((dataset) => [dataset.id, dataset.name])), [datasets]);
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
  const selected = pageResults.find((result) => result.id === selectedId) || null;

  useEffect(() => {
    if (!pageResults.some((result) => result.id === selectedId)) {
      setSelectedId(pageResults[0]?.id || "");
      setPreviewOffset(0);
    }
  }, [pageResults, selectedId]);

  useEffect(() => {
    let cancelled = false;
    setPreview(null);
    setPreviewError(null);
    if (!selected || selected.status !== "ready") {
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    api.resultPreview(selected.id, previewOffset, PREVIEW_PAGE_SIZE)
      .then((data) => !cancelled && setPreview(data))
      .catch((err) => !cancelled && setPreviewError(err?.message || "读取结果集失败"))
      .finally(() => !cancelled && setPreviewLoading(false));
    return () => { cancelled = true; };
  }, [selected, previewOffset, refreshCount]);

  const resetFilters = () => {
    setQuery("");
    setDatasetId("");
    setProvider("");
    setListPage(1);
  };

  return (
    <Modal title="历史结果集" subtitle={`${project.name} · 查看以前保存的产品输出数据，不触发评测或 Agent 调用。`} onClose={onClose} size="xl">
      <div className="result-history">
        <div className="result-history-filters">
          <label className="result-history-search">
            <Search size={15} />
            <input className="input" placeholder="搜索名称、ID 或文件名" value={query} onChange={(event) => { setQuery(event.target.value); setListPage(1); }} />
          </label>
          <select className="select" aria-label="筛选数据集" value={datasetId} onChange={(event) => { setDatasetId(event.target.value); setListPage(1); }}>
            <option value="">全部数据集</option>
            {datasets.map((dataset) => <option key={dataset.id} value={dataset.id}>{dataset.name}</option>)}
          </select>
          <select className="select" aria-label="筛选结果来源" value={provider} onChange={(event) => { setProvider(event.target.value); setListPage(1); }}>
            <option value="">全部来源</option>
            <option value="upload">上传文件</option>
            <option value="command">本机命令</option>
            <option value="http">HTTP 接口</option>
            <option value="annotation">标注派生</option>
            <option value="generation">Agent 生成</option>
          </select>
          <button className="btn btn-outline" onClick={() => setRefreshCount((value) => value + 1)} disabled={loading}>
            {loading ? <Spinner size={14} /> : <RefreshCw size={14} />} 刷新
          </button>
        </div>
        <div className="detail-note">默认显示全部来源（含标注派生 / Agent 生成）；可按来源或数据集筛选。每次上传/作业产出是独立记录，尚未用于评测的结果也能查看。</div>
        {listError && <ErrorBox>{listError}</ErrorBox>}
        {loading ? (
          <div className="loading-row"><Spinner size={16} /> 正在加载历史结果集…</div>
        ) : listError ? null : !filtered.length ? (
          <div className="empty-card">
            <Database size={20} />
            <div><strong>{results.length ? "没有符合筛选条件的结果集" : "这个项目还没有结果集"}</strong><span>请选择其他筛选条件，或在新建评测的数据与结果步骤中上传产品输出文件。</span></div>
            {!!results.length && <button className="btn btn-outline btn-sm" onClick={resetFilters}>清除筛选</button>}
          </div>
        ) : (
          <div className="result-history-layout">
            <div className="result-history-list">
              <div className="detail-note">共 {filtered.length} 个结果集，按创建时间倒序排列。</div>
              {pageResults.map((result) => (
                <button
                  className={`result-history-item ${selectedId === result.id ? "active" : ""}`}
                  key={result.id}
                  onClick={() => { setSelectedId(result.id); setPreviewOffset(0); }}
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
              {selected && (
                <>
                  <div className="result-history-detail-head">
                    <div><strong>{selected.name}</strong><code>{selected.id}</code></div>
                    <StatusPill status={selected.status} label={runStatusLabel(selected.status)} />
                  </div>
                  <dl className="result-history-metadata">
                    <div><dt>数据集</dt><dd>{preview?.dataset_name || datasetNames.get(selected.dataset_id) || selected.dataset_id}</dd></div>
                    <div><dt>来源</dt><dd>{PROVIDER_LABELS[selected.provider_type] || selected.provider_type}</dd></div>
                    <div><dt>上传文件</dt><dd>{selected.provider_type === "upload" ? selected.provider_config.filename || "—" : "—"}</dd></div>
                    <div><dt>创建时间</dt><dd>{fmtDate(selected.created_at)}</dd></div>
                    <div><dt>匹配 / 缺失 / 多余</dt><dd>{selected.summary.matched ?? "—"} / {selected.summary.missing ?? "—"} / {selected.summary.extra ?? "—"}</dd></div>
                    <div><dt>ID 字段 / 输出字段</dt><dd>{selected.sample_id_field} / {selected.value_field}</dd></div>
                  </dl>
                  {selected.status === "failed" ? <ErrorBox>{selected.error || "结果集准备失败"}</ErrorBox> : selected.status !== "ready" ? <InfoBox>结果集仍在准备中，完成后刷新列表即可预览。</InfoBox> : previewLoading ? (
                    <div className="loading-row"><Spinner size={16} /> 正在读取结果集…</div>
                  ) : previewError ? <ErrorBox>{previewError}</ErrorBox> : preview && (
                    <>
                      <div className="result-history-preview-label">
                        <span className="mini-tag">{preview.view === "original" ? "上传原始记录" : "规范化记录"}</span>
                        <span>共 {preview.total} 行；当前显示 {preview.items.length ? preview.offset + 1 : 0}–{preview.offset + preview.items.length} 行</span>
                      </div>
                      {preview.view === "normalized" && <div className="detail-note">原始文件不可用或来源不是文件上传；这里显示平台保存的样本 ID 与输出值。</div>}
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
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
