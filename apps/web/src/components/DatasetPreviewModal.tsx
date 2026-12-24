import { useEffect, useState } from "react";
import { api } from "../api";
import type { DatasetPreview } from "../types";
import { briefValue, fmtDate } from "../format";
import { ErrorBox, Modal, Spinner } from "./ui";

export default function DatasetPreviewModal({ datasetId, onClose }: { datasetId: string; onClose: () => void }) {
  const [data, setData] = useState<DatasetPreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .datasetPreview(datasetId, 30)
      .then((res) => !cancelled && setData(res))
      .catch((err) => !cancelled && setError(err?.message || "加载失败"));
    return () => {
      cancelled = true;
    };
  }, [datasetId]);

  return (
    <Modal
      title={data ? `数据集预览 · ${data.dataset.name}` : "数据集预览"}
      subtitle={
        data
          ? `${data.dataset.row_count} 条样本 · 字段：${data.dataset.fields.join("、")} · 上传于 ${fmtDate(data.dataset.created_at)}（展示前 ${data.rows.length} 条）`
          : undefined
      }
      onClose={onClose}
      size="xl"
    >
      {error && <ErrorBox>{error}</ErrorBox>}
      {!data && !error && (
        <div className="loading-row">
          <Spinner size={18} /> 正在加载预览…
        </div>
      )}
      {data && (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                {data.dataset.fields.map((field) => (
                  <th key={field}>{field}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, index) => (
                <tr key={row.sample_id || index}>
                  {data.dataset.fields.map((field) => {
                    const value = row.record?.[field] ?? (field === "label" ? row.label : undefined);
                    const text = field === "sample_id" ? row.sample_id : briefValue(value, 120);
                    return (
                      <td key={field} title={typeof value === "string" ? value : briefValue(value, 400)}>
                        {text || "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}
