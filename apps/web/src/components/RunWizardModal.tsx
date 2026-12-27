import { useEffect, useRef, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Database,
  FileUp,
  Globe,
  Info,
  Play,
  Terminal,
} from "lucide-react";
import { api } from "../api";
import type { AnnotationJob, Dataset, EvalRun, Project, ResultSet } from "../types";
import { TASK_DATASET_HINT, TASK_LABELS } from "../format";
import AnnotationJobModal from "./AnnotationJobModal";
import {
  CombinationForm,
  MetricFormFields,
  dimensionsToPayload,
  draftsFromPlan,
  metricFormFromSpecs,
  metricFormToSpecs,
  newDimension,
  type DimensionDraft,
  type MetricFormState,
} from "./MetricConfig";
import { ErrorBox, Field, InfoBox, Modal, Spinner } from "./ui";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function RunWizardModal({
  project,
  datasets,
  sessionId,
  onClose,
  onCreated,
}: {
  project: Project;
  datasets: Dataset[];
  sessionId: string | null;
  onClose: () => void;
  onCreated: (run: EvalRun) => void;
}) {
  const [step, setStep] = useState<1 | 2>(1);
  const [datasetId, setDatasetId] = useState(datasets[0]?.id || "");
  const dataset = datasets.find((d) => d.id === datasetId) || null;

  const [resultSets, setResultSets] = useState<ResultSet[]>([]);
  const [loadingResults, setLoadingResults] = useState(false);
  const [resultMode, setResultMode] = useState<"existing" | "new">("new");
  const [resultSetId, setResultSetId] = useState("");
  const [providerType, setProviderType] = useState<"upload" | "command" | "http">("upload");
  const [resultName, setResultName] = useState("");
  const [sampleIdField, setSampleIdField] = useState("sample_id");
  const [valueField, setValueField] = useState("prediction");
  const [valueFieldsText, setValueFieldsText] = useState("");
  const [resultMetadataFields, setResultMetadataFields] = useState("");
  const [resultFile, setResultFile] = useState<File | null>(null);
  const resultFileRef = useRef<HTMLInputElement>(null);
  const [command, setCommand] = useState("");
  const [argsText, setArgsText] = useState("[]");
  const [outputFile, setOutputFile] = useState("predictions.jsonl");
  const [cmdCwd, setCmdCwd] = useState("");
  const [cmdTimeout, setCmdTimeout] = useState("300");
  const [cmdEnvText, setCmdEnvText] = useState("{}");
  const [httpUrl, setHttpUrl] = useState("");
  const [httpMode, setHttpMode] = useState<"batch" | "per_sample">("per_sample");
  const [httpHeadersText, setHttpHeadersText] = useState("{}");
  const [httpApiKeyEnv, setHttpApiKeyEnv] = useState("");
  const [httpResponseField, setHttpResponseField] = useState("prediction");
  const [httpConcurrency, setHttpConcurrency] = useState("4");
  const [httpTimeout, setHttpTimeout] = useState("60");
  const [httpRetries, setHttpRetries] = useState("1");

  const [preparing, setPreparing] = useState(false);
  const [stepError, setStepError] = useState<string | null>(null);
  const [preparedResult, setPreparedResult] = useState<ResultSet | null>(null);
  const [allResults, setAllResults] = useState<ResultSet[]>([]);
  const [annotationJobs, setAnnotationJobs] = useState<AnnotationJob[]>([]);
  const [showAnnotationModal, setShowAnnotationModal] = useState(false);
  const [sourceReload, setSourceReload] = useState(0);

  const [metricForm, setMetricForm] = useState<MetricFormState>(() =>
    metricFormFromSpecs(project.task_type, project.metric_specs),
  );
  const [evaluationMode, setEvaluationMode] = useState<"standard" | "combination">("standard");
  const requiresCombination = dataset?.reference_policy === "optional" || project.task_type === "structured";
  const isCombination = requiresCombination || evaluationMode === "combination";
  const [dimensions, setDimensions] = useState<DimensionDraft[]>(() => draftsFromPlan(project.task_type, project.combination_defaults) ?? [newDimension(project.task_type, project.metric_specs, 1)]);
  const nextDimensionId = useRef(2);
  const resultMetaFields = (preparedResult?.provider_config?.metadata_fields as string[] | undefined) || [];
  const availableSlices = Array.from(new Set([...(dataset?.metadata_available || []), ...resultMetaFields]));
  const [sliceFields, setSliceFields] = useState<string[]>(project.slice_fields || []);
  const [runName, setRunName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!datasetId) {
      setResultSets([]);
      return;
    }
    let cancelled = false;
    setLoadingResults(true);
    setStepError(null);
    api
      .results({ project_id: project.id, dataset_id: datasetId })
      .then((list) => {
        if (cancelled) return;
        const ready = list.filter((r) => r.status === "ready" && r.task_type === project.task_type && (project.task_type !== "agent" || r.provider_type === "upload"));
        setResultSets(ready);
        setResultSetId((prev) => (ready.some((r) => r.id === prev) ? prev : ready[0]?.id || ""));
        setResultMode(ready.length > 0 ? "existing" : "new");
      })
      .catch((err) => !cancelled && setStepError(err?.message || "加载结果集失败"))
      .finally(() => !cancelled && setLoadingResults(false));
    return () => {
      cancelled = true;
    };
  }, [datasetId, project.id, project.task_type]);

  useEffect(() => {
    if (!datasetId) {
      setAllResults([]);
      setAnnotationJobs([]);
      return;
    }
    let cancelled = false;
    Promise.all([
      api.results({ project_id: project.id, dataset_id: datasetId }),
      api.annotations({ project_id: project.id, dataset_id: datasetId }),
    ])
      .then(([results, jobs]) => {
        if (cancelled) return;
        setAllResults(results.filter((r) => r.status === "ready"));
        setAnnotationJobs(jobs);
      })
      .catch(() => { /* source options are optional */ });
    return () => { cancelled = true; };
  }, [datasetId, project.id, sourceReload]);

  const ensureResult = async (): Promise<ResultSet> => {
    if (resultMode === "existing") {
      const rs = resultSets.find((r) => r.id === resultSetId);
      if (!rs) throw new Error("请选择一个已就绪的结果集");
      return rs;
    }
    if (!resultName.trim()) throw new Error("请填写结果集名称");
    const sid = sessionId || undefined;
    let rs: ResultSet;
    if (providerType === "upload") {
      if (!resultFile) throw new Error("请选择结果文件（JSONL 或 CSV）");
      const form = new FormData();
      form.append("project_id", project.id);
      form.append("dataset_id", datasetId);
      form.append("name", resultName.trim());
      form.append("task_type", project.task_type);
      form.append("sample_id_field", sampleIdField.trim() || "sample_id");
      form.append("value_field", valueField.trim() || "prediction");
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
      if (resultMetadataFields.trim()) form.append("metadata_fields", resultMetadataFields.trim());
      if (sid) form.append("session_id", sid);
      form.append("file", resultFile);
      rs = await api.uploadResult(form);
    } else if (providerType === "command") {
      if (!command.trim()) throw new Error("请填写执行命令");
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
      const cfg: Record<string, any> = {
        command: command.trim(),
        args,
        env,
        output_file: outputFile.trim() || "predictions.jsonl",
        timeout_seconds: Number(cmdTimeout) || 300,
      };
      if (cmdCwd.trim()) cfg.cwd = cmdCwd.trim();
      rs = await api.createResult({
        project_id: project.id,
        dataset_id: datasetId,
        name: resultName.trim(),
        task_type: project.task_type,
        provider_type: "command",
        provider_config: cfg,
        sample_id_field: sampleIdField.trim() || "sample_id",
        value_field: valueField.trim() || "prediction",
        session_id: sid,
      });
    } else {
      if (!httpUrl.trim()) throw new Error("请填写 HTTP 接口地址");
      let headers: Record<string, string>;
      try {
        const parsed = JSON.parse(httpHeadersText || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("headers 必须是 JSON 对象");
        headers = Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, String(v)]));
      } catch (err: any) {
        throw new Error(`headers JSON 无效：${err?.message || err}`);
      }
      const cfg: Record<string, any> = {
        url: httpUrl.trim(),
        mode: httpMode,
        headers,
        concurrency: Number(httpConcurrency) || 4,
        timeout_seconds: Number(httpTimeout) || 60,
        retries: Number(httpRetries) || 0,
      };
      if (httpApiKeyEnv.trim()) cfg.api_key_env = httpApiKeyEnv.trim();
      if (httpMode === "per_sample" && httpResponseField.trim()) cfg.response_field = httpResponseField.trim();
      rs = await api.createResult({
        project_id: project.id,
        dataset_id: datasetId,
        name: resultName.trim(),
        task_type: project.task_type,
        provider_type: "http",
        provider_config: cfg,
        sample_id_field: sampleIdField.trim() || "sample_id",
        value_field: valueField.trim() || "prediction",
        session_id: sid,
      });
    }

    let current = rs;
    while (mountedRef.current && current.status !== "ready" && current.status !== "failed") {
      await sleep(700);
      if (!mountedRef.current) throw new Error("操作已取消");
      current = await api.result(rs.id);
    }
    if (current.status === "failed") {
      throw new Error(current.error || "结果集准备失败");
    }
    if (current.status !== "ready") throw new Error("结果集准备被中断");
    return current;
  };

  const prepareResult = async () => {
    if (!dataset) {
      setStepError("请先选择数据集");
      return;
    }
    setStepError(null);
    setPreparing(true);
    try {
      const rs = await ensureResult();
      setPreparedResult(rs);
      setResultSets((prev) => [rs, ...prev.filter((r) => r.id !== rs.id)]);
      setResultSetId(rs.id);
      setStep(2);
    } catch (err: any) {
      setStepError(err?.message || "准备结果集失败");
    } finally {
      if (mountedRef.current) setPreparing(false);
    }
  };

  const submitRun = async () => {
    if (!preparedResult) {
      setStepError("结果集尚未准备完成");
      return;
    }
    setStepError(null);
    let specs;
    let combination;
    try {
      specs = isCombination ? [] : metricFormToSpecs(project.task_type, metricForm);
      combination = isCombination ? { dimensions: dimensionsToPayload(project.task_type, dimensions, availableSlices) } : undefined;
    } catch (err: any) {
      setStepError(err?.message || "指标配置无效");
      return;
    }
    setSubmitting(true);
    try {
      const run = await api.createRun({
        project_id: project.id,
        dataset_id: datasetId,
        result_set_id: preparedResult.id,
        name: runName.trim() || undefined,
        metric_specs: specs,
        combination,
        slice_fields: sliceFields.filter((field) => availableSlices.includes(field)),
        session_id: sessionId || undefined,
      });
      onCreated(run);
    } catch (err: any) {
      setStepError(err?.message || "发起评测失败");
      setSubmitting(false);
    }
  };

  const toggleSlice = (field: string) => {
    setSliceFields((prev) => (prev.includes(field) ? prev.filter((f) => f !== field) : [...prev, field]));
  };

  return (
    <>
    <Modal
      title="新建评测运行"
      subtitle={`${project.name} · ${TASK_LABELS[project.task_type]}任务`}
      onClose={onClose}
      ariaLabel="新建评测运行"
      size="lg"
    >
      <div className="wizard">
        <div className="wizard-steps">
          <div className={`wizard-step ${step === 1 ? "active" : "done"}`}>
            <span className="wizard-num">{step > 1 ? <Check size={14} /> : "1"}</span>
            <div>
              <strong>数据与结果</strong>
              <em>选择数据集，提供预测结果</em>
            </div>
          </div>
          <div className="wizard-line" />
          <div className={`wizard-step ${step === 2 ? "active" : ""}`}>
            <span className="wizard-num">2</span>
            <div>
              <strong>指标与分桶</strong>
              <em>配置指标或维度并开始评测</em>
            </div>
          </div>
        </div>

        {step === 1 && (
          <div className="form-stack">
            {datasets.length === 0 ? (
              <ErrorBox>当前项目还没有数据集。请先关闭本窗口，在右侧「业务配置」中上传数据集。</ErrorBox>
            ) : (
              <>
                <Field label="数据集" required hint={dataset ? `${dataset.row_count} 条样本 · 可用分桶字段：${dataset.metadata_available.join("、") || "无"}` : undefined}>
                  <select className="select" value={datasetId} onChange={(e) => setDatasetId(e.target.value)} disabled={preparing}>
                    {datasets.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                </Field>

                <div className="field">
                  <span className="field-label">预测结果来源</span>
                  <div className="segmented">
                    <button
                      type="button"
                      className={resultMode === "existing" ? "active" : ""}
                      onClick={() => setResultMode("existing")}
                      disabled={preparing}
                    >
                      使用已有结果集
                    </button>
                    <button
                      type="button"
                      className={resultMode === "new" ? "active" : ""}
                      onClick={() => setResultMode("new")}
                      disabled={preparing}
                    >
                      新建结果来源
                    </button>
                  </div>
                </div>

                {resultMode === "existing" ? (
                  loadingResults ? (
                    <div className="loading-row"><Spinner size={16} /> 正在加载结果集…</div>
                  ) : resultSets.length === 0 ? (
                    <InfoBox>该数据集还没有就绪的结果集，请切换到「新建结果来源」创建。</InfoBox>
                  ) : (
                    <Field label="选择结果集" required>
                      <select className="select" value={resultSetId} onChange={(e) => setResultSetId(e.target.value)} disabled={preparing}>
                        {resultSets.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.name} · {r.row_count} 行 · 匹配 {r.summary?.matched ?? "—"}
                          </option>
                        ))}
                      </select>
                    </Field>
                  )
                ) : (
                  <>
                    <div className="form-grid three">
                      <Field label="结果集名称" required>
                        <input
                          className="input"
                          value={resultName}
                          onChange={(e) => setResultName(e.target.value)}
                          placeholder="例如：候选 v2.0 预测"
                          disabled={preparing}
                        />
                      </Field>
                      <Field label="样本 ID 字段">
                        <input className="input mono-input" value={sampleIdField} onChange={(e) => setSampleIdField(e.target.value)} disabled={preparing} />
                      </Field>
                      <Field label="预测值字段">
                        <input className="input mono-input" value={valueField} onChange={(e) => setValueField(e.target.value)} disabled={preparing} />
                      </Field>
                    </div>

                    <div className="provider-tabs">
                      <button type="button" className={providerType === "upload" ? "active" : ""} onClick={() => setProviderType("upload")} disabled={preparing}>
                        <FileUp size={15} /> 上传文件
                      </button>
                      {project.task_type !== "agent" && <>
                        <button type="button" className={providerType === "command" ? "active" : ""} onClick={() => setProviderType("command")} disabled={preparing}>
                          <Terminal size={15} /> 本机命令
                        </button>
                        <button type="button" className={providerType === "http" ? "active" : ""} onClick={() => setProviderType("http")} disabled={preparing}>
                          <Globe size={15} /> HTTP 接口
                        </button>
                      </>}
                      {project.task_type === "agent" && <span className="field-hint">仅上传离线轨迹，不执行或重放工具</span>}
                    </div>

                    {providerType === "upload" && (
                      <div className="provider-panel">
                        <input
                          ref={resultFileRef}
                          type="file"
                          accept=".jsonl,.json,.csv"
                          hidden
                          onChange={(e) => setResultFile(e.target.files?.[0] || null)}
                        />
                        <button type="button" className="dropzone compact" disabled={preparing} onClick={() => resultFileRef.current?.click()}>
                          {resultFile ? (
                            <>
                              <FileUp size={20} />
                              <strong>{resultFile.name}</strong>
                              <span>{(resultFile.size / 1024).toFixed(1)} KB · 点击重新选择</span>
                            </>
                          ) : (
                            <>
                              <FileUp size={20} />
                              <strong>选择预测结果文件（JSONL / CSV / JSON）</strong>
                              <span>每行包含样本 ID 与预测值字段</span>
                            </>
                          )}
                        </button>
                        <div className="field-hint standalone">{TASK_DATASET_HINT[project.task_type]}</div>
                        <details className="detail-details">
                          <summary>对象预测映射（可选，适合 RFQ 等多字段输出）</summary>
                          <div className="form-stack">
                            <Field label="对象字段映射（JSON）" hint='留空使用上方单字段。对象映射如 {"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}；数组如 ["title","quantity"] 按同名取值。'>
                              <textarea className="textarea mono-input" rows={2} value={valueFieldsText} onChange={(e) => setValueFieldsText(e.target.value)} disabled={preparing} spellCheck={false} placeholder='{"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}' />
                            </Field>
                            <Field label="结果附加 metadata 字段" hint="逗号分隔，如 elapsed,http_code,retries；这些列会并入样本 metadata，可用于分桶与维度范围。">
                              <input className="input mono-input" value={resultMetadataFields} onChange={(e) => setResultMetadataFields(e.target.value)} disabled={preparing} placeholder="elapsed,http_code,retries" />
                            </Field>
                          </div>
                        </details>
                      </div>
                    )}

                    {providerType === "command" && (
                      <div className="provider-panel">
                        <InfoBox>
                          平台会在结果工作目录执行命令，不经过 shell；并注入环境变量 <code>EVAL_DATASET_PATH</code>（标准化数据集 JSONL）、
                          <code>EVAL_OUTPUT_PATH</code>（默认输出到 predictions.jsonl）与 <code>EVAL_WORKSPACE</code>。命令参数中也可使用{" "}
                          <code>{"{dataset_path}"}</code>、<code>{"{output_path}"}</code> 占位符。
                        </InfoBox>
                        <div className="form-grid two">
                          <Field label="执行命令" required hint="例如 python3 / node / 可执行脚本绝对路径">
                            <input className="input mono-input" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="python3" disabled={preparing} />
                          </Field>
                          <Field label="输出文件名" hint="位于结果工作目录下">
                            <input className="input mono-input" value={outputFile} onChange={(e) => setOutputFile(e.target.value)} disabled={preparing} />
                          </Field>
                        </div>
                        <Field label="命令参数（JSON 数组）" required hint='例如 ["predict.py", "--model", "v2"]；留空则无参数'>
                          <textarea className="textarea mono-input" rows={2} value={argsText} onChange={(e) => setArgsText(e.target.value)} disabled={preparing} spellCheck={false} />
                        </Field>
                        <div className="form-grid three">
                          <Field label="工作目录（可选）" hint="相对结果工作目录或绝对路径">
                            <input className="input mono-input" value={cmdCwd} onChange={(e) => setCmdCwd(e.target.value)} placeholder="留空使用结果工作目录" disabled={preparing} />
                          </Field>
                          <Field label="超时（秒）">
                            <input className="input" type="number" min={1} value={cmdTimeout} onChange={(e) => setCmdTimeout(e.target.value)} disabled={preparing} />
                          </Field>
                          <Field label="额外环境变量（JSON）">
                            <input className="input mono-input" value={cmdEnvText} onChange={(e) => setCmdEnvText(e.target.value)} disabled={preparing} />
                          </Field>
                        </div>
                      </div>
                    )}

                    {providerType === "http" && (
                      <div className="provider-panel">
                        <InfoBox>
                          <strong>batch 模式</strong>：POST <code>{'{"dataset_id", "samples": [{"sample_id","label","metadata","record"}]}'}</code>，返回结果数组或{" "}
                          <code>{'{"results": [...]}'}</code>。<br />
                          <strong>per_sample 模式</strong>：逐条 POST <code>{'{"sample_id","label","metadata","record"}'}</code>，响应为 JSON 值或{" "}
                          <code>{'{"prediction": ...}'}</code> 对象；支持并发、超时与重试。headers 支持 <code>{"${ENV_VAR}"}</code> 引用环境变量。
                        </InfoBox>
                        <div className="form-grid two">
                          <Field label="接口地址" required>
                            <input className="input mono-input" value={httpUrl} onChange={(e) => setHttpUrl(e.target.value)} placeholder="http://127.0.0.1:9000/predict" disabled={preparing} />
                          </Field>
                          <Field label="调用模式">
                            <select className="select" value={httpMode} onChange={(e) => setHttpMode(e.target.value as "batch" | "per_sample")} disabled={preparing}>
                              <option value="per_sample">per_sample（逐条调用）</option>
                              <option value="batch">batch（整批调用）</option>
                            </select>
                          </Field>
                        </div>
                        <div className="form-grid three">
                          {httpMode === "per_sample" && (
                            <Field label="响应字段名" hint="逐条响应中取值字段，缺省 prediction">
                              <input className="input mono-input" value={httpResponseField} onChange={(e) => setHttpResponseField(e.target.value)} disabled={preparing} />
                            </Field>
                          )}
                          <Field label="并发数">
                            <input className="input" type="number" min={1} max={32} value={httpConcurrency} onChange={(e) => setHttpConcurrency(e.target.value)} disabled={preparing} />
                          </Field>
                          <Field label="超时（秒）">
                            <input className="input" type="number" min={1} value={httpTimeout} onChange={(e) => setHttpTimeout(e.target.value)} disabled={preparing} />
                          </Field>
                          <Field label="失败重试次数">
                            <input className="input" type="number" min={0} max={5} value={httpRetries} onChange={(e) => setHttpRetries(e.target.value)} disabled={preparing} />
                          </Field>
                          <Field label="密钥环境变量名（可选）" hint="读取后作为 Bearer Token">
                            <input className="input mono-input" value={httpApiKeyEnv} onChange={(e) => setHttpApiKeyEnv(e.target.value)} placeholder="ALGO_API_KEY" disabled={preparing} />
                          </Field>
                        </div>
                        <Field label="自定义 Headers（JSON 对象）">
                          <textarea className="textarea mono-input" rows={2} value={httpHeadersText} onChange={(e) => setHttpHeadersText(e.target.value)} disabled={preparing} spellCheck={false} />
                        </Field>
                      </div>
                    )}
                  </>
                )}
              </>
            )}

            {stepError && <ErrorBox>{stepError}</ErrorBox>}
            <div className="modal-actions">
              <button className="btn btn-ghost" onClick={onClose} disabled={preparing}>
                取消
              </button>
              <button className="btn btn-primary" onClick={() => void prepareResult()} disabled={preparing || !dataset}>
                {preparing ? <Spinner size={15} /> : <ChevronRight size={16} />}
                {preparing ? "正在准备结果集…" : "准备结果集并继续"}
              </button>
            </div>
          </div>
        )}

        {step === 2 && preparedResult && dataset && (
          <div className="form-stack">
            <div className="run-summary-strip">
              <div className="run-summary-item">
                <span>数据集</span>
                <strong>{dataset.name}</strong>
              </div>
              <div className="run-summary-item">
                <span>结果集</span>
                <strong>{preparedResult.name}</strong>
              </div>
              <div className="run-summary-item">
                <span>行数 / 匹配</span>
                <strong>
                  {preparedResult.row_count} / {preparedResult.summary?.matched ?? "—"}
                </strong>
              </div>
            </div>

            <Field label="运行名称（可选）" hint="留空将自动使用「结果集名称 · 评测」">
              <input
                className="input"
                value={runName}
                onChange={(e) => setRunName(e.target.value)}
                placeholder={`${preparedResult.name} · 评测`}
                disabled={submitting}
              />
            </Field>

            <div className="field">
              <span className="field-label">评测模式</span>
              <div className="segmented" role="group" aria-label="评测模式">
                <button type="button" className={!isCombination ? "active" : ""} aria-pressed={!isCombination} disabled={requiresCombination || submitting} onClick={() => { setEvaluationMode("standard"); setStepError(null); }}>普通评测</button>
                <button type="button" className={isCombination ? "active" : ""} aria-pressed={isCombination} disabled={submitting} onClick={() => { setEvaluationMode("combination"); setStepError(null); }}>组合评估</button>
              </div>
              {requiresCombination && <span className="field-hint">{project.task_type === "structured" ? "结构化任务无参考指标，须使用组合评估（Agent 规则 / 人工评分）。" : "此数据集允许缺少参考值，须使用组合评估。"}</span>}
            </div>
            {isCombination ? <CombinationForm
              task={project.task_type}
              specs={project.metric_specs}
              drafts={dimensions}
              onChange={setDimensions}
              onAdd={() => {
                const draft = newDimension(project.task_type, project.metric_specs, nextDimensionId.current++);
                setDimensions((prev) => [...prev, draft]);
              }}
              metadataFields={availableSlices}
              disabled={submitting}
              sourceOptions={allResults}
              annotationJobs={annotationJobs}
              onCreateJob={() => setShowAnnotationModal(true)}
            /> : <div className="field">
              <span className="field-label">评测指标</span>
              <MetricFormFields task={project.task_type} value={metricForm} onChange={setMetricForm} />
            </div>}

            <div className="field">
              <span className="field-label">{isCombination ? "分桶字段" : "分桶对比字段"}</span>
              {availableSlices.length > 0 ? (
                <div className="chip-select">
                  {availableSlices.map((field) => (
                    <button
                      key={field}
                      type="button"
                      className={`select-chip ${sliceFields.includes(field) ? "active" : ""}`}
                      onClick={() => toggleSlice(field)}
                      disabled={submitting}
                    >
                      {sliceFields.includes(field) ? <Check size={12} /> : null}
                      {field}
                    </button>
                  ))}
                </div>
              ) : (
                <div className="field-hint">该数据集没有可用的 metadata 分桶字段。</div>
              )}
              <span className="field-hint">{isCombination ? "选择后按元数据取值查看各维度结果；组合评估对比展示逐单元回归与晋升门禁。" : "不选则只计算整体指标；选择后可按桶查看指标并在对比中定位差异。"}</span>
            </div>

            {stepError && <ErrorBox>{stepError}</ErrorBox>}
            <div className="modal-actions spread">
              <button className="btn btn-ghost" onClick={() => setStep(1)} disabled={submitting}>
                <ChevronLeft size={16} />
                返回修改
              </button>
              <div className="modal-actions-right">
                <button className="btn btn-ghost" onClick={onClose} disabled={submitting}>
                  取消
                </button>
                <button className="btn btn-primary" onClick={() => void submitRun()} disabled={submitting}>
                  {submitting ? <Spinner size={15} /> : <Play size={15} />}
                  {submitting ? "正在发起评测…" : "开始评测"}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </Modal>
    {showAnnotationModal && dataset && (
      <AnnotationJobModal
        project={project}
        dataset={dataset}
        resultSets={allResults}
        onClose={() => setShowAnnotationModal(false)}
        onChanged={() => setSourceReload((prev) => prev + 1)}
      />
    )}
    </>
  );
}
