import { useRef, useState } from "react";
import { FileUp, Globe, Play, Save } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, Project, ResultSet } from "../types";
import { AnnotationStagePanel } from "./AnnotationJobModal";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function pollResult(rsId: string): Promise<ResultSet> {
  let rs = await api.result(rsId);
  while (rs.status !== "ready" && rs.status !== "failed") {
    await sleep(600);
    rs = await api.result(rsId);
  }
  if (rs.status !== "ready") throw new Error(rs.error || "结果集准备失败");
  return rs;
}

export default function Stage2Panel({ project, dataset, resultSets, annotationJobs, onPick, onRefresh, initial, onSaveConfig }: {
  project: Project;
  dataset: Dataset;
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  onPick: (stage2: Record<string, any>) => void;
  onRefresh: () => void;
  initial?: Record<string, any> | null;
  onSaveConfig?: (config: Record<string, any>) => Promise<void> | void;
}) {
  const initialKind = initial?.kind === "generate" || initial?.kind === "judge" ? "agent"
    : initial?.kind === "existing" ? "existing"
    : initial?.kind === "http" ? "http" : "upload";
  const [kind, setKind] = useState<"existing" | "upload" | "http" | "agent">(initialKind);
  const [existingId, setExistingId] = useState(initialKind === "existing" ? initial?.resultSetId || "" : "");
  const [file, setFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploadName, setUploadName] = useState("引导预测");
  const [httpUrl, setHttpUrl] = useState(initial?.config?.url || "");
  const [httpMethod, setHttpMethod] = useState<"GET" | "POST">(initial?.config?.method === "POST" ? "POST" : "GET");
  const [responseField, setResponseField] = useState(initial?.config?.response_field || "");
  const [busy, setBusy] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [derivedId, setDerivedId] = useState(initialKind === "agent" ? initial?.resultSetId || "" : "");

  const readyResults = resultSets.filter((rs) => rs.status === "ready");
  const derivedResults = readyResults.filter((rs) => rs.provider_type === "annotation" || rs.provider_type === "generation");

  const pickExisting = () => {
    const rs = readyResults.find((r) => r.id === existingId);
    if (!rs) { setError("请选择一个就绪结果集"); return; }
    const job = annotationJobs.find((j) => j.revisions.some((rev) => rev.result_set_id === rs.id));
    onPick({
      kind: rs.provider_type === "generation" ? "generate" : rs.provider_type === "annotation" ? "judge" : "upload",
      resultSetId: rs.id, jobId: job?.id || null, annotationRevision: job?.revision ?? null, name: rs.name,
    });
  };

  const doUpload = async () => {
    if (!file) { setError("请选择结果文件"); return; }
    setBusy(true); setError(null);
    try {
      const form = new FormData();
      form.append("project_id", project.id);
      form.append("dataset_id", dataset.id);
      form.append("name", uploadName.trim() || "引导预测");
      form.append("task_type", project.task_type);
      form.append("file", file);
      const rs = await api.uploadResult(form);
      const ready = await pollResult(rs.id);
      onPick({ kind: "upload", resultSetId: ready.id, name: ready.name });
      onRefresh();
    } catch (err: any) {
      setError(err?.message || "上传结果失败");
    } finally {
      setBusy(false);
    }
  };

  const httpConfig = () => {
    const config: Record<string, any> = { url: httpUrl.trim(), method: httpMethod };
    if (responseField.trim()) config.response_field = responseField.trim();
    return config;
  };

  const doHttp = async () => {
    if (!httpUrl.trim()) { setError("请填写 HTTP 地址"); return; }
    setBusy(true); setError(null);
    try {
      const config = httpConfig();
      const rs = await api.createResult({ project_id: project.id, dataset_id: dataset.id, name: "引导 HTTP 结果", task_type: project.task_type, provider_type: "http", provider_config: config, sample_id_field: "sample_id", value_field: "prediction" });
      const ready = await pollResult(rs.id);
      onPick({ kind: "http", resultSetId: ready.id, name: ready.name, config });
      onRefresh();
    } catch (err: any) {
      setError(err?.message || "HTTP 结果失败");
    } finally {
      setBusy(false);
    }
  };

  const saveHttpConfig = async () => {
    if (!httpUrl.trim()) { setError("请填写 HTTP 地址"); return; }
    if (!onSaveConfig) return;
    setSavingConfig(true); setError(null);
    try {
      await onSaveConfig(httpConfig());
    } catch (err: any) {
      setError(err?.message || "保存设置失败");
    } finally {
      setSavingConfig(false);
    }
  };

  const pickDerived = () => {
    const rs = derivedResults.find((r) => r.id === derivedId);
    if (!rs) { setError("请选择一个派生结果集（先运行下方作业）"); return; }
    const job = annotationJobs.find((j) => j.revisions.some((rev) => rev.result_set_id === rs.id));
    onPick({ kind: rs.provider_type === "generation" ? "generate" : "judge", resultSetId: rs.id, jobId: job?.id || null, annotationRevision: job?.revision ?? null, name: rs.name });
  };

  return (
    <div className="form-stack">
      <div className="field">
        <span className="field-label">获取方式</span>
        <div className="segmented">
          <button type="button" className={kind === "upload" ? "active" : ""} onClick={() => setKind("upload")}><FileUp size={14} /> 上传被测系统输出</button>
          <button type="button" className={kind === "http" ? "active" : ""} onClick={() => setKind("http")}><Globe size={14} /> 调用被测接口</button>
          <button type="button" className={kind === "existing" ? "active" : ""} onClick={() => setKind("existing")}>已有结果集</button>
          <button type="button" className={kind === "agent" ? "active" : ""} onClick={() => setKind("agent")}><Play size={14} /> 模拟被测系统（演示）</button>
        </div>
      </div>

      {kind === "existing" && (
        <div className="form-stack">
          <Field label="选择就绪结果集">
            <select className="select" value={existingId} onChange={(e) => setExistingId(e.target.value)}>
              <option value="">选择结果集</option>
              {readyResults.map((rs) => <option key={rs.id} value={rs.id}>{rs.name} · {rs.row_count} 行 · {rs.provider_type}</option>)}
            </select>
          </Field>
          <div className="modal-actions"><button className="btn btn-primary btn-sm" onClick={pickExisting} disabled={!existingId}>用作待评结果</button></div>
        </div>
      )}

      {kind === "upload" && (
        <div className="form-stack">
          <input ref={fileRef} type="file" accept=".csv,.json,.jsonl" hidden onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button type="button" className="dropzone compact" onClick={() => fileRef.current?.click()} disabled={busy}>
            <FileUp size={18} />{file ? <strong>{file.name}</strong> : <strong>选择被测系统输出文件</strong>}
          </button>
          <Field label="结果集名称"><input className="input" value={uploadName} onChange={(e) => setUploadName(e.target.value)} disabled={busy} /></Field>
          <div className="modal-actions"><button className="btn btn-primary btn-sm" onClick={() => void doUpload()} disabled={busy || !file}>{busy ? <Spinner size={14} /> : <FileUp size={14} />} 上传输出并用作待评数据</button></div>
        </div>
      )}

      {kind === "http" && (
        <div className="form-stack">
          <div className="form-grid two">
            <Field label="接口地址" required><input className="input mono-input" value={httpUrl} onChange={(e) => setHttpUrl(e.target.value)} placeholder="http://127.0.0.1:9000/predict" disabled={busy || savingConfig} /></Field>
            <Field label="方法"><select className="select" value={httpMethod} onChange={(e) => setHttpMethod(e.target.value as "GET" | "POST")} disabled={busy || savingConfig}><option value="GET">GET</option><option value="POST">POST</option></select></Field>
          </div>
          <Field label="响应数组字段（可选）"><input className="input mono-input" value={responseField} onChange={(e) => setResponseField(e.target.value)} disabled={busy || savingConfig} /></Field>
          <div className="modal-actions">
            {onSaveConfig && (
              <button className="btn btn-outline btn-sm" onClick={() => void saveHttpConfig()} disabled={busy || savingConfig || !httpUrl.trim()}>
                {savingConfig ? <Spinner size={14} /> : <Save size={14} />} 仅保存设置
              </button>
            )}
            <button className="btn btn-primary btn-sm" onClick={() => void doHttp()} disabled={busy || savingConfig || !httpUrl.trim()}>{busy ? <Spinner size={14} /> : <Globe size={14} />} 调用接口并用作待评数据</button>
          </div>
          {onSaveConfig && <span className="field-hint">仅保存设置不创建结果集；与已执行配置不同时下游标记 stale，需手动重跑。</span>}
        </div>
      )}

      {kind === "agent" && (
        <div className="form-stack">
          <InfoBox>模拟被测系统输出（演示用，不调用真实系统）：创建并运行 generate 生成作业得到派生结果集，选为待评数据。评判（judge）作业已移至阶段 3「评测配置」；已有 judge 派生集可经「已有结果集」选用。</InfoBox>
          <AnnotationStagePanel project={project} dataset={dataset} resultSets={readyResults} onChanged={onRefresh} initialJobId={initial?.jobId} modeLock="generate" />
          <Field label="选择派生结果集">
            <select className="select" value={derivedId} onChange={(e) => setDerivedId(e.target.value)}>
              <option value="">选择派生结果集</option>
              {derivedResults.map((rs) => <option key={rs.id} value={rs.id}>{rs.name} · {rs.provider_type} · 修订 {rs.annotation_revision ?? "—"}</option>)}
            </select>
          </Field>
          <div className="modal-actions"><button className="btn btn-primary btn-sm" onClick={pickDerived} disabled={!derivedId}>用作待评结果</button></div>
        </div>
      )}

      {error && <ErrorBox>{error}</ErrorBox>}
    </div>
  );
}