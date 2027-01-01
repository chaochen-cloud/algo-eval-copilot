import { useCallback, useEffect, useRef, useState } from "react";
import { Copy, Play, RefreshCw, Square, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import type { EvalSpec, PipelineRun, Project } from "../types";
import { fmtShortDate } from "../format";
import { ErrorBox, Spinner, StatusPill } from "./ui";

const RUN_STATUS: Record<string, { label: string; tone: string }> = {
  queued: { label: "排队中", tone: "waiting_permission" },
  running: { label: "运行中", tone: "running" },
  awaiting_inspection: { label: "待人工抽检", tone: "waiting_permission" },
  succeeded: { label: "已完成", tone: "completed" },
  failed: { label: "失败", tone: "error" },
  cancelled: { label: "已取消", tone: "idle" },
};

const STAGE_LABEL: Record<string, string> = {
  table: "评测数据", execution: "评测执行", inspection: "评测抽检", report: "评测报告",
};

const ACTIVE = ["queued", "running", "awaiting_inspection"];

export default function PipelinePanel({
  project,
  onToast,
  onOpenStage,
  onProjectUpdated,
}: {
  project: Project;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
  onOpenStage: (stage: number) => void;
  onProjectUpdated: (project: Project) => void;
}) {
  const [specs, setSpecs] = useState<EvalSpec[]>([]);
  const [specId, setSpecId] = useState(project.workflow?.specId || "");
  const [file, setFile] = useState<File | null>(null);
  const [inspection, setInspection] = useState(false);
  const [simulated, setSimulated] = useState(project.workflow?.executionConfig?.simulated ?? true);
  const [name, setName] = useState("");
  const [runs, setRuns] = useState<PipelineRun[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const loadRuns = useCallback(() => {
    api.pipelineRuns(project.id).then(setRuns).catch(() => undefined);
  }, [project.id]);

  useEffect(() => {
    api.evalSpecs(project.id).then((s) => {
      setSpecs(s);
      setSpecId((cur) => cur || project.workflow?.specId || s[0]?.id || "");
    }).catch(() => undefined);
    loadRuns();
  }, [project.id, loadRuns]);

  useEffect(() => {
    if (!runs.some((r) => ACTIVE.includes(r.status))) return;
    const t = window.setInterval(loadRuns, 2000);
    return () => window.clearInterval(t);
  }, [runs, loadRuns]);

  const submit = async () => {
    if (!file) {
      setError("请先选择要上传的数据文件");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("simulated", String(simulated));
      form.append("inspection", String(inspection));
      if (specId) form.append("spec_id", specId);
      if (name.trim()) form.append("name", name.trim());
      await api.createPipelineRun(project.id, form);
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      setName("");
      loadRuns();
      onToast("success", "流水线已发起，按已存配置自动推进");
    } catch (err: any) {
      setError(err?.message || "发起流水线失败");
    } finally {
      setSubmitting(false);
    }
  };

  const openReport = async (run: PipelineRun) => {
    if (!run.report_id) return;
    try {
      const report = await api.evalReport(run.report_id);
      const updated = await api.updateProjectWorkflow(project.id, { reportId: report.id, executionId: report.execution_id, stage: 5 });
      onProjectUpdated(updated);
      onOpenStage(5);
    } catch (err: any) {
      onToast("error", err?.message || "打开报告失败");
    }
  };

  const shellQuote = (v: string) => `'${v.replace(/'/g, "'\\''")}'`;

  const copyCommands = async (run: PipelineRun) => {
    const o = run.options || {};
    const rc = o.reportConfig || {};
    const ec = o.executionConfig || {};
    const flags = ["-F file=@<数据文件>"];
    if (o.spec_id) flags.push(`-F spec_id=${o.spec_id}`);
    flags.push(`-F simulated=${o.simulated ?? false}`);
    flags.push(`-F inspection=${run.inspection_enabled}`);
    if (o.name) flags.push(`-F name=${shellQuote(o.name)}`);
    if (rc.preset_id) {
      flags.push(`-F report_preset=${rc.preset_id}`);
    } else {
      if (rc.template) flags.push(`-F report_template=${rc.template}`);
      if (rc.custom_prompt) flags.push(`-F report_prompt=${shellQuote(rc.custom_prompt)}`);
      if (rc.agent_profile_id) flags.push(`-F report_agent=${rc.agent_profile_id}`);
      if (rc.model) flags.push(`-F report_model=${shellQuote(rc.model)}`);
    }
    const cmd =
      `curl -X POST http://127.0.0.1:8000/api/projects/${project.id}/pipeline-runs ` +
      flags.join(" \\\n  ") +
      `\n# 执行配置（跟随项目已存 executionConfig）: agent=${ec.agent_profile_id || "qoder"} model=${ec.model || "默认"} concurrency=${ec.concurrency ?? 2} simulated=${ec.simulated ?? false}` +
      `\n# 报告配置: ${rc.preset_id ? `预设 ${rc.preset_id}（${(project.workflow?.reportPresets || []).find((x) => x.id === rc.preset_id)?.name || "未知名称"}）` : `template=${rc.template || "comprehensive"} agent=${rc.agent_profile_id || "qoder"} model=${rc.model || "默认"}`}`;
    try {
      await navigator.clipboard.writeText(cmd);
      onToast("success", "复现命令已复制到剪贴板");
    } catch {
      onToast("error", "复制失败，请手动选择命令");
    }
  };

  const removeRun = async (run: PipelineRun) => {
    if (!window.confirm(`删除流水线运行「${run.options?.name || run.options?.filename || run.id}」？将级联删除其执行、宽表与报告，不可恢复。`)) return;
    try {
      await api.deletePipelineRun(run.id);
      loadRuns();
      onToast("success", "流水线运行已删除");
    } catch (err: any) {
      onToast("error", err?.message || "删除失败");
    }
  };

  const act = async (run: PipelineRun, action: "continue" | "cancel") => {
    try {
      if (action === "continue") await api.continuePipelineRun(run.id);
      else await api.cancelPipelineRun(run.id);
      loadRuns();
    } catch (err: any) {
      onToast("error", err?.message || "操作失败");
    }
  };

  return (
    <section className="panel-section">
      <div className="section-head">
        <div>
          <div className="section-title">一键流水线</div>
          <div className="section-desc">上传数据后按已存配置自动推进到报告；抽检可选暂停等人工。</div>
        </div>
        <div className="section-actions">
          <button className="icon-btn" title="刷新运行列表" onClick={loadRuns}>
            <RefreshCw size={15} />
          </button>
        </div>
      </div>
      <div className="form-stack">
        <label className="field">
          <span className="field-label">数据文件</span>
          <input ref={fileRef} className="input" type="file" accept=".csv,.xlsx,.json,.jsonl" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </label>
        <label className="field">
          <span className="field-label">评测规范</span>
          <select className="select" value={specId} onChange={(e) => setSpecId(e.target.value)}>
            {specs.length === 0 && <option value="">请先在阶段 2 创建规范</option>}
            {specs.map((s) => (
              <option key={s.id} value={s.id}>{s.name}（{s.dimensions.length} 维度）</option>
            ))}
          </select>
          <span className="field-hint">默认跟随阶段 2 当前选中规范；此处可单次覆盖。</span>
        </label>
        <label className="field">
          <span className="field-label">运行名称（可选）</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="留空用文件名" />
        </label>
        <label className="check-row">
          <input type="checkbox" checked={simulated} onChange={(e) => setSimulated(e.target.checked)} />
          <span>模拟执行（不调真实模型；报告步仍调 AI）</span>
        </label>
        <label className="check-row">
          <input type="checkbox" checked={inspection} onChange={(e) => setInspection(e.target.checked)} />
          <span>启用人工抽检（抽样后暂停，判完继续出报告）</span>
        </label>
        {error && <ErrorBox>{error}</ErrorBox>}
        <div className="form-actions">
          <button className="btn btn-primary btn-sm" onClick={() => void submit()} disabled={submitting || !file || specs.length === 0}>
            {submitting ? <Spinner size={13} /> : <Play size={13} />} 发起流水线
          </button>
        </div>
      </div>

      {runs.length > 0 && (
        <div className="list-cards list-scroll-cap">
          {runs.map((run) => (
            <div key={run.id} className="list-card">
              <div className="list-card-main">
                <div className="list-card-icon"><Upload size={16} /></div>
                <div className="list-card-body">
                  <div className="list-card-title">{run.options?.name || run.options?.filename || run.id}</div>
                  <div className="list-card-sub">
                    {STAGE_LABEL[run.stage] || run.stage} · {fmtShortDate(run.created_at)}
                    {run.error ? ` · ${run.error.slice(0, 40)}` : ""}
                  </div>
                </div>
                <StatusPill
                  status={RUN_STATUS[run.status]?.tone || "idle"}
                  label={RUN_STATUS[run.status]?.label || run.status}
                  pulse={run.status === "running" || run.status === "queued"}
                />
              </div>
              <div className="report-toolbar-actions">
                <button className="icon-btn" title="复制复现命令" aria-label="复制复现命令" onClick={() => void copyCommands(run)}>
                  <Copy size={14} />
                </button>
                <button className="icon-btn list-card-delete delete-always" title="删除运行" aria-label="删除运行" onClick={() => void removeRun(run)} disabled={run.status === "queued" || run.status === "running"}>
                  <Trash2 size={14} />
                </button>
                {run.status === "awaiting_inspection" && (
                  <>
                    <button className="btn btn-outline btn-sm" onClick={() => onOpenStage(4)}>去判定</button>
                    <button className="btn btn-primary btn-sm" onClick={() => void act(run, "continue")}>继续</button>
                  </>
                )}
                {ACTIVE.includes(run.status) && run.status !== "awaiting_inspection" && (
                  <button className="btn btn-outline btn-sm" onClick={() => void act(run, "cancel")}><Square size={12} /> 取消</button>
                )}
                {run.report_id && (
                  <button className="btn btn-outline btn-sm" onClick={() => void openReport(run)}>看报告</button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}