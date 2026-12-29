import { useEffect, useState } from "react";
import { api } from "../api";
import type { SampleProcess } from "../types";
import { stringifyValue } from "../format";
import { ErrorBox, Modal, Spinner, StatusPill } from "./ui";

const SAMPLE_STATUS_LABELS: Record<string, string> = {
  succeeded: "成功",
  succeeded_with_errors: "成功（有字段告警）",
  failed: "失败",
  pending: "待处理",
};

export default function ProcessViewer({
  executionId,
  sampleId,
  onClose,
}: {
  executionId: string;
  sampleId: string;
  onClose: () => void;
}) {
  const [process, setProcess] = useState<SampleProcess | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .sampleProcess(executionId, sampleId)
      .then((data) => {
        if (!cancelled) setProcess(data);
      })
      .catch((err: any) => {
        if (!cancelled) setError(err?.message || "加载过程记录失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [executionId, sampleId]);

  const fieldErrors = Object.entries(process?.field_errors || {});

  return (
    <Modal
      title={`样本过程 · ${sampleId}`}
      subtitle="评判提示词、模型原始输出与解析结果"
      onClose={onClose}
      size="lg"
      ariaLabel="样本过程查看器"
      headerExtra={process ? <StatusPill status={process.status === "succeeded" ? "completed" : process.status} label={SAMPLE_STATUS_LABELS[process.status] || process.status} /> : undefined}
    >
      {loading ? (
        <div className="loading-row"><Spinner size={16} /> 正在加载过程记录…</div>
      ) : error ? (
        <ErrorBox>{error}</ErrorBox>
      ) : process ? (
        <div className="form-stack">
          <div className="info-card">
            <div className="info-row">
              <span>耗时</span>
              <strong>{process.duration_ms} ms</strong>
            </div>
            {process.acp_session_id && (
              <div className="info-row">
                <span>ACP 会话</span>
                <code>{process.acp_session_id}</code>
              </div>
            )}
          </div>
          {process.error && <ErrorBox>{process.error}</ErrorBox>}
          {fieldErrors.length > 0 && (
            <div className="alert-box alert-error">
              <div>
                <strong>字段解析告警</strong>
                <ul>
                  {fieldErrors.map(([field, message]) => (
                    <li key={field}><code>{field}</code>：{message}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
          <div className="field">
            <span className="field-label">提示词（Prompt）</span>
            <pre className="process-pre">{process.prompt || "（无提示词记录）"}</pre>
          </div>
          <div className="field">
            <span className="field-label">模型原始输出</span>
            <pre className="process-pre">{process.raw_output || "（无输出）"}</pre>
          </div>
          <div className="field">
            <span className="field-label">解析后的标注字段</span>
            {Object.keys(process.parsed || {}).length === 0 ? (
              <span className="field-hint">无解析结果</span>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr><th>标注列</th><th>值</th></tr>
                  </thead>
                  <tbody>
                    {Object.entries(process.parsed).map(([key, value]) => (
                      <tr key={key}>
                        <td className="strong">{key}</td>
                        <td>{stringifyValue(value, false)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </Modal>
  );
}