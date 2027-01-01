import { useEffect, useState } from "react";
import { Download, FileText, Save, Sparkles, Trash2 } from "lucide-react";
import { api } from "../api";
import type { EvalReport, Execution, InspectionState, Project, ReportPreset } from "../types";
import { fmtPercentPlain, fmtShortDate } from "../format";
import Markdown from "./Markdown";
import AgentModelPicker, { type AgentModelChoice } from "./AgentModelPicker";
import { ErrorBox, Field, InfoBox, Spinner } from "./ui";

export default function ReportPanel({
  project,
  execution,
  executions,
  inspection,
  reports,
  reportId,
  onSelectExecution,
  onSelectReport,
  onGenerated,
  onDeleted,
  onSaveReportConfig,
  presets,
  onSaveReportPreset,
  onDeleteReportPreset,
  onToast,
}: {
  project: Project;
  execution: Execution | null;
  executions: Execution[];
  inspection: InspectionState | null;
  reports: EvalReport[];
  reportId: string | null;
  onSelectExecution: (execution: Execution) => void;
  onSelectReport: (report: EvalReport) => void;
  onGenerated: (report: EvalReport) => void;
  onDeleted: (id: string) => void;
  onSaveReportConfig: (config: Record<string, any>) => void;
  presets: ReportPreset[];
  onSaveReportPreset: (preset: Omit<ReportPreset, "id" | "created_at">) => void;
  onDeleteReportPreset: (id: string) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}) {
  const savedConfig = project.workflow?.reportConfig;
  const [detail, setDetail] = useState<EvalReport | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [aiTemplate, setAiTemplate] = useState(savedConfig?.template || "comprehensive");
  const [aiCustomPrompt, setAiCustomPrompt] = useState(savedConfig?.custom_prompt || "");
  const [aiAgentModel, setAiAgentModel] = useState<AgentModelChoice>({ agent_profile_id: savedConfig?.agent_profile_id || execution?.agent_profile_id || "qoder", model: savedConfig?.model ?? null });
  const [aiTemplates, setAiTemplates] = useState<Record<string, string>>({});
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [selectedPresetId, setSelectedPresetId] = useState<string | null>(savedConfig?.preset_id ?? null);
  const [namingPreset, setNamingPreset] = useState(false);
  const [presetName, setPresetName] = useState("");

  useEffect(() => {
    api.reportTemplates().then((d) => setAiTemplates(d.templates || {})).catch(() => undefined);
  }, []);

  const generateAiReport = async () => {
    if (!execution) return;
    setAiGenerating(true);
    setAiError(null);
    try {
      const report = await api.createAiReport(execution.id, {
        template: aiTemplate,
        custom_prompt: aiTemplate === "custom" ? aiCustomPrompt.trim() : undefined,
        agent_profile_id: aiAgentModel.agent_profile_id,
        model: aiAgentModel.model || undefined,
      });
      onGenerated(report);
      setDetail(report);
      onSaveReportConfig({
        template: aiTemplate,
        custom_prompt: aiTemplate === "custom" ? aiCustomPrompt.trim() : "",
        agent_profile_id: aiAgentModel.agent_profile_id,
        model: aiAgentModel.model,
        preset_id: selectedPresetId,
      });
      onToast("success", `AI 报告「${report.title}」已生成`);
    } catch (err: any) {
      setAiError(err?.message || "AI 生成报告失败");
    } finally {
      setAiGenerating(false);
    }
  };

  const currentConfigSnapshot = () => ({
    template: aiTemplate,
    custom_prompt: aiTemplate === "custom" ? aiCustomPrompt.trim() : "",
    agent_profile_id: aiAgentModel.agent_profile_id,
    model: aiAgentModel.model,
  });

  const savePreset = () => {
    const name = presetName.trim() || `配置 · ${fmtShortDate(new Date().toISOString())}`;
    onSaveReportPreset({ name, ...currentConfigSnapshot() });
    setNamingPreset(false);
    setPresetName("");
    onToast("success", `配置「${name}」已保存`);
  };

  const applyPreset = (p: ReportPreset) => {
    setAiTemplate(p.template || "comprehensive");
    setAiCustomPrompt(p.custom_prompt || "");
    setAiAgentModel({ agent_profile_id: p.agent_profile_id || "qoder", model: p.model ?? null });
    setSelectedPresetId(p.id);
    onSaveReportConfig({
      template: p.template || "comprehensive",
      custom_prompt: p.custom_prompt || "",
      agent_profile_id: p.agent_profile_id || "qoder",
      model: p.model ?? null,
      preset_id: p.id,
    });
    onToast("info", `已套用配置「${p.name}」并设为当前`);
  };

  const removePreset = (p: ReportPreset) => {
    if (!window.confirm(`删除保存的配置「${p.name}」？`)) return;
    onDeleteReportPreset(p.id);
    onToast("success", "配置已删除");
  };

  const isCurrent = (p: ReportPreset) => p.id === selectedPresetId;

  // 加载选中报告的 markdown
  useEffect(() => {
    setDetail(null);
    if (!reportId) return;
    let cancelled = false;
    setDetailLoading(true);
    api
      .evalReport(reportId)
      .then((report) => {
        if (!cancelled) setDetail(report);
      })
      .catch((err: any) => {
        if (!cancelled) setError(err?.message || "加载报告失败");
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reportId]);

  const download = (format: "md" | "json" | "csv") => {
    if (!detail) return;
    window.open(api.evalReportDownloadUrl(detail.id, format), "_blank");
  };

  const removeReport = async (report: EvalReport) => {
    if (!window.confirm(`删除报告「${report.title}」？将删除其 Markdown 与 JSON 文件，不可恢复。`)) return;
    try {
      await api.deleteEvalReport(report.id);
      onDeleted(report.id);
      if (detail?.id === report.id) setDetail(null);
      onToast("success", "报告已删除");
    } catch (err: any) {
      onToast("error", `删除失败：${err?.message || err}`);
    }
  };

  const finished = execution && ["succeeded", "cancelled", "failed"].includes(execution.status);

  return (
    <div className="form-stack">
      <section className="detail-card form-stack">
        <div className="detail-section-title">报告数据源</div>
        <label className="field">
          <span className="field-label">以哪份执行数据为准</span>
          <select
            className="select"
            value={execution?.id || ""}
            onChange={(e) => { const exe = executions.find((x) => x.id === e.target.value); if (exe) onSelectExecution(exe); }}
            disabled={aiGenerating || executions.length === 0}
          >
            {executions.length === 0 && <option value="">请先在阶段 3 发起执行</option>}
            {executions.map((exe) => (
              <option key={exe.id} value={exe.id}>{exe.name}（{exe.processed}/{exe.total} · {exe.status}）</option>
            ))}
          </select>
          <span className="field-hint">报告基于所选执行的标注宽表统计；仅已结束的执行可生成报告。</span>
        </label>
      </section>

      {inspection?.summary && inspection.summary.reviewed > 0 && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">人工抽检参考 · {inspection.meta?.name}</div>
          <div className="detail-note">
            已评 {inspection.summary.reviewed}/{inspection.summary.sample_size} 条 · 正确 {inspection.summary.correct} / 部份 {inspection.summary.partial} / 错误 {inspection.summary.wrong}
          </div>
          <div className="detail-note">
            严格正确率 {fmtPercentPlain(inspection.summary.correct_rate)} · 加权正确率 {fmtPercentPlain(inspection.summary.weighted_rate)}（部份正确按 0.5 计）。生成的报告将附带此抽检统计。
          </div>
        </section>
      )}

      {!execution && <InfoBox>请先在阶段 3 发起执行；执行结束后即可生成报告。</InfoBox>}
      {execution && !finished && <InfoBox>执行尚未结束（{execution.status}），结束后可生成报告。</InfoBox>}

      {execution && finished && (
        <section className="detail-card detail-card-primary form-stack">
          <div className="detail-section-title">AI 生成报告 · {execution.name}</div>
          <div className="detail-note">AI 先根据规范与数据提议指标配置，由引擎确定性计算真实指标，再基于指标与样本撰写分析叙述（数字可复现、不编造）。模板 / 提示词 / Agent / 模型在生成后自动保存，下次进入沿用最近一次配置。</div>
          <label className="field">
            <span className="field-label">报告模板</span>
            <select className="select" value={aiTemplate} onChange={(e) => { setAiTemplate(e.target.value); setSelectedPresetId(null); }} disabled={aiGenerating}>
              <option value="comprehensive">综合质量报告</option>
              <option value="diagnosis">问题诊断报告</option>
              <option value="custom">自定义提示词</option>
            </select>
          </label>
          <AgentModelPicker value={aiAgentModel} onChange={(v) => { setAiAgentModel(v); setSelectedPresetId(null); }} disabled={aiGenerating} modelLabel="生成模型" />
          {aiTemplate === "custom" ? (
            <Field label="自定义提示词" required>
              <textarea className="textarea" rows={3} value={aiCustomPrompt} onChange={(e) => { setAiCustomPrompt(e.target.value); setSelectedPresetId(null); }} placeholder="例如：重点分析标题准确性维度的低分原因，并给出改进建议。" disabled={aiGenerating} />
            </Field>
          ) : (
            <Field label="模板提示词（只读）" hint="预定义模板的提示词指令，不可修改；如需自定义请选「自定义提示词」模板。">
              <textarea className="textarea" rows={3} value={aiTemplates[aiTemplate] || ""} readOnly disabled />
            </Field>
          )}
          {aiError && <ErrorBox>{aiError}</ErrorBox>}
          <div className="form-actions sticky">
            <button className="btn btn-primary" onClick={() => void generateAiReport()} disabled={aiGenerating || (aiTemplate === "custom" && !aiCustomPrompt.trim())}>
              {aiGenerating ? <Spinner size={14} /> : <Sparkles size={14} />}
              {aiGenerating ? "AI 生成中…" : "AI 生成报告"}
            </button>
            <button className="btn btn-outline" onClick={() => { const opening = !namingPreset; setNamingPreset(opening); if (opening) setPresetName(`配置 · ${fmtShortDate(new Date().toISOString())}`); }} disabled={aiGenerating}>
              <Save size={14} /> 保存配置
            </button>
          </div>
          {namingPreset && (
            <div className="mode-select-row">
              <input className="input" value={presetName} onChange={(e) => setPresetName(e.target.value)} placeholder={`配置 · ${fmtShortDate(new Date().toISOString())}`} />
              <button className="btn btn-primary btn-sm" onClick={savePreset}>保存</button>
              <button className="btn btn-ghost btn-sm" onClick={() => setNamingPreset(false)}>取消</button>
            </div>
          )}
        </section>
      )}

      {presets.length > 0 && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">历史配置 · {presets.length}</div>
          <div className="list-cards list-scroll-cap">
            {presets.map((p) => (
              <div key={p.id} className={`list-card ${isCurrent(p) ? "active" : ""}`}>
                <button className="list-card-main" onClick={() => applyPreset(p)} title="套用此配置">
                  <div className="list-card-icon">
                    <Save size={16} />
                  </div>
                  <div className="list-card-body">
                    <div className="list-card-title">{p.name}{isCurrent(p) ? "（当前）" : ""}</div>
                    <div className="list-card-sub">
                      {p.template === "custom" ? "自定义" : p.template === "diagnosis" ? "问题诊断" : "综合质量"} · {p.agent_profile_id || "qoder"} · {p.model || "默认模型"} · {fmtShortDate(p.created_at)}
                    </div>
                  </div>
                </button>
                <button
                  className="icon-btn list-card-delete"
                  title="删除配置"
                  aria-label={`删除配置 ${p.name}`}
                  onClick={() => removePreset(p)}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {reports.length > 0 && (
        <section className="detail-card form-stack">
          <div className="detail-section-title">历史报告 · {reports.length}</div>
          <div className="list-cards list-scroll-cap">
            {reports.map((report) => (
              <div key={report.id} className={`list-card ${report.id === reportId ? "active" : ""}`}>
                <button className="list-card-main" onClick={() => onSelectReport(report)}>
                  <div className="list-card-icon">
                    <FileText size={16} />
                  </div>
                  <div className="list-card-body">
                    <div className="list-card-title">{report.title}</div>
                    <div className="list-card-sub">
                      {report.metrics?.filtered_rows ?? "—"} 行参与统计 · {fmtShortDate(report.created_at)}
                    </div>
                  </div>
                </button>
                <button
                  className="icon-btn list-card-delete"
                  title="删除报告"
                  aria-label={`删除报告 ${report.title}`}
                  onClick={() => void removeReport(report)}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {error && <ErrorBox>{error}</ErrorBox>}
      {detailLoading && <div className="loading-row"><Spinner size={16} /> 正在加载报告…</div>}
      {detail && (
        <section className="detail-card form-stack">
          <div className="combination-toolbar">
            <div className="detail-section-title">{detail.title}</div>
            <div className="report-toolbar-actions">
              <button className="btn btn-outline btn-sm" onClick={() => download("md")}><Download size={13} /> Markdown</button>
              <button className="btn btn-outline btn-sm" onClick={() => download("json")}><Download size={13} /> JSON</button>
              <button className="btn btn-outline btn-sm" onClick={() => download("csv")}><Download size={13} /> 宽表 CSV</button>
            </div>
          </div>
          <div className="detail-note">
            样本总数 {detail.metrics?.total_rows ?? "—"} · 过滤后 {detail.metrics?.filtered_rows ?? "—"} · 项目 {project.name}
          </div>
          {detail.markdown ? <Markdown>{detail.markdown}</Markdown> : <div className="field-hint standalone">报告内容为空。</div>}
        </section>
      )}
    </div>
  );
}