import { useState } from "react";
import { FolderPlus } from "lucide-react";
import { api } from "../api";
import type { Project } from "../types";
import { ErrorBox, Field, Spinner } from "./ui";

export default function ProjectCreateForm({ onCreated, onCancel }: {
  onCreated: (project: Project) => void;
  onCancel?: () => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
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
      });
      onCreated(project);
    } catch (err: any) {
      setError(err?.message || "创建项目失败");
      setSubmitting(false);
    }
  };

  return (
    <div className="form-stack">
      <Field label="项目名称" required>
        <input
          className="input"
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="例如：RFQ 结构化质量评测"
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
      <div className="field-hint">创建后进入五阶段评测流程：① 评测数据 → ② 评测配置 → ③ 评测执行 → ④ 评测抽检（可选）→ ⑤ 评测报告。</div>
      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="modal-actions">
        {onCancel && (
          <button className="btn btn-ghost btn-sm" onClick={onCancel} disabled={submitting}>取消</button>
        )}
        <button className="btn btn-primary btn-sm" onClick={() => void submit()} disabled={submitting}>
          {submitting ? <Spinner size={14} /> : <FolderPlus size={14} />}
          {submitting ? "正在创建…" : "创建项目"}
        </button>
      </div>
    </div>
  );
}