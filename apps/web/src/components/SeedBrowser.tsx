import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Database, Pencil, RefreshCw, Search, Sprout } from "lucide-react";
import { api } from "../api";
import type { Dataset, DatasetPreview } from "../types";
import { fmtDate, stringifyValue } from "../format";
import { ErrorBox, InfoBox, Spinner } from "./ui";

const LIST_PAGE_SIZE = 8;
const PREVIEW_PAGE_SIZE = 20;

export default function SeedBrowser({ datasets, currentDatasetId, onPickSeed, picking, onRefresh }: {
  datasets: Dataset[];
  currentDatasetId?: string | null;
  onPickSeed: (dataset: Dataset) => void;
  picking?: boolean;
  onRefresh: () => Promise<void>;
}) {
  const [datasetsRefreshing, setDatasetsRefreshing] = useState(false);
  const [query, setQuery] = useState("");
  const [listPage, setListPage] = useState(1);
  const [focusId, setFocusId] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [renameBusy, setRenameBusy] = useState(false);
  const [renameError, setRenameError] = useState<string | null>(null);

  const [datasetPreview, setDatasetPreview] = useState<DatasetPreview | null>(null);
  const [datasetPreviewLoading, setDatasetPreviewLoading] = useState(false);
  const [datasetPreviewError, setDatasetPreviewError] = useState<string | null>(null);

  const refresh = () => {
    setDatasetsRefreshing(true);
    void onRefresh().finally(() => setDatasetsRefreshing(false));
  };

  const text = query.trim().toLowerCase();
  const filtered = useMemo(() =>
    datasets
      .filter((d) => !text || [d.name, d.id].some((v) => String(v).toLowerCase().includes(text)))
      .sort((a, b) => Number(b.id === currentDatasetId) - Number(a.id === currentDatasetId) || b.created_at.localeCompare(a.created_at)),
    [datasets, text, currentDatasetId]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / LIST_PAGE_SIZE));
  const page = Math.min(listPage, totalPages);
  const pageItems = useMemo(() => filtered.slice((page - 1) * LIST_PAGE_SIZE, page * LIST_PAGE_SIZE), [filtered, page]);

  const focusedDataset = datasets.find((d) => d.id === focusId) || null;

  const saveRename = async () => {
    if (!focusedDataset) return;
    const name = renameValue.trim();
    if (!name) { setRenameError("名称不能为空"); return; }
    setRenameBusy(true);
    setRenameError(null);
    try {
      await api.updateDataset(focusedDataset.id, { name });
      setRenaming(false);
      await onRefresh();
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
    setDatasetPreview(null);
    setDatasetPreviewError(null);
    if (!focusedDataset || (focusedDataset.status && focusedDataset.status !== "ready")) {
      setDatasetPreviewLoading(false);
      return;
    }
    setDatasetPreviewLoading(true);
    api.datasetPreview(focusedDataset.id, PREVIEW_PAGE_SIZE)
      .then((data) => !cancelled && setDatasetPreview(data))
      .catch((err) => !cancelled && setDatasetPreviewError(err?.message || "读取数据集预览失败"))
      .finally(() => !cancelled && setDatasetPreviewLoading(false));
    return () => { cancelled = true; };
  }, [focusedDataset]);

  return (
    <div className="result-history">
      <div className="result-history-filters">
        <label className="result-history-search">
          <Search size={15} />
          <input className="input" placeholder="搜索数据集名称或 ID" value={query} onChange={(e) => { setQuery(e.target.value); setListPage(1); }} />
        </label>
        <button className="btn btn-outline btn-sm" onClick={refresh} disabled={datasetsRefreshing}>
          {datasetsRefreshing ? <Spinner size={14} /> : <RefreshCw size={14} />} 刷新
        </button>
      </div>
      <div className="detail-note">
        当前项目的历史数据集；点击条目预览，再点「用作种子」直接选用，不重新导入。
      </div>
      {!filtered.length ? (
        <div className="empty-card">
          <Database size={20} />
          <div>
            <strong>{datasets.length ? "没有符合搜索条件的记录" : "这个项目还没有数据集"}</strong>
            <span>可在「导入种子」tab 导入数据集，或清除搜索条件。</span>
          </div>
        </div>
      ) : (
        <div className="result-history-layout">
          <div className="result-history-list">
            <div className="detail-note">共 {filtered.length} 条，当前种子置顶，其余按创建时间倒序。</div>
            {pageItems.map((dataset) => (
              <button
                className={`result-history-item ${focusId === dataset.id ? "active" : ""}`}
                key={dataset.id}
                onClick={() => setFocusId(dataset.id)}
              >
                <div className="result-history-item-head">
                  <strong>{dataset.name}</strong>
                  {currentDatasetId === dataset.id && <span className="mini-tag accent">当前种子</span>}
                </div>
                <span>{dataset.row_count} 行 · {dataset.reference_policy === "optional" ? "允许缺少参考值" : "要求参考值"} · {fmtDate(dataset.created_at)}</span>
                <code>{dataset.id}</code>
              </button>
            ))}
            <div className="result-history-pagination">
              <button className="btn btn-outline btn-sm" aria-label="上一页列表" disabled={page <= 1} onClick={() => setListPage(page - 1)}><ChevronLeft size={14} /></button>
              <span>{page} / {totalPages}</span>
              <button className="btn btn-outline btn-sm" aria-label="下一页列表" disabled={page >= totalPages} onClick={() => setListPage(page + 1)}><ChevronRight size={14} /></button>
            </div>
          </div>
          <div className="result-history-detail">
            {focusedDataset ? (
              <>
                <div className="result-history-detail-head">
                  <div><strong>{focusedDataset.name}</strong><code>{focusedDataset.id}</code></div>
                  <div className="report-toolbar-actions">
                    {currentDatasetId === focusedDataset.id && <span className="mini-tag accent">当前种子</span>}
                    {!renaming && (
                      <button className="btn btn-outline btn-sm" onClick={() => { setRenaming(true); setRenameValue(focusedDataset.name); setRenameError(null); }}>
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
                        aria-label="数据集名称"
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
                  <div><dt>行数</dt><dd>{focusedDataset.row_count}</dd></div>
                  <div><dt>参考值策略</dt><dd>{focusedDataset.reference_policy === "optional" ? "允许缺少参考值" : "要求参考值"}</dd></div>
                  <div><dt>创建时间</dt><dd>{fmtDate(focusedDataset.created_at)}</dd></div>
                </dl>
                {focusedDataset.status === "failed" ? <ErrorBox>{focusedDataset.error || "数据集导入失败"}</ErrorBox> : focusedDataset.status && focusedDataset.status !== "ready" ? (
                  <InfoBox>数据集仍在导入中，完成后刷新列表即可预览。</InfoBox>
                ) : datasetPreviewLoading ? (
                  <div className="loading-row"><Spinner size={16} /> 正在读取数据集…</div>
                ) : datasetPreviewError ? <ErrorBox>{datasetPreviewError}</ErrorBox> : datasetPreview && (
                  <>
                    <div className="result-history-preview-label">
                      <span className="mini-tag">样本预览</span>
                      <span>共 {datasetPreview.dataset.row_count} 行；展示前 {datasetPreview.rows.length} 行</span>
                    </div>
                    <div className="table-scroll result-history-table">
                      <table className="data-table">
                        <thead><tr>{datasetPreview.dataset.fields.map((field) => <th scope="col" key={field}>{field}</th>)}</tr></thead>
                        <tbody>{datasetPreview.rows.map((row, index) => (
                          <tr key={row.sample_id || index}>{datasetPreview.dataset.fields.map((field) => {
                            const value = field === datasetPreview.dataset.label_field ? row.label
                              : field === datasetPreview.dataset.sample_id_field ? row.sample_id
                              : row.record?.[field];
                            const text = value === null ? "null" : value === undefined ? "—" : value === "" ? '""' : stringifyValue(value);
                            return <td key={field}><pre className="result-history-cell">{text}</pre></td>;
                          })}</tr>
                        ))}</tbody>
                      </table>
                    </div>
                  </>
                )}
                <div className="modal-actions">
                  <button
                    className="btn btn-primary btn-sm"
                    disabled={picking || currentDatasetId === focusedDataset.id || (focusedDataset.status != null && focusedDataset.status !== "ready")}
                    onClick={() => onPickSeed(focusedDataset)}
                  >
                    {picking ? <Spinner size={14} /> : <Sprout size={14} />}
                    {currentDatasetId === focusedDataset.id ? "已是当前种子" : "用作种子"}
                  </button>
                </div>
              </>
            ) : <InfoBox>点击左侧条目查看详情与预览。</InfoBox>}
          </div>
        </div>
      )}
    </div>
  );
}