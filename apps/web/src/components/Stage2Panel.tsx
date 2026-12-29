import { useRef, useState } from "react";
import { FileUp, Globe, Play, Save, Terminal } from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, Project, ResultSet } from "../types";
import { AnnotationStagePanel } from "./AnnotationJobModal";
import ResultBrowser from "./ResultBrowser";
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

type Stage2Kind = "existing" | "upload" | "http" | "command" | "agent";

export default function Stage2Panel({ project, dataset, datasets, resultSets, annotationJobs, onPick, onRefresh, initial, onSaveConfig, sessionId }: {
  project: Project;
  dataset: Dataset;
  datasets?: Dataset[];
  resultSets: ResultSet[];
  annotationJobs: AnnotationJob[];
  onPick: (stage2: Record<string, any>) => void;
  onRefresh: () => void;
  initial?: Record<string, any> | null;
  onSaveConfig?: (config: Record<string, any>) => Promise<void> | void;
  sessionId?: string | null;
}) {
  const initialKind: Stage2Kind = initial?.kind === "generate" || initial?.kind === "judge" ? "agent"
    : initial?.kind === "existing" ? "existing"
    : initial?.kind === "http" ? "http"
    : initial?.kind === "command" ? "command" : "upload";
  const [kind, setKind] = useState<Stage2Kind>(initialKind);
  const [file, setFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploadName, setUploadName] = useState("引导预测");
  const [sampleIdField, setSampleIdField] = useState("");
  const [valueField, setValueField] = useState("");
  const [valueFieldsText, setValueFieldsText] = useState("");
  const [metadataFields, setMetadataFields] = useState("");
  const initialHttp = initialKind === "http" ? initial?.config || {} : {};
  const [httpUrl, setHttpUrl] = useState(initialHttp.url || "");
  const [httpMode, setHttpMode] = useState<"batch" | "per_sample">(initialHttp.mode === "per_sample" ? "per_sample" : initialHttp.mode === "batch" ? "batch" : initial?.config ? "batch" : "per_sample");
  const [responseField, setResponseField] = useState(initialHttp.response_field || "");
  const [httpHeadersText, setHttpHeadersText] = useState(initialHttp.headers ? JSON.stringify(initialHttp.headers, null, 2) : "{}");
  const [httpApiKeyEnv, setHttpApiKeyEnv] = useState(initialHttp.api_key_env || "");
  const [httpConcurrency, setHttpConcurrency] = useState(String(initialHttp.concurrency ?? 4));
  const [httpTimeout, setHttpTimeout] = useState(String(initialHttp.timeout_seconds ?? 60));
  const [httpRetries, setHttpRetries] = useState(String(initialHttp.retries ?? 1));
  const initialCmd = initialKind === "command" ? initial?.config || {} : {};
  const [command, setCommand] = useState(initialCmd.command || "");
  const [argsText, setArgsText] = useState(initialCmd.args ? JSON.stringify(initialCmd.args) : "[]");
  const [cmdEnvText, setCmdEnvText] = useState(initialCmd.env ? JSON.stringify(initialCmd.env) : "{}");
  const [outputFile, setOutputFile] = useState(initialCmd.output_file || "predictions.jsonl");
  const [cmdCwd, setCmdCwd] = useState(initialCmd.cwd || "");
  const [cmdTimeout, setCmdTimeout] = useState(String(initialCmd.timeout_seconds ?? 300));
  const [commandName, setCommandName] = useState("引导命令结果");
  const [busy, setBusy] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [derivedId, setDerivedId] = useState(initialKind === "agent" ? initial?.resultSetId || "" : "");

  const readyResults = resultSets.filter((rs) => rs.status === "ready");
  const derivedResults = readyResults.filter((rs) => rs.provider_type === "annotation" || rs.provider_type === "generation");
  const sid = sessionId || undefined;

  const pickExisting = (rs: ResultSet) => {
    const job = annotationJobs.find((j) => j.revisions.some((rev) => rev.result_set_id === rs.id));
    onPick({
      kind: rs.provider_type === "generation" ? "generate" : rs.provider_type === "annotation" ? "judge" : rs.provider_type,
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
      if (sampleIdField.trim()) form.append("sample_id_field", sampleIdField.trim());
      if (valueField.trim()) form.append("value_field", valueField.trim());
      if (valueFieldsText.trim()) {
        let parsed: unknown;
        try {
          parsed = JSON.parse(valueFieldsText.trim());
        } catch {
          throw new Error("对象字段映射必须是合法 JSON 对象或字段名数组");
        }
        const validObject = parsed && typeof parsed === "object" && !Array.isArray(parsed) && Object.keys(parsed).length > 0 && Object.entries(parsed).every(([k, v]) => k.trim() && typeof v === "string" && v.trim());
        const validArray = Array.isArray(parsed) && parsed.length > 0 && parsed.every((f) => typeof f === "string" && f.trim());
        if (!validObject && !validArray) throw new Error('对象字段映射须为非空 {"预测字段":"来源字段"} 对象或字段名数组');
        form.append("value_fields", JSON.stringify(parsed));
      }
      if (metadataFields.trim()) form.append("metadata_fields", metadataFields.trim());
      if (sid) form.append("session_id", sid);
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
    let headers: Record<string, string>;
    try {
      const parsed = JSON.parse(httpHeadersText || "{}");
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("headers 必须是 JSON 对象");
      headers = Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, String(v)]));
    } catch (err: any) {
      throw new Error(`headers JSON 无效：${err?.message || err}`);
    }
    const config: Record<string, any> = {
      url: httpUrl.trim(),
      mode: httpMode,
      headers,
      concurrency: Number(httpConcurrency) || 4,
      timeout_seconds: Number(httpTimeout) || 60,
      retries: Number(httpRetries) || 0,
    };
    if (httpApiKeyEnv.trim()) config.api_key_env = httpApiKeyEnv.trim();
    if (httpMode === "per_sample" && responseField.trim()) config.response_field = responseField.trim();
    return config;
  };

  const doHttp = async () => {
    if (!httpUrl.trim()) { setError("请填写 HTTP 地址"); return; }
    setBusy(true); setError(null);
    try {
      const config = httpConfig();
      const rs = await api.createResult({ project_id: project.id, dataset_id: dataset.id, name: "引导 HTTP 结果", task_type: project.task_type, provider_type: "http", provider_config: config, sample_id_field: "sample_id", value_field: "prediction", session_id: sid });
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

  const commandConfig = () => {
    let args: string[];
    let env: Record<string, string>;
    try {
      const parsedArgs = JSON.parse(argsText || "[]");
      if (!Array.isArray(parsedArgs) || parsedArgs.some((a) => typeof a !== "string")) {
        throw new Error("args 必须是字符串数组");
      }
      args = parsedArgs;
      const parsedEnv = JSON.parse(cmdEnvText || "{}");
      if (!parsedEnv || typeof parsedEnv !== "object" || Array.isArray(parsedEnv)) {
        throw new Error("env 必须是 JSON 对象");
      }
      env = Object.fromEntries(Object.entries(parsedEnv).map(([k, v]) => [k, String(v)]));
    } catch (err: any) {
      throw new Error(`命令配置 JSON 无效：${err?.message || err}`);
    }
    const config: Record<string, any> = {
      command: command.trim(),
      args,
      env,
      output_file: outputFile.trim() || "predictions.jsonl",
      timeout_seconds: Number(cmdTimeout) || 300,
    };
    if (cmdCwd.trim()) config.cwd = cmdCwd.trim();
    return config;
  };

  const doCommand = async () => {
    if (!command.trim()) { setError("请填写执行命令"); return; }
    setBusy(true); setError(null);
    try {
      const config = commandConfig();
      const rs = await api.createResult({ project_id: project.id, dataset_id: dataset.id, name: commandName.trim() || "引导命令结果", task_type: project.task_type, provider_type: "command", provider_config: config, sample_id_field: "sample_id", value_field: "prediction", session_id: sid });
      const ready = await pollResult(rs.id);
      onPick({ kind: "command", resultSetId: ready.id, name: ready.name, config });
      onRefresh();
    } catch (err: any) {
      setError(err?.message || "命令结果失败");
    } finally {
      setBusy(false);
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
          {project.task_type !== "agent" && (
            <button type="button" className={kind === "command" ? "active" : ""} onClick={() => setKind("command")}><Terminal size={14} /> 本机命令</button>
          )}
          <button type="button" className={kind === "existing" ? "active" : ""} onClick={() => setKind("existing")}>已有结果集</button>
          <button type="button" className={kind === "agent" ? "active" : ""} onClick={() => setKind("agent")}><Play size={14} /> 模拟被测系统（演示）</button>
        </div>
        {project.task_type === "agent" && <span className="field-hint">Agent（离线）任务仅上传轨迹快照，不执行或重放工具。</span>}
      </div>

      {kind === "existing" && (
        <ResultBrowser project={project} datasets={datasets ?? [dataset]} initialSelectedId={initial?.resultSetId} onSelect={pickExisting} disabled={busy} />
      )}

      {kind === "upload" && (
        <div className="form-stack">
          <input ref={fileRef} type="file" accept=".csv,.json,.jsonl" hidden onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button type="button" className="dropzone compact" onClick={() => fileRef.current?.click()} disabled={busy}>
            <FileUp size={18} />{file ? <strong>{file.name}</strong> : <strong>选择被测系统输出文件</strong>}
          </button>
          <Field label="结果集名称"><input className="input" value={uploadName} onChange={(e) => setUploadName(e.target.value)} disabled={busy} /></Field>
          <details className="detail-details">
            <summary>字段映射（可选，默认 sample_id / prediction）</summary>
            <div className="form-stack">
              <div className="form-grid two">
                <Field label="样本 ID 字段"><input className="input mono-input" value={sampleIdField} onChange={(e) => setSampleIdField(e.target.value)} placeholder="sample_id" disabled={busy} /></Field>
                <Field label="预测值字段"><input className="input mono-input" value={valueField} onChange={(e) => setValueField(e.target.value)} placeholder="prediction" disabled={busy} /></Field>
              </div>
              <Field label="对象字段映射（JSON）" hint='留空使用单字段。对象映射如 {"title":"title","quantity":"quantity"}；数组如 ["title","quantity"] 按同名取值。'>
                <textarea className="textarea mono-input" rows={2} value={valueFieldsText} onChange={(e) => setValueFieldsText(e.target.value)} disabled={busy} spellCheck={false} placeholder='{"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}' />
              </Field>
              <Field label="结果附加 metadata 字段" hint="逗号分隔，如 elapsed,http_code,retries；并入样本 metadata，可用于分桶与维度范围。">
                <input className="input mono-input" value={metadataFields} onChange={(e) => setMetadataFields(e.target.value)} disabled={busy} placeholder="elapsed,http_code,retries" />
              </Field>
            </div>
          </details>
          <div className="modal-actions"><button className="btn btn-primary btn-sm" onClick={() => void doUpload()} disabled={busy || !file}>{busy ? <Spinner size={14} /> : <FileUp size={14} />} 上传输出并用作待评数据</button></div>
        </div>
      )}

      {kind === "http" && (
        <div className="form-stack">
          <div className="form-grid two">
            <Field label="接口地址" required><input className="input mono-input" value={httpUrl} onChange={(e) => setHttpUrl(e.target.value)} placeholder="http://127.0.0.1:9000/predict" disabled={busy || savingConfig} /></Field>
            <Field label="调用模式">
              <select className="select" value={httpMode} onChange={(e) => setHttpMode(e.target.value as "batch" | "per_sample")} disabled={busy || savingConfig}>
                <option value="per_sample">per_sample（逐条 POST）</option>
                <option value="batch">batch（整批 POST）</option>
              </select>
            </Field>
          </div>
          {httpMode === "per_sample" && (
            <Field label="响应字段名（可选）" hint="逐条响应中取值字段，缺省 prediction。"><input className="input mono-input" value={responseField} onChange={(e) => setResponseField(e.target.value)} disabled={busy || savingConfig} /></Field>
          )}
          <details className="detail-details">
            <summary>高级（headers / 密钥 / 并发 / 超时 / 重试）</summary>
            <div className="form-stack">
              <Field label="自定义 Headers（JSON 对象）" hint="支持 ${ENV_VAR} 引用环境变量。">
                <textarea className="textarea mono-input" rows={2} value={httpHeadersText} onChange={(e) => setHttpHeadersText(e.target.value)} disabled={busy || savingConfig} spellCheck={false} />
              </Field>
              <div className="form-grid two">
                <Field label="密钥环境变量名（可选）" hint="读取后作为 Bearer Token。"><input className="input mono-input" value={httpApiKeyEnv} onChange={(e) => setHttpApiKeyEnv(e.target.value)} placeholder="ALGO_API_KEY" disabled={busy || savingConfig} /></Field>
                <Field label="并发数"><input className="input" type="number" min={1} max={32} value={httpConcurrency} onChange={(e) => setHttpConcurrency(e.target.value)} disabled={busy || savingConfig} /></Field>
              </div>
              <div className="form-grid two">
                <Field label="超时（秒）"><input className="input" type="number" min={1} value={httpTimeout} onChange={(e) => setHttpTimeout(e.target.value)} disabled={busy || savingConfig} /></Field>
                <Field label="失败重试次数"><input className="input" type="number" min={0} max={5} value={httpRetries} onChange={(e) => setHttpRetries(e.target.value)} disabled={busy || savingConfig} /></Field>
              </div>
            </div>
          </details>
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

      {kind === "command" && (
        <div className="form-stack">
          <InfoBox>
            平台在结果工作目录执行命令，不经过 shell；注入 <code>EVAL_DATASET_PATH</code>（标准化数据集 JSONL）、
            <code>EVAL_OUTPUT_PATH</code>（默认 predictions.jsonl）与 <code>EVAL_WORKSPACE</code>。参数中可用{" "}
            <code>{"{dataset_path}"}</code>、<code>{"{output_path}"}</code> 占位符。
          </InfoBox>
          <div className="form-grid two">
            <Field label="执行命令" required hint="例如 python3 / node / 可执行脚本绝对路径"><input className="input mono-input" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="python3" disabled={busy} /></Field>
            <Field label="结果集名称"><input className="input" value={commandName} onChange={(e) => setCommandName(e.target.value)} disabled={busy} /></Field>
          </div>
          <Field label="命令参数（JSON 数组）" hint='例如 ["predict.py", "--model", "v2"]；留空则无参数。'>
            <textarea className="textarea mono-input" rows={2} value={argsText} onChange={(e) => setArgsText(e.target.value)} disabled={busy} spellCheck={false} />
          </Field>
          <div className="form-grid three">
            <Field label="输出文件名" hint="位于结果工作目录下"><input className="input mono-input" value={outputFile} onChange={(e) => setOutputFile(e.target.value)} disabled={busy} /></Field>
            <Field label="工作目录（可选）"><input className="input mono-input" value={cmdCwd} onChange={(e) => setCmdCwd(e.target.value)} placeholder="留空使用结果工作目录" disabled={busy} /></Field>
            <Field label="超时（秒）"><input className="input" type="number" min={1} value={cmdTimeout} onChange={(e) => setCmdTimeout(e.target.value)} disabled={busy} /></Field>
          </div>
          <Field label="额外环境变量（JSON 对象）"><input className="input mono-input" value={cmdEnvText} onChange={(e) => setCmdEnvText(e.target.value)} disabled={busy} spellCheck={false} /></Field>
          <div className="modal-actions"><button className="btn btn-primary btn-sm" onClick={() => void doCommand()} disabled={busy || !command.trim()}>{busy ? <Spinner size={14} /> : <Terminal size={14} />} 执行命令并用作待评数据</button></div>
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