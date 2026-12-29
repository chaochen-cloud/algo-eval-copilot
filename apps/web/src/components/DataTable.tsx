import { ChevronLeft, ChevronRight } from "lucide-react";
import { briefValue } from "../format";
import { Spinner } from "./ui";

export interface DataTableProps {
  columns: string[];
  rows: Record<string, any>[];
  total: number;
  offset: number;
  limit: number;
  onOffsetChange: (offset: number) => void;
  loading?: boolean;
  emptyText?: string;
  highlightColumns?: string[];
  onRowClick?: (row: Record<string, any>, index: number) => void;
  tall?: boolean;
}

export default function DataTable({
  columns,
  rows,
  total,
  offset,
  limit,
  onOffsetChange,
  loading = false,
  emptyText = "暂无数据",
  highlightColumns,
  onRowClick,
  tall = false,
}: DataTableProps) {
  const page = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const highlight = new Set(highlightColumns || []);
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(total, offset + rows.length);

  if (loading) {
    return <div className="loading-row"><Spinner size={16} /> 正在加载数据…</div>;
  }

  return (
    <div className="form-stack">
      {rows.length === 0 ? (
        <div className="field-hint standalone">{emptyText}</div>
      ) : (
        <div className={`table-scroll ${tall ? "tall" : ""}`}>
          <table className="data-table">
            <thead>
              <tr>
                {columns.map((col) => (
                  <th key={col} className={highlight.has(col) ? "strong" : ""}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr
                  key={String(row.sample_id ?? offset + index)}
                  className={onRowClick ? "clickable-row" : ""}
                  onClick={onRowClick ? () => onRowClick(row, index) : undefined}
                >
                  {columns.map((col) => (
                    <td key={col} className={highlight.has(col) ? "strong" : ""} title={briefValue(row[col], 600)}>
                      {briefValue(row[col], 160)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="result-history-pagination">
        <button
          className="btn btn-outline btn-sm"
          aria-label="上一页"
          disabled={page <= 1 || loading}
          onClick={() => onOffsetChange(Math.max(0, offset - limit))}
        >
          <ChevronLeft size={14} />
        </button>
        <span className="detail-note">{from}–{to} / {total} 行 · 第 {page} / {totalPages} 页</span>
        <button
          className="btn btn-outline btn-sm"
          aria-label="下一页"
          disabled={page >= totalPages || loading}
          onClick={() => onOffsetChange(offset + limit)}
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}