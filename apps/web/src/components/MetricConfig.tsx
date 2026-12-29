import { type MetricSpec, type TaskType } from "../types";
import { TASK_DESCRIPTIONS } from "../format";

export interface MetricFormState {
  classification: { enabled: boolean; average: string; positiveLabel: string };
  ranking: { enabled: boolean; kValues: string };
  generation: { enabled: boolean; normalize: boolean; tokenMode: string };
  llm_judge: {
    enabled: boolean;
    passThreshold: string;
    rubric: string;
  };
  regression: { enabled: boolean };
  rag_retrieval: { enabled: boolean; kValues: string };
  rag_correctness: { enabled: boolean; rubric: string };
  rag_faithfulness: { enabled: boolean; rubric: string };
  agent_success: { enabled: boolean };
  agent_tools: { enabled: boolean };
}

export function defaultMetricForm(task: TaskType): MetricFormState {
  return {
    classification: { enabled: task === "classification", average: "macro", positiveLabel: "" },
    ranking: { enabled: task === "ranking", kValues: "5, 10" },
    generation: { enabled: task === "generation", normalize: true, tokenMode: "whitespace" },
    llm_judge: {
      enabled: false,
      passThreshold: "8",
      rubric: "",
    },
    regression: { enabled: task === "regression" },
    rag_retrieval: { enabled: task === "rag", kValues: "5, 10" },
    rag_correctness: { enabled: task === "rag", rubric: "" },
    rag_faithfulness: { enabled: task === "rag", rubric: "" },
    agent_success: { enabled: task === "agent" },
    agent_tools: { enabled: task === "agent" },
  };
}

export function metricFormFromSpecs(task: TaskType, specs: MetricSpec[] | undefined | null): MetricFormState {
  const form = defaultMetricForm(task);
  if (!specs || specs.length === 0) return form;
  form.classification.enabled = false;
  form.ranking.enabled = false;
  form.generation.enabled = false;
  form.llm_judge.enabled = false;
  form.regression.enabled = false;
  form.rag_retrieval.enabled = false;
  form.rag_correctness.enabled = false;
  form.rag_faithfulness.enabled = false;
  form.agent_success.enabled = false;
  form.agent_tools.enabled = false;
  let matched = false;
  for (const spec of specs) {
    const params = spec.params || {};
    if (spec.type === "classification") {
      form.classification.enabled = true;
      form.classification.average = String(params.average || "macro");
      form.classification.positiveLabel =
        params.positive_label !== null && params.positive_label !== undefined ? String(params.positive_label) : "";
      matched = true;
    } else if (spec.type === "ranking") {
      form.ranking.enabled = true;
      const ks = Array.isArray(params.k_values) && params.k_values.length ? params.k_values : [5, 10];
      form.ranking.kValues = ks.join(", ");
      matched = true;
    } else if (spec.type === "generation") {
      form.generation.enabled = true;
      form.generation.normalize = params.normalize !== false;
      form.generation.tokenMode = String(params.token_mode || "whitespace");
      matched = true;
    } else if (spec.type === "llm_judge") {
      form.llm_judge.enabled = true;
      form.llm_judge.passThreshold =
        params.pass_threshold !== undefined && params.pass_threshold !== null ? String(params.pass_threshold) : "8";
      form.llm_judge.rubric = String(params.rubric || "");
      matched = true;
    } else if (spec.type === "regression") {
      form.regression.enabled = true;
      matched = true;
    } else if (spec.type === "rag_retrieval") {
      form.rag_retrieval = { enabled: true, kValues: (params.k_values || [5, 10]).join(", ") };
      matched = true;
    } else if (spec.type === "rag_correctness" || spec.type === "rag_faithfulness") {
      form[spec.type] = { enabled: true, rubric: String(params.rubric || "") };
      matched = true;
    } else if (spec.type === "agent_success" || spec.type === "agent_tools") {
      form[spec.type].enabled = true;
      matched = true;
    }
  }
  if (!matched) return defaultMetricForm(task);
  return form;
}

export function metricFormToSpecs(task: TaskType, form: MetricFormState): MetricSpec[] {
  if (task === "structured") return [];
  const specs: MetricSpec[] = [];
  if (task === "classification" && form.classification.enabled) {
    const average = form.classification.average;
    const positive = form.classification.positiveLabel.trim();
    if (average === "binary" && !positive) {
      throw new Error("分类指标选择 binary 时必须填写正类标签");
    }
    const params: Record<string, any> = { average };
    if (positive) params.positive_label = positive;
    specs.push({ type: "classification", params });
  }
  if (task === "ranking" && form.ranking.enabled) {
    const parts = form.ranking.kValues
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const ks = Array.from(new Set(parts.map((p) => Number(p)))).sort((a, b) => a - b);
    if (!ks.length || ks.some((k) => !Number.isInteger(k) || k <= 0)) {
      throw new Error("排序 K 值需为逗号分隔的正整数，例如 5, 10");
    }
    specs.push({ type: "ranking", params: { k_values: ks } });
  }
  if (task === "generation" && form.generation.enabled) {
    specs.push({
      type: "generation",
      params: { normalize: form.generation.normalize, token_mode: form.generation.tokenMode },
    });
  }
  if (task === "generation" && form.llm_judge.enabled) {
    const params: Record<string, any> = { transport: "acp", agent_profile_id: "qoder" };
    if (form.llm_judge.passThreshold.trim()) {
      const threshold = Number(form.llm_judge.passThreshold);
      if (!Number.isFinite(threshold)) throw new Error("LLM Judge 通过阈值必须是数字");
      params.pass_threshold = threshold;
    }
    if (form.llm_judge.rubric.trim()) params.rubric = form.llm_judge.rubric.trim();
    specs.push({ type: "llm_judge", params });
  }
  if (task === "regression" && form.regression.enabled) {
    specs.push({ type: "regression", params: {} });
  }
  if (task === "rag") {
    if (form.rag_retrieval.enabled) {
      const ks = Array.from(new Set(form.rag_retrieval.kValues.split(/[,，\s]+/).filter(Boolean).map(Number))).sort((a, b) => a - b);
      if (!ks.length || ks.some((k) => !Number.isInteger(k) || k <= 0)) throw new Error("检索 K 值必须是正整数，例如 5, 10");
      specs.push({ type: "rag_retrieval", params: { k_values: ks } });
    }
    for (const type of ["rag_correctness", "rag_faithfulness"] as const) {
      if (form[type].enabled) specs.push({ type, params: { rubric: form[type].rubric.trim() } });
    }
  }
  if (task === "agent") {
    for (const type of ["agent_success", "agent_tools"] as const) {
      if (form[type].enabled) specs.push({ type, params: {} });
    }
  }
  if (!specs.length) throw new Error("至少选择一个指标");
  return specs;
}

export function MetricFormFields({
  task,
  value,
  onChange,
}: {
  task: TaskType;
  value: MetricFormState;
  onChange: (next: MetricFormState) => void;
}) {
  const patch = <K extends keyof MetricFormState>(key: K, part: Partial<MetricFormState[K]>) =>
    onChange({ ...value, [key]: { ...value[key], ...part } });

  return (
    <div className="metric-form">
      <div className="metric-form-head">
        <span className="metric-form-current">{TASK_DESCRIPTIONS[task]}</span>
      </div>

      {task === "structured" && (
        <p className="field-hint">结构化任务没有参考指标插件；评测在阶段③通过评判作业产出评分列，形成宽表快照。</p>
      )}

      {task === "classification" && (
        <div className={`option-card ${value.classification.enabled ? "checked" : ""}`}>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.classification.enabled}
              onChange={(e) => patch("classification", { enabled: e.target.checked })}
            />
            <span>
              <strong>分类指标</strong>
              <em>Accuracy、Precision、Recall、F1、混淆矩阵</em>
            </span>
          </label>
          {value.classification.enabled && (
            <div className="form-grid two">
              <label className="field">
                <span className="field-label">平均方式</span>
                <select
                  className="select"
                  value={value.classification.average}
                  onChange={(e) => patch("classification", { average: e.target.value })}
                >
                  <option value="macro">Macro（宏平均）</option>
                  <option value="weighted">Weighted（加权）</option>
                  <option value="micro">Micro（微平均）</option>
                  <option value="binary">Binary（正类）</option>
                </select>
              </label>
              <label className="field">
                <span className="field-label">正类标签（可选）</span>
                <input
                  className="input"
                  value={value.classification.positiveLabel}
                  placeholder="binary 时必填，如 退款"
                  onChange={(e) => patch("classification", { positiveLabel: e.target.value })}
                />
              </label>
            </div>
          )}
        </div>
      )}

      {task === "ranking" && (
        <div className={`option-card ${value.ranking.enabled ? "checked" : ""}`}>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.ranking.enabled}
              onChange={(e) => patch("ranking", { enabled: e.target.checked })}
            />
            <span>
              <strong>排序指标</strong>
              <em>NDCG@K、MRR、Recall@K、HitRate</em>
            </span>
          </label>
          {value.ranking.enabled && (
            <div className="form-grid two">
              <label className="field">
                <span className="field-label">K 值列表</span>
                <input
                  className="input"
                  value={value.ranking.kValues}
                  placeholder="5, 10"
                  onChange={(e) => patch("ranking", { kValues: e.target.value })}
                />
                <span className="field-hint">逗号分隔的正整数，例如 5, 10, 20</span>
              </label>
            </div>
          )}
        </div>
      )}

      {task === "generation" && (
        <>
          <div className={`option-card ${value.generation.enabled ? "checked" : ""}`}>
            <label className="check-row">
              <input
                type="checkbox"
                checked={value.generation.enabled}
                onChange={(e) => patch("generation", { enabled: e.target.checked })}
              />
              <span>
                <strong>文本匹配指标</strong>
                <em>Exact Match 与 Token F1</em>
              </span>
            </label>
            {value.generation.enabled && (
              <div className="form-grid two">
                <label className="field">
                  <span className="field-label">分词方式</span>
                  <select
                    className="select"
                    value={value.generation.tokenMode}
                    onChange={(e) => patch("generation", { tokenMode: e.target.value })}
                  >
                    <option value="whitespace">Whitespace（按空格）</option>
                    <option value="char">Char（按字符，适合中文）</option>
                  </select>
                </label>
                <label className="check-row inline">
                  <input
                    type="checkbox"
                    checked={value.generation.normalize}
                    onChange={(e) => patch("generation", { normalize: e.target.checked })}
                  />
                  <span>
                    <strong>文本归一化</strong>
                    <em>转小写、去标点、合并空白</em>
                  </span>
                </label>
              </div>
            )}
          </div>
          <div className={`option-card ${value.llm_judge.enabled ? "checked" : ""}`}>
            <label className="check-row">
              <input
                type="checkbox"
                checked={value.llm_judge.enabled}
                onChange={(e) => patch("llm_judge", { enabled: e.target.checked })}
              />
              <span>
                <strong>LLM Judge</strong>
                <em>通过本地 Qoder ACP 独立裁判会话打分</em>
              </span>
            </label>
            {value.llm_judge.enabled && (
              <>
                <div className="form-grid two">
                  <div className="field">
                    <span className="field-label">裁判 Agent</span>
                    <span>Qoder CLI · ACP</span>
                    <span className="field-hint">复用 Agent 页面中的 Qoder 配置及本机登录态，无需单独的 LLM Key。</span>
                  </div>
                  <label className="field">
                    <span className="field-label">通过阈值</span>
                    <input
                      className="input"
                      value={value.llm_judge.passThreshold}
                      placeholder="8"
                      onChange={(e) => patch("llm_judge", { passThreshold: e.target.value })}
                    />
                  </label>
                </div>
                <label className="field">
                  <span className="field-label">评分标准（Rubric）</span>
                  <textarea
                    className="textarea"
                    rows={2}
                    value={value.llm_judge.rubric}
                    placeholder="留空使用默认标准：事实正确性、完整性和表达清晰度"
                    onChange={(e) => patch("llm_judge", { rubric: e.target.value })}
                  />
                </label>
                <p className="field-hint">
                  已认证的裁判进程会跨评测复用，每条样本仍创建独立会话，不复用业务对话。首次连接或失效时需要认证；服务重启会清空连接池。准备示例不启动裁判，评分可能消耗 Qoder 额度。
                </p>
              </>
            )}
          </div>
        </>
      )}

      {task === "rag" && (
        <>
          <div className={`option-card ${value.rag_retrieval.enabled ? "checked" : ""}`}>
            <label className="check-row">
              <input type="checkbox" checked={value.rag_retrieval.enabled} onChange={(e) => patch("rag_retrieval", { enabled: e.target.checked })} />
              <span><strong>检索召回</strong><em>按标注 ID 计算 Recall@K，不调用模型</em></span>
            </label>
            {value.rag_retrieval.enabled && <label className="field"><span className="field-label">检索 K 值</span><input className="input" value={value.rag_retrieval.kValues} onChange={(e) => patch("rag_retrieval", { kValues: e.target.value })} /></label>}
          </div>
          {([["rag_correctness", "回答正确性", "根据问题与参考答案判断"], ["rag_faithfulness", "忠实度", "仅根据实际检索文本判断证据支持"]] as const).map(([key, label, hint]) => (
            <div key={key} className={`option-card ${value[key].enabled ? "checked" : ""}`}>
              <label className="check-row">
                <input type="checkbox" checked={value[key].enabled} onChange={(e) => patch(key, { enabled: e.target.checked })} />
                <span><strong>{label}</strong><em>{hint} · Qoder ACP · 默认 0–10 分</em></span>
              </label>
              {value[key].enabled && <label className="field"><span className="field-label">{label}评分标准（Rubric）</span><textarea className="textarea" rows={2} value={value[key].rubric} onChange={(e) => patch(key, { rubric: e.target.value })} placeholder="留空使用该指标的默认标准" /></label>}
            </div>
          ))}
          <p className="field-hint">只有发起执行才调用裁判，每个启用的评分指标可能消耗 Qoder 额度；缺少参考答案或检索文本时不编造分数，不自动重发评分。</p>
        </>
      )}
      {task === "agent" && (
        <>
          {([["agent_success", "任务成功校验", "完成状态与全部 JSON Pointer 成功条件同时满足"], ["agent_tools", "工具调用评测", "名称与参数子集一对一匹配，不要求相同执行顺序"]] as const).map(([key, label, hint]) => (
            <div key={key} className={`option-card ${value[key].enabled ? "checked" : ""}`}>
              <label className="check-row"><input type="checkbox" checked={value[key].enabled} onChange={(e) => patch(key, { enabled: e.target.checked })} /><span><strong>{label}</strong><em>{hint}</em></span></label>
            </div>
          ))}
          <p className="field-hint">只校验上传的最终状态快照和离线轨迹，不重放工具，也不访问真实业务系统；缺失、无效、失败、超时计入任务成功率分母。工具评测需提供 expected_tool_calls。</p>
        </>
      )}
      {task === "regression" && (
        <div className={`option-card ${value.regression.enabled ? "checked" : ""}`}>
          <label className="check-row">
            <input
              type="checkbox"
              checked={value.regression.enabled}
              onChange={(e) => patch("regression", { enabled: e.target.checked })}
            />
            <span>
              <strong>回归指标</strong>
              <em>MAE、RMSE、R²</em>
            </span>
          </label>
        </div>
      )}
    </div>
  );
}