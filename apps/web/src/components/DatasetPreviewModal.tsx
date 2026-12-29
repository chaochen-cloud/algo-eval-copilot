import { useEffect, useState } from "react";
import { api } from "../api";
import type { DatasetPreview } from "../types";
import { briefValue, fmtDate } from "../format";
import { ErrorBox, InfoBox, Modal, Spinner } from "./ui";

function PreviewTable({ data }: { data: DatasetPreview }) {
  const { dataset, rows } = data;
  const optional = dataset.reference_policy === "optional";
  const fields = optional && !dataset.fields.includes(dataset.label_field)
    ? [...dataset.fields, dataset.label_field]
    : dataset.fields;
  return (
    <table className="data-table">
      <thead><tr>{fields.map((field) => <th key={field} scope="col">{field}</th>)}</tr></thead>
      <tbody>
        {rows.map((row, index) => (
          <tr key={row.sample_id || index}>
            {fields.map((field) => {
              const isLabel = field === dataset.label_field;
              const value = isLabel ? row.label : field === dataset.sample_id_field ? row.sample_id : row.record?.[field];
              const missing = isLabel && optional && (value == null || (dataset.format === "csv" && value === ""));
              return <td key={field} title={missing ? undefined : briefValue(value, 400)}>{missing ? <span className="muted">无参考值</span> : briefValue(value, 120) || "—"}</td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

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
      ariaLabel="数据集预览"
      size="xl"
    >
      {error && <ErrorBox>{error}</ErrorBox>}
      {!data && !error && (
        <div className="loading-row">
          <Spinner size={18} /> 正在加载预览…
        </div>
      )}
      {data && (
        <div className="detail-stack tight">
          <InfoBox>{data.dataset.reference_policy === "optional"
            ? "允许缺少参考值。无参考值的样本显示为「无参考值」；此数据集须使用评判作业生成宽表快照。"
            : "此数据集要求每条样本提供参考值。"}</InfoBox>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="数据集样本">
            <PreviewTable data={data} />
          </div>
        </div>
      )}
    </Modal>
  );
}
