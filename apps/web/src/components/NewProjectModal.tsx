import { useState } from "react";
import { FolderPlus } from "lucide-react";
import { api } from "../api";
import type { Project, TaskType } from "../types";
import { TASK_DATASET_HINT, TASK_DESCRIPTIONS, TASK_LABELS } from "../format";
import { ErrorBox, Field, Modal, Spinner } from "./ui";

export default function NewProjectModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (project: Project) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [taskType, setTaskType] = useState<TaskType>("classification");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!name.trim()) {
      setError("请填写项目名称");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const project = await api.createProject({
        name: name.trim(),
        description: description.trim(),
        task_type: taskType,
        metric_specs: [],
        slice_fields: [],
      });
      onCreated(project);
    } catch (err: any) {
      setError(err?.message || "创建项目失败");
      setSubmitting(false);
    }
  };

  return (
    <Modal title="新建评测项目" subtitle="项目代表一类算法评测任务，后续数据集、运行与报告都归属到项目。" onClose={onClose} size="sm">
      <div className="form-stack">
        <Field label="项目名称" required>
          <input
            className="input"
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="例如：搜索排序离线评测"
            disabled={submitting}
            onKeyDown={(e) => e.key === "Enter" && !submitting && void submit()}
          />
        </Field>
        <Field label="描述（可选）">
          <textarea
            className="textarea"
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="被测算法、目标与范围说明"
            disabled={submitting}
          />
        </Field>
        <Field label="任务类型" hint={`${TASK_DESCRIPTIONS[taskType]}。${TASK_DATASET_HINT[taskType]}`}>
          <select className="select" value={taskType} onChange={(e) => setTaskType(e.target.value as TaskType)} disabled={submitting}>
            {(Object.keys(TASK_LABELS) as TaskType[]).map((t) => (
              <option key={t} value={t}>
                {TASK_LABELS[t]} · {TASK_DESCRIPTIONS[t]}
              </option>
            ))}
          </select>
        </Field>
        <div className="field-hint">创建后会按任务类型初始化默认指标，可在右侧「业务配置」中继续调整指标参数与分桶字段。</div>
        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={submitting}>
            {submitting ? <Spinner size={15} /> : <FolderPlus size={15} />}
            {submitting ? "正在创建…" : "创建项目"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
