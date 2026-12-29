import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Database, RefreshCw, Search, Sprout } from "lucide-react";
import { api } from "../api";
import type { DataAsset, Dataset, DatasetPreview } from "../types";
import { fmtDate, runStatusLabel, stringifyValue } from "../format";
import { ErrorBox, InfoBox, Spinner, StatusPill } from "./ui";

const LIST_PAGE_SIZE = 8;
const PREVIEW_PAGE_SIZE = 20;
const SOURCE_LABELS: Record<string, string> = { upload: "上传表格", http: "HTTP 拉取" };

type AssetPreviewPage = { asset: DataAsset; rows: any[]; total: number; offset: number; limit: number };

export default function SeedBrowser({ datasets, currentDatasetId, onPickSeed, picking, onRefresh }: {
  datasets: Dataset[];
  currentDatasetId?: string | null;
  onPickSeed: (dataset: Dataset) => void;
  picking?: boolean;
  onRefresh: () => Promise<void>;
}) {
  const [tab, setTab] = useState<"assets" | "datasets">("datasets");
  const [assets, setAssets] = useState<DataAsset[]>([]);
  const [assetsLoading, setAssetsLoading] = useState(true);
  const [assetsError, setAssetsError] = useState<string | null>(null);
  const [datasetsRefreshing, setDatasetsRefreshing] = useState(false);
  const [refreshCount, setRefreshCount] = useState(0);
  const [query, setQuery] = useState("");
  const [listPage, setListPage] = useState(1);
  const [focusId, setFocusId] = useState("");

  const [assetPreview, setAssetPreview] = useState<AssetPreviewPage | null>(null);
  const [assetPreviewOffset, setAssetPreviewOffset] = useState(0);
  const [assetPreviewLoading, setAssetPreviewLoading] = useState(false);
  const [assetPreviewError, setAssetPreviewError] = useState<string | null>(null);
  const [datasetPreview, setDatasetPreview] = useState<DatasetPreview | null>(null);
  const [datasetPreviewLoading, setDatasetPreviewLoading] = useState(false);
  const [datasetPreviewError, setDatasetPreviewError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setAssetsLoading(true);
    setAssetsError(null);
    api.assets()
      .then((rows) => !cancelled && setAssets(rows))
      .catch((err) => !cancelled && setAssetsError(err?.message || "加载数据资产失败"))
      .finally(() => !cancelled && setAssetsLoading(false));
    return () => { cancelled = true; };
  }, [refreshCount]);

  const switchTab = (next: "assets" | "datasets") => {
    setTab(next);
    setQuery("");
    setListPage(1);
    setFocusId("");
  };

  const refresh = () => {
    if (tab === "assets") {
      setRefreshCount((v) => v + 1);
      return;
    }
    setDatasetsRefreshing(true);
    void onRefresh().finally(() => setDatasetsRefreshing(false));
  };

  const text = query.trim().toLowerCase();
  const filteredAssets = useMemo(() =>
    assets
      .filter((a) => !text || [a.name, a.id, a.description, a.source_config.filename || ""].some((v) => String(v).toLowerCase().includes(text)))
      .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [assets, text]);
  const filteredDatasets = useMemo(() =>
    datasets
      .filter((d) => !text || [d.name, d.id, d.asset_id || ""].some((v) => String(v).toLowerCase().includes(text)))
      .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [datasets, text]);

  const filtered = tab === "assets" ? filteredAssets : filteredDatasets;
  const totalPages = Math.max(1, Math.ceil(filtered.length / LIST_PAGE_SIZE));
  const page = Math.min(listPage, totalPages);
  const pageItems = useMemo(() => filtered.slice((page - 1) * LIST_PAGE_SIZE, page * LIST_PAGE_SIZE), [filtered, page]);

  const focusedAsset = tab === "assets" ? assets.find((a) => a.id === focusId) || null : null;
  const focusedDataset = tab === "datasets" ? datasets.find((d) => d.id === focusId) || null : null;

  useEffect(() => {
    let cancelled = false;
    setAssetPreview(null);
    setAssetPreviewError(null);
    if (!focusedAsset || focusedAsset.status !== "ready") {
      setAssetPreviewLoading(false);
      return;
    }
    setAssetPreviewLoading(true);
    api.assetPreviewRows(focusedAsset.id, assetPreviewOffset, PREVIEW_PAGE_SIZE)
      .then((data) => !cancelled && setAssetPreview(data))
      .catch((err) => !cancelled && setAssetPreviewError(err?.message || "读取资产预览失败"))
      .finally(() => !cancelled && setAssetPreviewLoading(false));
    return () => { cancelled = true; };
  }, [focusedAsset, assetPreviewOffset, refreshCount]);

  useEffect(() => {
    let cancelled = false;
    setDatasetPreview(null);
    setDatasetPreviewError(null);
    if (!focusedDataset) {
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

  const loading = tab === "assets" ? assetsLoading : datasetsRefreshing;

  return (
    <div className="result-history">
      <div className="result-history-filters">
        <div className="segmented" role="tablist" aria-label="种子历史类型">
          <button type="button" className={tab === "assets" ? "active" : ""} onClick={() => switchTab("assets")}>数据资产</button>
          <button type="button" className={tab === "datasets" ? "active" : ""} onClick={() => switchTab("datasets")}>数据集</button>
        </div>
        <label className="result-history-search">
          <Search size={15} />
          <input className="input" placeholder={tab === "assets" ? "搜索资产名称、ID 或文件名" : "搜索数据集名称、ID 或资产 ID"} value={query} onChange={(e) => { setQuery(e.target.value); setListPage(1); }} />
        </label>
        <button className="btn btn-outline btn-sm" onClick={refresh} disabled={loading}>
          {loading ? <Spinner size={14} /> : <RefreshCw size={14} />} 刷新
        </button>
      </div>
      <div className="detail-note">
        {tab === "assets"
          ? "工作区级种子资产快照，可被多个项目引用；点击条目预览原始记录。"
          : "当前项目的历史数据集；点击条目预览，再点「用作种子」直接选用，不重新导入。"}
      </div>
      {tab === "assets" && assetsError && <ErrorBox>{assetsError}</ErrorBox>}
      {loading && tab === "assets" ? (
        <div className="loading-row"><Spinner size={16} /> 正在加载数据资产…</div>
      ) : !filtered.length ? (
        <div className="empty-card">
          <Database size={20} />
          <div>
            <strong>{(tab === "assets" ? assets.length : datasets.length) ? "没有符合搜索条件的记录" : tab === "assets" ? "工作区还没有数据资产" : "这个项目还没有数据集"}</strong>
            <span>可在下方导入新资产，或清除搜索条件。</span>
          </div>
        </div>
      ) : (
        <div className="result-history-layout">
          <div className="result-history-list">
            <div className="detail-note">共 {filtered.length} 条，按创建时间倒序。</div>
            {tab === "assets" ? (pageItems as DataAsset[]).map((asset) => (
              <button
                className={`result-history-item ${focusId === asset.id ? "active" : ""}`}
                key={asset.id}
                onClick={() => { setFocusId(asset.id); setAssetPreviewOffset(0); }}
              >
                <div className="result-history-item-head"><strong>{asset.name}</strong><StatusPill status={asset.status} label={runStatusLabel(asset.status)} /></div>
                <span>{SOURCE_LABELS[asset.source_type] || asset.source_type} · {asset.row_count} 行 · {fmtDate(asset.created_at)}</span>
                <code>{asset.id}</code>
              </button>
            )) : (pageItems as Dataset[]).map((dataset) => (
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
            {focusedAsset && (
              <>
                <div className="result-history-detail-head">
                  <div><strong>{focusedAsset.name}</strong><code>{focusedAsset.id}</code></div>
                  <StatusPill status={focusedAsset.status} label={runStatusLabel(focusedAsset.status)} />
                </div>
                <dl className="result-history-metadata">
                  <div><dt>来源</dt><dd>{SOURCE_LABELS[focusedAsset.source_type] || focusedAsset.source_type}</dd></div>
                  <div><dt>行数 / 格式</dt><dd>{focusedAsset.row_count} 行 / {focusedAsset.format}</dd></div>
                  <div><dt>字段</dt><dd>{focusedAsset.fields.join("、") || "—"}</dd></div>
                  <div><dt>创建时间</dt><dd>{fmtDate(focusedAsset.created_at)}</dd></div>
                </dl>
                {focusedAsset.status === "failed" ? <ErrorBox>{focusedAsset.error || "资产准备失败"}</ErrorBox> : focusedAsset.status !== "ready" ? <InfoBox>资产仍在准备中，完成后刷新列表即可预览。</InfoBox> : assetPreviewLoading ? (
                  <div className="loading-row"><Spinner size={16} /> 正在读取资产…</div>
                ) : assetPreviewError ? <ErrorBox>{assetPreviewError}</ErrorBox> : assetPreview && (
                  <>
                    <div className="result-history-preview-label">
                      <span className="mini-tag">原始记录</span>
                      <span>共 {assetPreview.total} 行；当前显示 {assetPreview.rows.length ? assetPreview.offset + 1 : 0}–{assetPreview.offset + assetPreview.rows.length} 行</span>
                    </div>
                    <div className="table-scroll result-history-table">
                      <table className="data-table">
                        <thead><tr>{focusedAsset.fields.map((field) => <th scope="col" key={field}>{field}</th>)}</tr></thead>
                        <tbody>{assetPreview.rows.map((row, index) => (
                          <tr key={assetPreview.offset + index}>{focusedAsset.fields.map((field) => {
                            const value = row.record?.[field] ?? row[field];
                            const text = value === null ? "null" : value === undefined ? "—" : value === "" ? '""' : stringifyValue(value);
                            return <td key={field}><pre className="result-history-cell">{text}</pre></td>;
                          })}</tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <div className="result-history-pagination">
                      <button className="btn btn-outline btn-sm" aria-label="上一页预览" disabled={assetPreview.offset === 0} onClick={() => setAssetPreviewOffset(Math.max(0, assetPreview.offset - PREVIEW_PAGE_SIZE))}><ChevronLeft size={14} /> 上一页</button>
                      <span>每页最多 {PREVIEW_PAGE_SIZE} 行</span>
                      <button className="btn btn-outline btn-sm" aria-label="下一页预览" disabled={assetPreview.offset + assetPreview.rows.length >= assetPreview.total} onClick={() => setAssetPreviewOffset(assetPreview.offset + PREVIEW_PAGE_SIZE)}>下一页 <ChevronRight size={14} /></button>
                    </div>
                  </>
                )}
                <InfoBox>资产是工作区级快照，不能直接用作种子；在右栏 业务配置 → 数据资产 中引用为数据集后即可选用。</InfoBox>
              </>
            )}
            {focusedDataset && (
              <>
                <div className="result-history-detail-head">
                  <div><strong>{focusedDataset.name}</strong><code>{focusedDataset.id}</code></div>
                  {currentDatasetId === focusedDataset.id && <span className="mini-tag accent">当前种子</span>}
                </div>
                <dl className="result-history-metadata">
                  <div><dt>行数</dt><dd>{focusedDataset.row_count}</dd></div>
                  <div><dt>参考值策略</dt><dd>{focusedDataset.reference_policy === "optional" ? "允许缺少参考值" : "要求参考值"}</dd></div>
                  <div><dt>来源资产</dt><dd>{focusedDataset.asset_id || "直传（无资产）"}</dd></div>
                  <div><dt>创建时间</dt><dd>{fmtDate(focusedDataset.created_at)}</dd></div>
                </dl>
                {datasetPreviewLoading ? (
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
                    disabled={picking || currentDatasetId === focusedDataset.id}
                    onClick={() => onPickSeed(focusedDataset)}
                  >
                    {picking ? <Spinner size={14} /> : <Sprout size={14} />}
                    {currentDatasetId === focusedDataset.id ? "已是当前种子" : "用作种子"}
                  </button>
                </div>
              </>
            )}
            {!focusedAsset && !focusedDataset && <InfoBox>点击左侧条目查看详情与预览。</InfoBox>}
          </div>
        </div>
      )}
    </div>
  );
}