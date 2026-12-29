import { useRef, useState } from "react";
import { ChevronLeft, ChevronRight, FileUp, Globe, Upload } from "lucide-react";
import { api } from "../api";
import type { Dataset, DatasetImportPreview } from "../types";
import { briefValue } from "../format";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function DatasetImportPanel({ projectId, onDatasetImported, onCancel }: { projectId: string; onDatasetImported: (dataset: Dataset) => void; onCancel?: () => void }) {
  const [step, setStep] = useState<1 | 2>(1);
  const [mode, setMode] = useState<"upload" | "http">("upload");
  const [file, setFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [httpUrl, setHttpUrl] = useState("");
  const [httpMethod, setHttpMethod] = useState<"GET" | "POST">("GET");
  const [responseField, setResponseField] = useState("");
  const [headersText, setHeadersText] = useState("{}");
  const [bodyText, setBodyText] = useState("{}");
  const [preview, setPreview] = useState<DatasetImportPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sampleIdField, setSampleIdField] = useState("sample_id");
  const [labelField, setLabelField] = useState("label");
  const [metadataText, setMetadataText] = useState("");
  const [referencePolicy, setReferencePolicy] = useState<"required" | "optional">("required");
  const [creating, setCreating] = useState(false);

  const httpConfig = () => {
    let headers: Record<string, string> = {};
    let body: any = undefined;
    try {
      const parsed = JSON.parse(headersText || "{}");
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) headers = Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, String(v)]));
    } catch { /* validated on preview */ }
    if (httpMethod === "POST") {
      try { body = JSON.parse(bodyText || "{}"); } catch { body = undefined; }
    }
    const cfg: Record<string, any> = { url: httpUrl.trim(), method: httpMethod, headers };
    if (responseField.trim()) cfg.response_field = responseField.trim();
    if (body !== undefined) cfg.body = body;
    return cfg;
  };

  const doPreview = async () => {
    setError(null);
    setPreviewLoading(true);
    try {
      let result: DatasetImportPreview;
      if (mode === "upload") {
        if (!file) throw new Error("请选择表格文件（csv / xlsx / json / jsonl）");
        const form = new FormData();
        form.append("file", file);
        result = await api.previewDataset(form);
        if (!name.trim()) setName(file.name.replace(/\.(csv|xlsx|json|jsonl)$/i, ""));
      } else {
        if (!httpUrl.trim()) throw new Error("请填写 HTTP 接口地址");
        JSON.parse(headersText || "{}");
        if (httpMethod === "POST") JSON.parse(bodyText || "{}");
        result = await api.previewDataset({ source_config: httpConfig() });
        if (!name.trim()) setName("HTTP 导入数据集");
      }
      setPreview(result);
      setSampleIdField(result.fields.includes("sample_id") ? "sample_id" : result.fields[0] || "sample_id");
      setLabelField(result.fields.includes("label") ? "label" : "");
      setStep(2);
    } catch (err: any) {
      setError(err?.message || "预览失败");
    } finally {
      setPreviewLoading(false);
    }
  };

  const doCreate = async () => {
    if (!preview) return;
    if (!name.trim()) {
      setError("请填写数据集名称");
      return;
    }
    setError(null);
    setCreating(true);
    const metadataFields = metadataText.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
    const fieldMapping: Record<string, any> = { sample_id_field: sampleIdField.trim() || "sample_id" };
    if (labelField.trim()) fieldMapping.label_field = labelField.trim();
    if (metadataFields.length) fieldMapping.metadata_fields = metadataFields;
    try {
      let dataset: Dataset;
      if (mode === "upload") {
        if (!file) throw new Error("文件丢失，请返回重新选择");
        const form = new FormData();
        form.append("project_id", projectId);
        form.append("name", name.trim());
        form.append("description", description);
        form.append("reference_policy", referencePolicy);
        form.append("field_mapping", JSON.stringify(fieldMapping));
        form.append("file", file);
        dataset = await api.uploadDataset(form);
      } else {
        dataset = await api.importDatasetHttp({ project_id: projectId, name: name.trim(), description, source_config: httpConfig(), field_mapping: fieldMapping, reference_policy: referencePolicy });
        while (dataset.status !== "ready" && dataset.status !== "failed") {
          await sleep(600);
          dataset = await api.dataset(dataset.id);
        }
      }
      if (dataset.status !== "ready") throw new Error(dataset.error || "数据集导入失败");
      onDatasetImported(dataset);
    } catch (err: any) {
      setError(err?.message || "导入数据集失败");
      setCreating(false);
    }
  };

  return (
    <div className="wizard">
      <div className="wizard-steps">
        <div className={`wizard-step ${step === 1 ? "active" : "done"}`}>
          <span className="wizard-num">{step > 1 ? "✓" : "1"}</span>
          <div><strong>选择来源并预览</strong><em>上传表格或 HTTP 拉取</em></div>
        </div>
        <div className="wizard-line" />
        <div className={`wizard-step ${step === 2 ? "active" : ""}`}>
          <span className="wizard-num">2</span>
          <div><strong>字段映射并导入</strong><em>映射 ID / 标注 / 元数据</em></div>
        </div>
      </div>

      {step === 1 && (
        <div className="form-stack">
          <div className="field">
            <span className="field-label">数据来源</span>
            <div className="segmented">
              <button type="button" className={mode === "upload" ? "active" : ""} onClick={() => { setMode("upload"); setPreview(null); }} disabled={previewLoading}><FileUp size={15} /> 上传表格</button>
              <button type="button" className={mode === "http" ? "active" : ""} onClick={() => { setMode("http"); setPreview(null); }} disabled={previewLoading}><Globe size={15} /> HTTP 拉取</button>
            </div>
          </div>
          {mode === "upload" ? (
            <>
              <input ref={fileRef} type="file" accept=".csv,.xlsx,.json,.jsonl" hidden onChange={(e) => { setFile(e.target.files?.[0] || null); setPreview(null); }} />
              <button type="button" className="dropzone compact" disabled={previewLoading} onClick={() => fileRef.current?.click()}>
                <FileUp size={20} />
                {file ? <><strong>{file.name}</strong><span>{(file.size / 1024).toFixed(1)} KB · 点击重新选择</span></> : <><strong>选择表格文件</strong><span>支持 .csv / .xlsx / .json / .jsonl</span></>}
              </button>
            </>
          ) : (
            <>
              <div className="form-grid two">
                <Field label="接口地址" required><input className="input mono-input" value={httpUrl} onChange={(e) => setHttpUrl(e.target.value)} placeholder="http://127.0.0.1:9000/rows" disabled={previewLoading} /></Field>
                <Field label="方法"><select className="select" value={httpMethod} onChange={(e) => setHttpMethod(e.target.value as "GET" | "POST")} disabled={previewLoading}><option value="GET">GET</option><option value="POST">POST</option></select></Field>
              </div>
              <div className="form-grid two">
                <Field label="响应数组字段（可选）" hint="如 results / rows / data；留空则自动识别数组或 JSONL/CSV 文本。"><input className="input mono-input" value={responseField} onChange={(e) => setResponseField(e.target.value)} disabled={previewLoading} /></Field>
                <Field label="请求头（JSON）"><input className="input mono-input" value={headersText} onChange={(e) => setHeadersText(e.target.value)} disabled={previewLoading} spellCheck={false} /></Field>
              </div>
              {httpMethod === "POST" && <Field label="请求体（JSON）"><textarea className="textarea mono-input" rows={2} value={bodyText} onChange={(e) => setBodyText(e.target.value)} disabled={previewLoading} spellCheck={false} /></Field>}
            </>
          )}
          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="modal-actions">
            {onCancel && <button className="btn btn-ghost" onClick={onCancel} disabled={previewLoading}>取消</button>}
            <button className="btn btn-primary" onClick={() => void doPreview()} disabled={previewLoading}>
              {previewLoading ? <Spinner size={15} /> : <ChevronRight size={16} />} {previewLoading ? "正在预览…" : "预览字段并继续"}
            </button>
          </div>
        </div>
      )}

      {step === 2 && preview && (
        <div className="form-stack">
          <InfoBox>共 {preview.row_count} 行 · 格式 {preview.format} · 字段：{preview.fields.join("、") || "无"}</InfoBox>
          <div className="table-scroll">
            <table className="data-table">
              <thead><tr>{preview.fields.map((f) => <th key={f}>{f}</th>)}</tr></thead>
              <tbody>{preview.sample_rows.slice(0, 5).map((row, i) => <tr key={i}>{preview.fields.map((f) => <td key={f} title={briefValue(row[f], 200)}>{briefValue(row[f], 40)}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <div className="form-grid two">
            <Field label="数据集名称" required><input className="input" value={name} onChange={(e) => setName(e.target.value)} disabled={creating} /></Field>
            <Field label="说明（可选）"><input className="input" value={description} onChange={(e) => setDescription(e.target.value)} disabled={creating} /></Field>
          </div>
          <div className="form-grid three">
            <Field label="样本 ID 字段" required>
              <select className="select" value={sampleIdField} onChange={(e) => setSampleIdField(e.target.value)} disabled={creating}>{preview.fields.map((f) => <option key={f} value={f}>{f}</option>)}</select>
            </Field>
            <Field label="标注字段（可选）" hint="导入时按项目任务类型校验标注；无标注列时选择允许缺少参考值。">
              <select className="select" value={labelField} onChange={(e) => setLabelField(e.target.value)} disabled={creating}><option value="">无标注列</option>{preview.fields.map((f) => <option key={f} value={f}>{f}</option>)}</select>
            </Field>
            <Field label="元数据字段（可选）" hint="逗号分隔，留空则使用除 ID/标注外的全部字段。"><input className="input mono-input" value={metadataText} onChange={(e) => setMetadataText(e.target.value)} placeholder="channel, difficulty" disabled={creating} /></Field>
          </div>
          <Field label="参考值策略" hint={referencePolicy === "optional" ? "允许缺少参考值；此数据集须使用评判作业生成宽表快照。" : "每条样本都需要标注（默认）。"}>
            <select className="select" value={referencePolicy} onChange={(e) => setReferencePolicy(e.target.value === "optional" ? "optional" : "required")} disabled={creating}>
              <option value="required">每条样本都需要参考值（默认）</option>
              <option value="optional">允许缺少参考值</option>
            </select>
          </Field>
          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="modal-actions spread">
            <button className="btn btn-ghost" onClick={() => setStep(1)} disabled={creating}><ChevronLeft size={16} /> 返回</button>
            <div className="modal-actions-right">
              {onCancel && <button className="btn btn-ghost" onClick={onCancel} disabled={creating}>取消</button>}
              <button className="btn btn-primary" onClick={() => void doCreate()} disabled={creating}>
                {creating ? <Spinner size={15} /> : <Upload size={15} />} {creating ? "正在导入…" : "导入数据集"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}