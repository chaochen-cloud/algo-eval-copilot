import { memo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Brain,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  Database,
  Download,
  FileText,
  FlaskConical,
  Info,
  ListChecks,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Wrench,
  XCircle,
} from "lucide-react";
import type { EvalRun, SessionEvent, SessionInfo } from "../types";
import {
  briefValue,
  extractToolContent,
  fmtNumber,
  fmtShortDate,
  fmtTime,
  metricLabel,
  primaryMetricName,
  runStatusLabel,
  stringifyValue,
} from "../format";
import Markdown from "./Markdown";
import { LogoMark, Spinner, statusTone } from "./ui";

export type TimelineItem =
  | { kind: "user"; key: string; text: string; at: string }
  | { kind: "agent"; key: string; messageId: string; text: string; at: string }
  | { kind: "thought"; key: string; messageId: string; text: string; at: string }
  | {
      kind: "tool";
      key: string;
      toolCallId: string;
      title: string;
      toolKind?: string;
      status: string;
      content?: any;
      rawInput?: any;
      rawOutput?: any;
      locations?: any;
      at: string;
    }
  | { kind: "permission"; key: string; requestId: string; toolCall: any; options: any[]; decision?: string; auto?: boolean; at: string }
  | { kind: "run"; key: string; run: EvalRun; at: string }
  | { kind: "execution"; key: string; executionId: string; status: string; total: number; processed: number; succeeded: number; failed: number; error?: string | null; at: string }
  | { kind: "report"; key: string; report: any; at: string }
  | { kind: "result"; key: string; data: any; at: string }
  | { kind: "notice"; key: string; text: string; level: string; at: string }
  | { kind: "error"; key: string; text: string; at: string }
  | { kind: "plan"; key: string; entries: any[]; at: string };

export function buildTimeline(events: SessionEvent[]): TimelineItem[] {
  const items: TimelineItem[] = [];
  const toolMap = new Map<string, number>();
  const permMap = new Map<string, number>();
  const runMap = new Map<string, number>();
  const resultMap = new Map<string, number>();
  const executionMap = new Map<string, number>();

  for (const ev of events) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "user_message": {
        items.push({ kind: "user", key: `e${ev.seq}`, text: String(p.text ?? ""), at: ev.created_at });
        break;
      }
      case "agent_message_delta": {
        const last = items[items.length - 1];
        if (last && last.kind === "agent" && last.messageId === p.message_id) {
          items[items.length - 1] = { ...last, text: last.text + String(p.text ?? "") };
        } else {
          items.push({
            kind: "agent",
            key: `e${ev.seq}`,
            messageId: String(p.message_id ?? ev.seq),
            text: String(p.text ?? ""),
            at: ev.created_at,
          });
        }
        break;
      }
      case "agent_thought_delta": {
        const last = items[items.length - 1];
        if (last && last.kind === "thought" && last.messageId === p.message_id) {
          items[items.length - 1] = { ...last, text: last.text + String(p.text ?? "") };
        } else {
          items.push({
            kind: "thought",
            key: `e${ev.seq}`,
            messageId: String(p.message_id ?? ev.seq),
            text: String(p.text ?? ""),
            at: ev.created_at,
          });
        }
        break;
      }
      case "tool_call": {
        const id = String(p.tool_call_id || `tool_${ev.seq}`);
        const item: TimelineItem = {
          kind: "tool",
          key: `tool-${id}`,
          toolCallId: id,
          title: p.title || "工具调用",
          toolKind: p.kind,
          status: p.status || "in_progress",
          content: p.content,
          rawInput: p.raw_input,
          rawOutput: p.raw_output,
          locations: p.locations,
          at: ev.created_at,
        };
        const existing = toolMap.get(id);
        if (existing !== undefined) items[existing] = item;
        else {
          toolMap.set(id, items.length);
          items.push(item);
        }
        break;
      }
      case "tool_call_update": {
        const id = String(p.tool_call_id || "");
        if (!id) break;
        const existing = toolMap.get(id);
        if (existing !== undefined && items[existing].kind === "tool") {
          const cur = items[existing] as Extract<TimelineItem, { kind: "tool" }>;
          items[existing] = {
            ...cur,
            title: p.title ?? cur.title,
            toolKind: p.kind ?? cur.toolKind,
            status: p.status ?? cur.status,
            content: p.content !== undefined ? p.content : cur.content,
            rawInput: p.raw_input !== undefined ? p.raw_input : cur.rawInput,
            rawOutput: p.raw_output !== undefined ? p.raw_output : cur.rawOutput,
            locations: p.locations !== undefined ? p.locations : cur.locations,
          };
        } else {
          const item: TimelineItem = {
            kind: "tool",
            key: `tool-${id}`,
            toolCallId: id,
            title: p.title || "工具调用",
            toolKind: p.kind,
            status: p.status || "completed",
            content: p.content,
            rawInput: p.raw_input,
            rawOutput: p.raw_output,
            locations: p.locations,
            at: ev.created_at,
          };
          toolMap.set(id, items.length);
          items.push(item);
        }
        break;
      }
      case "permission_request": {
        const rid = String(p.request_id || ev.seq);
        const item: TimelineItem = {
          kind: "permission",
          key: `perm-${rid}`,
          requestId: rid,
          toolCall: p.tool_call || {},
          options: Array.isArray(p.options) ? p.options : [],
          at: ev.created_at,
        };
        permMap.set(rid, items.length);
        items.push(item);
        break;
      }
      case "permission_resolved": {
        const rid = String(p.request_id || "");
        const idx = permMap.get(rid);
        if (idx !== undefined && items[idx].kind === "permission") {
          const cur = items[idx] as Extract<TimelineItem, { kind: "permission" }>;
          items[idx] = { ...cur, decision: String(p.decision || ""), auto: !!p.auto };
        }
        break;
      }
      case "eval.run": {
        const rid = String(p.id || "");
        if (!rid) break;
        const run = p as EvalRun;
        const idx = runMap.get(rid);
        if (idx !== undefined) {
          items[idx] = { kind: "run", key: `run-${rid}`, run, at: ev.created_at };
        } else {
          runMap.set(rid, items.length);
          items.push({ kind: "run", key: `run-${rid}`, run, at: ev.created_at });
        }
        break;
      }
      case "execution.status":
      case "execution.progress": {
        const eid = String(p.execution_id || "");
        if (!eid) break;
        const idx = executionMap.get(eid);
        const prev = idx !== undefined ? (items[idx] as Extract<TimelineItem, { kind: "execution" }>) : null;
        const item: TimelineItem = {
          kind: "execution",
          key: `exe-${eid}`,
          executionId: eid,
          status: String(p.status ?? prev?.status ?? "running"),
          total: Number(p.total ?? prev?.total ?? 0),
          processed: Number(p.processed ?? prev?.processed ?? 0),
          succeeded: Number(p.succeeded ?? prev?.succeeded ?? 0),
          failed: Number(p.failed ?? prev?.failed ?? 0),
          error: p.error !== undefined ? p.error : prev?.error ?? null,
          at: ev.created_at,
        };
        if (idx !== undefined) items[idx] = item;
        else {
          executionMap.set(eid, items.length);
          items.push(item);
        }
        break;
      }
      case "result_set.status": {
        const rid = String(p.result_set_id || "");
        const idx = resultMap.get(rid);
        const data = { ...p, result_set_id: rid };
        if (idx !== undefined) {
          items[idx] = { kind: "result", key: `rs-${rid}`, data, at: ev.created_at };
        } else {
          resultMap.set(rid, items.length);
          items.push({ kind: "result", key: `rs-${rid}`, data, at: ev.created_at });
        }
        break;
      }
      case "report.created": {
        items.push({ kind: "report", key: `rep-${p.report_id}-${ev.seq}`, report: p, at: ev.created_at });
        break;
      }
      case "system_notice": {
        if (p.text) items.push({ kind: "notice", key: `e${ev.seq}`, text: String(p.text), level: String(p.level || "info"), at: ev.created_at });
        break;
      }
      case "error": {
        items.push({ kind: "error", key: `e${ev.seq}`, text: String(p.message || "发生未知错误"), at: ev.created_at });
        break;
      }
      case "plan": {
        if (Array.isArray(p.entries) && p.entries.length) {
          items.push({ kind: "plan", key: `plan-${ev.seq}`, entries: p.entries, at: ev.created_at });
        }
        break;
      }
      default:
        break;
    }
  }
  return items;
}

const TOOL_KIND_LABEL: Record<string, string> = {
  read: "读取",
  edit: "编辑",
  delete: "删除",
  move: "移动",
  search: "搜索",
  execute: "执行",
  think: "思考",
  fetch: "获取",
  other: "工具",
};

function ToolIcon({ kind }: { kind?: string }) {
  if (kind === "execute") return <Terminal size={15} />;
  return <Wrench size={15} />;
}

function ToolCard({ item }: { item: Extract<TimelineItem, { kind: "tool" }> }) {
  const [open, setOpen] = useState(false);
  const lines = extractToolContent(item.content);
  const running = item.status === "pending" || item.status === "in_progress";
  const failed = item.status === "failed" || item.status === "error";
  const hasRaw =
    (item.rawInput !== undefined && item.rawInput !== null) ||
    (item.rawOutput !== undefined && item.rawOutput !== null) ||
    lines.length > 0;
  return (
    <div className={`tool-card ${running ? "is-running" : failed ? "is-failed" : "is-done"}`}>
      <div className="tool-head">
        <div className="tool-icon">
          <ToolIcon kind={item.toolKind} />
        </div>
        <div className="tool-title-wrap">
          <div className="tool-title">{item.title}</div>
          <div className="tool-meta">
            <span>{TOOL_KIND_LABEL[item.toolKind || "other"] || item.toolKind || "工具"}</span>
            <span className="dot-sep">·</span>
            <span>{running ? "执行中" : failed ? "执行失败" : item.status === "completed" ? "已完成" : runStatusLabel(item.status)}</span>
          </div>
        </div>
        <div className="tool-status">
          {running ? <Spinner size={15} /> : failed ? <XCircle size={16} className="text-danger" /> : <CheckCircle2 size={16} className="text-good" />}
        </div>
      </div>
      {lines.length > 0 && (
        <div className="tool-lines">
          {lines.slice(0, 4).map((line, index) => (
            <div key={index} className="tool-line">
              {line.length > 320 ? `${line.slice(0, 320)}…` : line}
            </div>
          ))}
        </div>
      )}
      {hasRaw && (
        <div className="tool-raw-wrap">
          <button className="tool-raw-toggle" onClick={() => setOpen((v) => !v)}>
            <ChevronDown size={14} className={open ? "rotated" : ""} />
            {open ? "收起详情" : "查看输入 / 输出"}
          </button>
          {open && (
            <div className="tool-raw">
              {item.rawInput !== undefined && item.rawInput !== null && (
                <div>
                  <div className="raw-label">输入</div>
                  <pre>{stringifyValue(item.rawInput)}</pre>
                </div>
              )}
              {item.rawOutput !== undefined && item.rawOutput !== null && (
                <div>
                  <div className="raw-label">输出</div>
                  <pre>{stringifyValue(item.rawOutput)}</pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const DECISION_LABEL: Record<string, string> = {
  allow_once: "已允许一次",
  allow_always: "已始终允许",
  reject: "已拒绝",
  cancelled: "已取消",
  expired: "已过期",
};

function PermissionCard({
  item,
  resolving,
  onResolve,
}: {
  item: Extract<TimelineItem, { kind: "permission" }>;
  resolving: boolean;
  onResolve: (requestId: string, decision: "allow_once" | "allow_always" | "reject") => void;
}) {
  const pending = !item.decision;
  const tc = item.toolCall || {};
  const approved = item.decision === "allow_once" || item.decision === "allow_always";
  return (
    <div className={`permission-card ${pending ? "pending" : approved ? "approved" : "rejected"}`}>
      <div className="permission-head">
        <div className="permission-icon">{pending ? <ShieldAlert size={19} /> : <ShieldCheck size={19} />}</div>
        <div>
          <div className="permission-title">{pending ? "Agent 请求授权" : `审批结果：${DECISION_LABEL[item.decision || ""] || item.decision}`}</div>
          <div className="permission-sub">
            {tc.title || "需要你确认后才能继续执行"}
            {tc.kind ? ` · ${TOOL_KIND_LABEL[tc.kind] || tc.kind}` : ""}
          </div>
        </div>
      </div>
      {pending && tc.rawInput !== undefined && tc.rawInput !== null && (
        <pre className="permission-input">{stringifyValue(tc.rawInput).slice(0, 700)}</pre>
      )}
      {pending ? (
        <div className="permission-actions">
          <button className="btn btn-primary btn-sm" disabled={resolving} onClick={() => onResolve(item.requestId, "allow_once")}>
            {resolving ? <Spinner size={13} /> : null}
            允许一次
          </button>
          <button className="btn btn-outline btn-sm" disabled={resolving} onClick={() => onResolve(item.requestId, "allow_always")}>
            始终允许
          </button>
          <button className="btn btn-ghost btn-sm btn-danger-text" disabled={resolving} onClick={() => onResolve(item.requestId, "reject")}>
            拒绝
          </button>
        </div>
      ) : (
        <div className="permission-resolved-note">
          {approved ? "已授权，Agent 将继续执行。" : "未授权，Agent 已收到拒绝结果。"}
          {item.auto ? "（自动通过）" : ""}
        </div>
      )}
    </div>
  );
}

function RunCard({
  run,
  onOpen,
  streaming = false,
}: {
  run: EvalRun;
  onOpen: (runId: string) => void;
  streaming?: boolean;
}) {
  const running = run.status === "queued" || run.status === "running";
  const failed = run.status === "failed";
  const combination = run.summary?.combination;
  const primary = combination ? null : primaryMetricName(run.task_type || "generation", run.metrics || {});
  const entries = combination ? [] : Object.entries(run.metrics || {});
  const ordered = primary ? [...entries.filter(([k]) => k === primary), ...entries.filter(([k]) => k !== primary)] : entries;
  return (
    <div className={`run-card status-${run.status}`}>
      <div className="run-card-head">
        <div className={`run-icon ${running ? "running" : failed ? "failed" : "done"}`}>
          {running ? <Spinner size={18} /> : failed ? <XCircle size={19} /> : <FlaskConical size={19} />}
        </div>
        <div className="run-head-text">
          <div className="run-title-row">
            <span className="run-title">{run.name}</span>
            <span className={`run-status-chip tone-${statusTone(run.status)}`}>{runStatusLabel(run.status)}</span>
          </div>
          <div className="run-sub">
            {run.dataset_name || "数据集"}
            <span className="dot-sep">·</span>
            {run.result_name || "结果集"}
            <span className="dot-sep">·</span>
            <span className="mono">{run.id}</span>
          </div>
        </div>
      </div>

      {running && (
        <div className="run-progress">
          <div className="run-progress-bar" />
          <span>平台正在对齐样本并计算指标…</span>
        </div>
      )}

      {failed && run.error && <div className="run-error">{run.error}</div>}

      {!running && !failed && ordered.length > 0 && (
        <div className="run-metrics">
          {ordered.slice(0, 6).map(([name, value]) => (
            <div key={name} className={`metric-chip ${name === primary ? "primary" : ""}`}>
              <span className="metric-chip-label">{metricLabel(name)}</span>
              <span className="metric-chip-value">{fmtNumber(value)}</span>
            </div>
          ))}
        </div>
      )}

      {!running && !failed && combination && <div className="run-quality">宽表快照 · {(combination.dimensions || []).length} 个评分列</div>}
      {!running && !failed && run.summary && !combination && (
        <div className="run-quality">
          有效样本 {run.summary.paired ?? "—"} / {run.summary.total_samples ?? "—"}
          {(run.summary.missing ?? 0) > 0 ? ` · 缺失 ${run.summary.missing}` : ""}
          {(run.summary.invalid ?? 0) > 0 ? ` · 无效 ${run.summary.invalid}` : ""}
          {(run.summary.warnings?.length ?? 0) > 0 ? ` · ${run.summary.warnings!.length} 条告警` : ""}
        </div>
      )}

      <div className="run-card-foot">
        <span className="run-time">{fmtShortDate(run.finished_at || run.created_at)}</span>
        <button className="btn btn-outline btn-sm" onClick={() => onOpen(run.id)}>
          前往评测执行
          <ArrowUpRight size={14} />
        </button>
      </div>
      {streaming ? null : null}
    </div>
  );
}

function ExecutionCard({
  item,
  onOpen,
}: {
  item: Extract<TimelineItem, { kind: "execution" }>;
  onOpen: (executionId: string) => void;
}) {
  const running = item.status === "queued" || item.status === "running";
  const failed = item.status === "failed";
  const percent = item.total > 0 ? Math.min(100, Math.round((item.processed / item.total) * 100)) : 0;
  const statusLabel: Record<string, string> = { queued: "排队中", running: "执行中", succeeded: "已完成", failed: "失败", cancelled: "已取消" };
  return (
    <div className={`run-card status-${item.status}`}>
      <div className="run-card-head">
        <div className={`run-icon ${running ? "running" : failed ? "failed" : "done"}`}>
          {running ? <Spinner size={18} /> : failed ? <XCircle size={19} /> : <FlaskConical size={19} />}
        </div>
        <div className="run-head-text">
          <div className="run-title-row">
            <span className="run-title">评测执行</span>
            <span className={`run-status-chip tone-${statusTone(item.status === "succeeded" ? "completed" : item.status)}`}>
              {statusLabel[item.status] || item.status}
            </span>
          </div>
          <div className="run-sub">
            <span className="mono">{item.executionId}</span>
            <span className="dot-sep">·</span>
            {item.processed}/{item.total}（{percent}%）· 成功 {item.succeeded} · 失败 {item.failed}
          </div>
        </div>
      </div>
      {failed && item.error && <div className="run-error">{item.error}</div>}
      <div className="run-card-foot">
        <span className="run-time">{fmtShortDate(item.at)}</span>
        <button className="btn btn-outline btn-sm" onClick={() => onOpen(item.executionId)}>
          前往评测执行
          <ArrowUpRight size={14} />
        </button>
      </div>
    </div>
  );
}

function ResultNotice({ data }: { data: any }) {
  const status = data.status || "pending";
  const failed = status === "failed";
  const ready = status === "ready";
  const summary = data.summary || {};
  return (
    <div className={`result-notice ${failed ? "failed" : ready ? "ready" : "pending"}`}>
      {status === "pending" || status === "running" ? <Spinner size={14} /> : failed ? <XCircle size={15} /> : <Database size={15} />}
      <span>
        结果集「{data.name || data.result_set_id}」
        {ready
          ? ` 已就绪 · ${data.row_count ?? 0} 行 · 匹配 ${summary.matched ?? "—"}`
          : failed
            ? ` 准备失败：${data.error || "未知错误"}`
            : " 正在准备…"}
      </span>
    </div>
  );
}

function ReportCard({
  report,
  onOpenReport,
}: {
  report: any;
  onOpenReport: (reportId: string) => void;
}) {
  const isComparison = report.kind === "comparison";
  return (
    <div className="report-card">
      <div className="report-icon">
        <FileText size={19} />
      </div>
      <div className="report-body">
        <div className="report-title-row">
          <span className="report-title">{report.title || "评测报告"}</span>
          <span className="mini-tag">{isComparison ? "对比报告" : "运行报告"}</span>
        </div>
        <div className="report-sub">Markdown 报告与 JSON 结果包已生成</div>
      </div>
      <div className="report-actions">
        <button
          className="btn btn-outline btn-sm"
          onClick={() => onOpenReport(String(report.report_id || report.id || ""))}
        >
          查看报告
        </button>
        <a className="btn btn-primary btn-sm" href={report.download_url || `/api/reports/${report.report_id}/download`} download>
          <Download size={14} />
          下载
        </a>
      </div>
    </div>
  );
}

function Timeline({
  items,
  sessionStatus,
  resolvingPermissionId,
  onResolvePermission,
  onOpenRun,
  onOpenReport,
}: {
  items: TimelineItem[];
  sessionStatus: string;
  resolvingPermissionId: string | null;
  onResolvePermission: (requestId: string, decision: "allow_once" | "allow_always" | "reject") => void;
  onOpenRun: (runId: string) => void;
  onOpenReport: (reportId: string) => void;
}) {
  const running = sessionStatus === "running";
  const lastItem = items[items.length - 1];
  const showTyping =
    (running || sessionStatus === "starting") &&
    (!lastItem || lastItem.kind === "user" || lastItem.kind === "tool" || lastItem.kind === "thought" || lastItem.kind === "permission" || lastItem.kind === "notice");
  const lastAgentIndex = items.length - 1;

  return (
    <div className="timeline">
      {items.map((item, index) => {
        switch (item.kind) {
          case "user":
            return (
              <div key={item.key} className="msg-row user">
                <div className="bubble user-bubble" title={fmtTime(item.at)}>
                  {item.text}
                </div>
              </div>
            );
          case "agent":
            return (
              <div key={item.key} className="msg-row agent">
                <div className="agent-avatar">
                  <LogoMark size={28} />
                </div>
                <div className="bubble agent-bubble">
                  <Markdown>{item.text}</Markdown>
                  {index === lastAgentIndex && running && <span className="stream-caret" />}
                </div>
              </div>
            );
          case "thought":
            return (
              <div key={item.key} className="thought-row">
                <details className="thought-box">
                  <summary>
                    <Brain size={14} />
                    <span>思考过程</span>
                    <span className="thought-len">{item.text.length} 字</span>
                    <ChevronDown size={14} className="chev" />
                  </summary>
                  <div className="thought-text">{item.text}</div>
                </details>
              </div>
            );
          case "tool":
            return (
              <div key={item.key} className="block-row">
                <ToolCard item={item} />
              </div>
            );
          case "permission":
            return (
              <div key={item.key} className="block-row">
                <PermissionCard item={item} resolving={resolvingPermissionId === item.requestId} onResolve={onResolvePermission} />
              </div>
            );
          case "run":
            return (
              <div key={item.key} className="block-row">
                <RunCard run={item.run} onOpen={onOpenRun} />
              </div>
            );
          case "execution":
            return (
              <div key={item.key} className="block-row">
                <ExecutionCard item={item} onOpen={onOpenRun} />
              </div>
            );
          case "report":
            return (
              <div key={item.key} className="block-row">
                <ReportCard report={item.report} onOpenReport={onOpenReport} />
              </div>
            );
          case "result":
            return (
              <div key={item.key} className="center-row">
                <ResultNotice data={item.data} />
              </div>
            );
          case "notice":
            return (
              <div key={item.key} className="center-row">
                <div className={`notice-pill ${item.level === "warning" ? "warning" : ""}`}>
                  {item.level === "warning" ? <AlertTriangle size={13} /> : <Info size={13} />}
                  <span>{item.text}</span>
                </div>
              </div>
            );
          case "error":
            return (
              <div key={item.key} className="block-row">
                <div className="error-card">
                  <AlertTriangle size={17} />
                  <div>
                    <div className="error-card-title">本轮执行未完成</div>
                    <div className="error-card-text">{item.text}</div>
                  </div>
                </div>
              </div>
            );
          case "plan":
            return (
              <div key={item.key} className="block-row">
                <div className="plan-card">
                  <div className="plan-head">
                    <ListChecks size={15} />
                    Agent 计划
                  </div>
                  <div className="plan-list">
                    {item.entries.map((entry: any, i: number) => (
                      <div key={i} className={`plan-item plan-${entry.status || "pending"}`}>
                        {entry.status === "completed" ? (
                          <CheckCircle2 size={14} />
                        ) : entry.status === "in_progress" ? (
                          <Spinner size={13} />
                        ) : (
                          <CircleDot size={14} />
                        )}
                        <span>{entry.content}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            );
          default:
            return null;
        }
      })}
      {showTyping && (
        <div className="msg-row agent">
          <div className="agent-avatar">
            <LogoMark size={28} />
          </div>
          <div className="bubble agent-bubble typing-bubble">
            <span className="typing-dots">
              <i />
              <i />
              <i />
            </span>
            <span className="typing-text">{sessionStatus === "starting" ? "正在连接 Agent…" : "Agent 正在处理…"}</span>
          </div>
        </div>
      )}
      {lastItem?.kind === "user" && !showTyping && null}
    </div>
  );
}

export default memo(Timeline);
