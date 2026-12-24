import { useEffect, useState } from "react";
import { AlertTriangle, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../api";
import type { Project, ProjectDeletionPreview, ProjectDeletionResult } from "../types";
import { fmtDate } from "../format";
import { ErrorBox, Modal, Spinner } from "./ui";

export default function DeleteProjectModal({
  project,
  onClose,
  onDeleted,
}: {
  project: Project;
  onClose: () => void;
  onDeleted: (result: ProjectDeletionResult) => void;
}) {
  const [preview, setPreview] = useState<ProjectDeletionPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmName, setConfirmName] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.projectDeletionPreview(project.id)
      .then((result) => !cancelled && setPreview(result))
      .catch((err) => !cancelled && setError(err?.message || "无法获取删除预览"))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [project.id]);

  const refresh = async () => {
    setLoading(true);
    setConfirmName("");
    setError(null);
    try {
      setPreview(await api.projectDeletionPreview(project.id));
    } catch (err: any) {
      setError(err?.message || "刷新失败");
    } finally {
      setLoading(false);
    }
  };

  const submit = async () => {
    if (!preview || confirmName !== preview.name || !preview.can_delete || loading || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await api.deleteProject(project.id, confirmName, preview.confirmation_token);
      onDeleted(result);
    } catch (err: any) {
      setError(err?.message || "删除失败");
      setConfirmName("");
      setSubmitting(false);
    }
  };

  const labels: Record<string, string> = {
    datasets: "数据集", results: "结果集", runs: "评测运行", reports: "报告",
    sessions: "会话", events: "会话事件", permissions: "审批记录",
  };

  return (
    <Modal title="确认删除项目" subtitle="此操作会永久删除关联数据，不能撤销。" onClose={submitting ? () => {} : onClose} size="md">
      <div className="form-stack">
        <div className="alert-box alert-error">
          <AlertTriangle size={17} />
          <div>
            请确认是否删除项目 <strong>{preview?.name || project.name}</strong>。
            该项目的数据集、预测结果、评测记录、报告、会话和平台管理的本地文件将一并删除。
            其他项目、Agent 配置、外部脚本和外部服务不会被删除。
          </div>
        </div>
        <div className="delete-project-identity">
          <span>项目 ID：<code>{project.id}</code></span>
          <span>创建时间：{fmtDate(project.created_at)}</span>
        </div>
        {loading ? (
          <div className="loading-row"><Spinner size={16} /> 正在检查关联数据与运行状态…</div>
        ) : preview && (
          <>
            <div className="delete-project-counts">
              {Object.entries(preview.counts).map(([key, count]) => (
                <div key={key}><span>{labels[key] || key}</span><strong>{count}</strong></div>
              ))}
            </div>
            {!preview.can_delete && (
              <ErrorBox>
                当前项目有运行中的任务，不能删除。请等待任务结束或先停止 Agent 回合，再刷新预览。
                <ul>{preview.blockers.map((reason) => <li key={reason}>{reason}</li>)}</ul>
              </ErrorBox>
            )}
            <label className="field">
              <span className="field-label">请输入完整项目名称，确认删除</span>
              <input
                className="input"
                aria-label="输入项目名称确认删除"
                value={confirmName}
                onChange={(event) => setConfirmName(event.target.value)}
                disabled={submitting || !preview.can_delete}
                autoComplete="off"
                spellCheck={false}
              />
              <span className="field-hint">需要输入：{preview.name}。名称与 ID 对应上方选中的项目。</span>
            </label>
          </>
        )}
        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="modal-actions spread">
          <button className="btn btn-outline" onClick={() => void refresh()} disabled={submitting || loading}>
            <RefreshCw size={14} /> 刷新预览
          </button>
          <div className="modal-actions-right">
            <button className="btn btn-ghost" onClick={onClose} disabled={submitting}>取消</button>
            <button
              className="btn btn-danger"
              onClick={() => void submit()}
              disabled={submitting || loading || !preview?.can_delete || confirmName !== preview.name}
            >
              {submitting ? <Spinner size={15} /> : <Trash2 size={15} />}
              {submitting ? "正在删除…" : "确认永久删除"}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
