import type { MetricSpec, TaskType } from "./types";

export const TASK_LABELS: Record<TaskType, string> = {
  classification: "分类",
  ranking: "排序 / 推荐",
  generation: "文本生成",
  regression: "回归",
  rag: "RAG",
  agent: "Agent（离线）",
  structured: "结构化对象",
};

export const TASK_DESCRIPTIONS: Record<TaskType, string> = {
  classification: "Accuracy / Precision / Recall / F1 / 混淆矩阵",
  ranking: "NDCG@K / MRR / Recall@K / HitRate",
  generation: "Exact Match / Token F1 / LLM Judge",
  regression: "MAE / RMSE / R²",
  rag: "检索 Recall@K / 回答正确性 / 忠实度",
  agent: "任务成功率 / 工具调用与参数匹配（仅离线）",
  structured: "对象输出 · 宽表快照（评判作业评分列）",
};

export const TASK_DATASET_HINT: Record<TaskType, string> = {
  classification: "label 为类别标签；结果文件中 prediction 为预测类别。",
  ranking: "label 为相关 ID 列表（或 {ID: 相关度}）；prediction 为有序 ID 列表（JSON 数组或逗号分隔）。",
  generation: "label 为参考文本（或参考答案数组）；prediction 为生成文本。",
  regression: "label 与 prediction 为数值。",
  rag: "使用 JSONL / JSON：input.question 为问题；label 包含 references、relevant_ids；prediction 包含 answer、retrieved_contexts（按顺序的 id / text 对象数组）。",
  agent: "仅导入 JSONL / JSON 离线轨迹：input.goal 为目标；label 包含 checks（JSON Pointer + eq / exists）和 expected_tool_calls；prediction 包含 status、final_state、tool_calls，不会重放工具。",
  structured: "prediction 为 JSON 对象（如 RFQ 的 {title, description, quantity, quantityUnit}）。可直接上传嵌套 prediction 字段，或用「对象字段映射」把多列拼成对象；elapsed / http_code / retries 等列可并入 metadata。无参考指标，评测须使用评判作业生成宽表快照。",
};

const METRIC_LABELS: Record<string, string> = {
  accuracy: "准确率",
  precision: "精确率",
  recall: "召回率",
  f1: "F1",
  macro_f1: "Macro F1",
  weighted_f1: "Weighted F1",
  micro_f1: "Micro F1",
  exact_match: "Exact Match",
  token_f1: "Token F1",
  llm_judge: "LLM Judge",
  llm_judge_pass_rate: "Judge 通过率",
  mean_score: "平均分",
  pass_rate: "通过率",
  mae: "MAE",
  rmse: "RMSE",
  r2: "R²",
  mrr: "MRR",
  rag_retrieval: "检索召回",
  agent_tools: "工具调用评测",
  rag_correctness: "RAG 回答正确性",
  rag_faithfulness: "RAG 忠实度",
  agent_success: "Agent 任务成功率",
  tool_call_precision: "工具调用精确率",
  tool_call_recall: "工具调用召回率",
  tool_argument_accuracy: "工具参数匹配率",
  tool_error_rate: "工具错误率",
};

export function metricLabel(name: string): string {
  if (METRIC_LABELS[name]) return METRIC_LABELS[name];
  if (name.startsWith("rag_recall@")) return `检索 Recall@${name.split("@")[1]}`;
  const match = name.match(/^(ndcg|recall|hitrate)@(\d+)$/i);
  if (match) return `${match[1].toUpperCase()}@${match[2]}`;
  return name;
}

export function fmtNumber(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (typeof value !== "number") return String(value);
  if (Math.abs(value) >= 1000) return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  if (Number.isInteger(value)) return String(value);
  return value.toFixed(digits);
}

export function fmtSigned(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${fmtNumber(value, digits)}`;
}

export function fmtPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(2)}%`;
}

export function fmtPercentPlain(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function sessionTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  if (sameDay) return fmtTime(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
}

export function groupSessionsByDate<T extends { updated_at: string }>(sessions: T[]): { label: string; items: T[] }[] {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 86400000;
  const buckets: { label: string; items: T[] }[] = [
    { label: "今天", items: [] },
    { label: "昨天", items: [] },
    { label: "近 7 天", items: [] },
    { label: "更早", items: [] },
  ];
  sessions.forEach((s) => {
    const t = new Date(s.updated_at).getTime();
    if (t >= today) buckets[0].items.push(s);
    else if (t >= today - day) buckets[1].items.push(s);
    else if (t >= today - 7 * day) buckets[2].items.push(s);
    else buckets[3].items.push(s);
  });
  return buckets.filter((b) => b.items.length > 0);
}

export function stringifyValue(value: any, pretty = true): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, pretty ? 2 : 0);
  } catch {
    return String(value);
  }
}

export function briefValue(value: any, limit = 120): string {
  if (value === null || value === undefined) return "—";
  const text = typeof value === "string" ? value : stringifyValue(value, false);
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

export function defaultMetricSelection(task: TaskType): MetricSpec[] {
  switch (task) {
    case "classification":
      return [{ type: "classification", params: { average: "macro" } }];
    case "ranking":
      return [{ type: "ranking", params: { k_values: [5, 10] } }];
    case "generation":
      return [{ type: "generation", params: { normalize: true, token_mode: "whitespace" } }];
    case "regression":
      return [{ type: "regression", params: {} }];
    case "rag":
      return [{ type: "rag_retrieval", params: { k_values: [5, 10] } }, { type: "rag_correctness", params: {} }, { type: "rag_faithfulness", params: {} }];
    case "agent":
      return [{ type: "agent_success", params: {} }, { type: "agent_tools", params: {} }];
    case "structured":
      return [];
  }
}

export function primaryMetricName(task: TaskType, metrics: Record<string, number | null>): string | null {
  const names = Object.keys(metrics || {});
  if (task === "agent") return names.includes("agent_success") ? "agent_success" : names.includes("tool_call_recall") ? "tool_call_recall" : names[0] ?? null;
  if (task === "rag") {
    if (names.includes("rag_correctness")) return "rag_correctness";
    const recalls = names.filter((name) => name.startsWith("rag_recall@"));
    if (recalls.length) return recalls.sort((a, b) => Number(b.split("@")[1]) - Number(a.split("@")[1]))[0];
    return names.includes("rag_faithfulness") ? "rag_faithfulness" : names[0] ?? null;
  }
  if (task === "classification") return names.includes("accuracy") ? "accuracy" : names[0] ?? null;
  if (task === "regression") return names.includes("mae") ? "mae" : names[0] ?? null;
  if (task === "ranking") {
    const ndcg = names.filter((n) => /^ndcg@\d+$/.test(n));
    if (ndcg.length) return ndcg.sort((a, b) => Number(b.split("@")[1]) - Number(a.split("@")[1]))[0];
    return names.includes("mrr") ? "mrr" : names[0] ?? null;
  }
  for (const candidate of ["token_f1", "llm_judge", "exact_match"]) {
    if (names.includes(candidate)) return candidate;
  }
  return names[0] ?? null;
}

export function runStatusLabel(status: string): string {
  const map: Record<string, string> = {
    queued: "排队中",
    running: "计算中",
    completed: "已完成",
    failed: "失败",
    ready: "就绪",
    pending: "准备中",
    idle: "空闲",
    starting: "连接中",
    waiting_permission: "等待审批",
    error: "异常",
  };
  return map[status] || status;
}

export function sessionStatusLabel(status: string): string {
  return runStatusLabel(status);
}

export function extractToolContent(content: any): string[] {
  if (!content) return [];
  if (typeof content === "string") return [content];
  if (!Array.isArray(content)) return [];
  const lines: string[] = [];
  for (const item of content) {
    if (!item || typeof item !== "object") continue;
    if (item.type === "content" && item.content?.type === "text" && item.content.text) {
      lines.push(String(item.content.text));
    } else if (item.type === "diff" && item.path) {
      lines.push(`文件变更: ${item.path}`);
    }
  }
  return lines;
}
