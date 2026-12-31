import { useEffect, useRef } from "react";
import { ArrowUpRight, BookOpen } from "lucide-react";
import type { Project } from "../types";
import { TASK_LABELS } from "../format";
import { InfoBox, Modal } from "./ui";

const HELP_SITE = "https://chaochen-cloud.github.io/algo-eval-copilot/";
const STEPS = [
  { title: "评测数据", text: "阶段 1 上传已含待评内容的二维表（csv / xlsx / json / jsonl），或通过 HTTP 拉取，分页预览确认。" },
  { title: "评测配置", text: "阶段 2 编写标注维度（字段、类型、分数范围、枚举）与全局规则，选择输入列，预览宽表骨架。" },
  { title: "评测执行", text: "阶段 3 选择 Agent 与模型、并发发起执行，实时查看进度与样本状态，点击样本查看提示词与解析结果。" },
  { title: "评测抽检", text: "阶段 4 按比例随机抽样，人工逐条判定机器标注为正确 / 部份正确 / 错误，统计严格与加权正确率。" },
  { title: "评测报告", text: "阶段 5 由 AI 提议指标并确定性计算、撰写分析，附人工抽检正确率参考，生成并下载 md / json / csv。" },
];
const LINKS = [
  { title: "快速上手与示例", text: "从全流程示例开始，熟悉五阶段工作流。", path: "guide/getting-started.html" },
  { title: "连接本地 Agent", text: "自动发现、自定义入口、按需登录与工具审批。", path: "guide/agent.html" },
  { title: "对比与导出报告", text: "基线选择、样本胜负与报告下载。", path: "guide/reports.html" },
  { title: "常见问题", text: "排查连接、数据匹配和评分问题。", path: "reference/troubleshooting.html" },
];

export default function HelpGuideModal({ project, onClose }: { project: Project | null; onClose: () => void }) {
  const contentRef = useRef<HTMLDivElement>(null);
  const returnFocus = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);

  useEffect(() => {
    const dialog = contentRef.current?.closest<HTMLElement>('[role="dialog"]');
    if (!dialog) return;
    contentRef.current?.querySelector<HTMLAnchorElement>("a[href]")?.focus();
    const trapFocus = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const elements = Array.from(dialog.querySelectorAll<HTMLElement>('a[href], button:not([disabled])'));
      const first = elements[0];
      const last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    dialog.addEventListener("keydown", trapFocus);
    return () => dialog.removeEventListener("keydown", trapFocus);
  }, []);

  const close = () => {
    onClose();
    window.setTimeout(() => {
      if (returnFocus.current?.isConnected) returnFocus.current.focus();
    }, 0);
  };

  const taskPath = project?.task_type === "rag"
    ? "guide/evaluation.html#rag-评测-第一阶段"
    : project?.task_type === "agent"
      ? "guide/evaluation.html#agent-离线评测-第一阶段"
      : project?.task_type === "structured"
        ? "guide/evaluation.html#结构化对象评测-中等档"
        : project
          ? "guide/evaluation.html"
          : "guide/getting-started.html";

  return (
    <Modal title="帮助导引" ariaLabel="帮助导引" subtitle="从一次评测开始，按需查阅操作指南。" onClose={close}>
      <div className="help-guide" ref={contentRef}>
        <a className="help-current-guide" href={`${HELP_SITE}${taskPath}`} target="_blank" rel="noopener noreferrer">
          <BookOpen size={20} aria-hidden="true" />
          <span>
            <strong>{project ? `${TASK_LABELS[project.task_type]}评测指南` : "从快速上手开始"}</strong>
            <small>{project ? `当前项目：${project.name}` : "了解任务类型、数据格式与评测步骤。"}</small>
          </span>
          <ArrowUpRight size={18} aria-hidden="true" />
        </a>

        <section aria-labelledby="help-steps-title">
          <h2 id="help-steps-title" className="help-section-title">五步完成一次评测</h2>
          <ol className="help-steps">
            {STEPS.map((step, index) => (
              <li key={step.title}>
                <span className="help-step-number" aria-hidden="true">{index + 1}</span>
                <div><strong>{step.title}</strong><p>{step.text}</p></div>
              </li>
            ))}
          </ol>
        </section>

        <section aria-labelledby="help-demos-title">
          <h2 id="help-demos-title" className="help-section-title">示例入口</h2>
          <div className="help-links">
            <a href={`${HELP_SITE}guide/getting-started.html`} target="_blank" rel="noopener noreferrer">
              <span><strong>载入示例</strong><small>端到端五阶段示例：评测数据 → 评测配置 → 模拟执行 → 评测抽检（可选）→ 评测报告全部完成，全程不调用真实模型。在工作台左下角点击「载入全流程示例」。</small></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </a>
          </div>
          <p className="detail-note">评测执行会为每个样本启动所选 Agent（默认 Qoder，可选 Cursor）的独立 ACP 裁判会话，可能消耗额度；模拟执行不调用真实模型，仅用于演示流程。</p>
        </section>

        <section aria-labelledby="help-links-title">
          <h2 id="help-links-title" className="help-section-title">按需查阅</h2>
          <div className="help-links">
            {LINKS.map((link) => (
              <a key={link.path} href={`${HELP_SITE}${link.path}`} target="_blank" rel="noopener noreferrer">
                <span><strong>{link.title}</strong><small>{link.text}</small></span>
                <ArrowUpRight size={16} aria-hidden="true" />
              </a>
            ))}
          </div>
        </section>

        <InfoBox>帮助文档在新标签页打开，原工作台不会离开。查看导引不调用模型或执行工具；LLM Judge、RAG 模型评分需另行开始评测，可能消耗额度。</InfoBox>
        <div className="modal-actions">
          <a className="btn btn-ghost" href={HELP_SITE} target="_blank" rel="noopener noreferrer"><BookOpen size={15} aria-hidden="true" />完整帮助站<ArrowUpRight size={14} aria-hidden="true" /></a>
          <button className="btn btn-primary" onClick={close}>返回工作台</button>
        </div>
      </div>
    </Modal>
  );
}
