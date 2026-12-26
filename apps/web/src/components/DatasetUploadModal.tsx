import { useRef, useState } from "react";
import { FileUp, Info, Upload } from "lucide-react";
import { api } from "../api";
import type { Dataset, Project } from "../types";
import { TASK_DATASET_HINT, TASK_LABELS } from "../format";
import { ErrorBox, Field, Modal, Spinner } from "./ui";

export default function DatasetUploadModal({
  project,
  onClose,
  onUploaded,
}: {
  project: Project;
  onClose: () => void;
  onUploaded: (dataset: Dataset) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sampleIdField, setSampleIdField] = useState("sample_id");
  const [labelField, setLabelField] = useState("label");
  const [referencePolicy, setReferencePolicy] = useState<"required" | "optional">("required");
  const [metadataFields, setMetadataFields] = useState("");
  const [dragging, setDragging] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const chooseFile = (selected: File | null) => {
    if (!selected) return;
    setFile(selected);
    if (!name.trim()) {
      setName(selected.name.replace(/\.(jsonl|json|csv)$/i, ""));
    }
  };

  const submit = async () => {
    if (!file) {
      setError("请选择 JSONL 或 CSV 文件");
      return;
    }
    if (!name.trim()) {
      setError("请填写数据集名称");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const form = new FormData();
      form.append("project_id", project.id);
      form.append("name", name.trim());
      form.append("description", description);
      form.append("sample_id_field", sampleIdField.trim() || "sample_id");
      form.append("label_field", labelField.trim() || "label");
      form.append("reference_policy", referencePolicy);
      form.append("metadata_fields", metadataFields.trim());
      form.append("file", file);
      const dataset = await api.uploadDataset(form);
      onUploaded(dataset);
    } catch (err: any) {
      setError(err?.message || "上传失败");
      setSubmitting(false);
    }
  };

  return (
    <Modal
      title="上传数据集"
      subtitle={`项目：${project.name} · 任务类型：${TASK_LABELS[project.task_type]}`}
      onClose={onClose}
      ariaLabel="上传数据集"
      size="md"
    >
      <div className="form-stack">
        <input
          ref={inputRef}
          type="file"
          accept=".jsonl,.json,.csv"
          hidden
          onChange={(e) => chooseFile(e.target.files?.[0] || null)}
        />
        <button
          type="button"
          className={`dropzone ${dragging ? "dragging" : ""} ${file ? "has-file" : ""}`}
          disabled={submitting}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (!submitting) chooseFile(e.dataTransfer.files?.[0] || null);
          }}
          onClick={() => inputRef.current?.click()}
        >
          {file ? (
            <>
              <FileUp size={24} />
              <strong>{file.name}</strong>
              <span>{(file.size / 1024).toFixed(1)} KB · 点击可重新选择</span>
            </>
          ) : (
            <>
              <Upload size={24} />
              <strong>点击选择或拖拽文件到此处</strong>
              <span>支持 .jsonl / .json（对象数组或 JSONL）/ .csv</span>
            </>
          )}
        </button>

        <div className="form-grid two">
          <Field label="数据集名称" required>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：客服意图测试集 v1" />
          </Field>
          <Field label="说明（可选）">
            <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="数据来源、用途等" />
          </Field>
        </div>

        <Field label="参考值策略" hint={referencePolicy === "optional" ? "允许逐行省略参考值；此数据集须使用组合评估。已提供的参考值仍须满足任务格式。" : "每条样本都必须提供标注（默认）。"}>
          <select className="select" value={referencePolicy} disabled={submitting} onChange={(e) => setReferencePolicy(e.target.value === "optional" ? "optional" : "required")}>
            <option value="required">每条样本都需要参考值（默认）</option>
            <option value="optional">允许缺少参考值</option>
          </select>
        </Field>

        <div className="form-grid three">
          <Field label="样本 ID 字段" hint="唯一标识，用于对齐预测结果">
            <input className="input mono-input" value={sampleIdField} onChange={(e) => setSampleIdField(e.target.value)} />
          </Field>
          <Field label="标注字段" hint="真值 / 参考答案">
            <input className="input mono-input" value={labelField} onChange={(e) => setLabelField(e.target.value)} />
          </Field>
          <Field label="分桶字段（可选）" hint="逗号分隔，留空则使用其他全部字段">
            <input
              className="input mono-input"
              value={metadataFields}
              onChange={(e) => setMetadataFields(e.target.value)}
              placeholder="channel, difficulty"
            />
          </Field>
        </div>

        <div className="alert-box alert-info">
          <Info size={15} />
          <div>
            <strong>{TASK_LABELS[project.task_type]}数据格式：</strong>
            {TASK_DATASET_HINT[project.task_type]}
            <br />
            样本 ID 不可重复。{referencePolicy === "optional" ? "允许省略标注字段、使用 null，或将 CSV 标注单元格留空。" : "每条样本都需要标注。"}
            {(project.task_type === "rag" || project.task_type === "agent") && " 结构化任务保持嵌套 input（必需）及已提供的 label；导入不启动评分，也不执行轨迹。"}
          </div>
        </div>
        {error && <ErrorBox>{error}</ErrorBox>}

        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={submitting}>
            {submitting ? <Spinner size={15} /> : <Upload size={15} />}
            {submitting ? "正在解析并入库…" : "上传数据集"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
