import { useEffect, useRef } from "react";
import { ArrowUpRight, BookOpen } from "lucide-react";
import type { Project } from "../types";
import { TASK_LABELS } from "../format";
import { InfoBox, Modal } from "./ui";

const HELP_SITE = "https://chaochen-cloud.github.io/algo-eval-copilot/";
const STEPS = [
  { title: "选择项目与任务", text: "在左侧选择或新建项目；第一次使用，可载入示例评测项目练习。" },
  { title: "准备标注与结果", text: "在业务配置中上传数据集和结果文件，使用相同的样本 ID 对齐。" },
  { title: "配置指标并评测", text: "选择指标与分桶字段，确认数据后点击开始评测；也可让本地 Agent 编排。" },
  { title: "查看样本与版本差异", text: "打开运行详情检查分数和证据，对比基线，再生成并下载报告。" },
];
const LINKS = [
  { title: "快速上手与示例", text: "从六类示例开始，熟悉工作台操作。", path: "guide/getting-started.html" },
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
          <h2 id="help-steps-title" className="help-section-title">四步完成一次评测</h2>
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
          <h2 id="help-demos-title" className="help-section-title">四个示例入口有什么区别？</h2>
          <div className="help-links">
            <a href={`${HELP_SITE}guide/getting-started.html#载入示例评测`} target="_blank" rel="noopener noreferrer">
              <span><strong>载入示例评测项目</strong><small>六类任务的入门示例，载入后已有指标、基线/候选对比和报告。默认不调用模型、不执行工具；RAG 示例只算检索召回。</small></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </a>
            <a href={`${HELP_SITE}guide/getting-started.html#准备-llm-judge-示例-不调用模型`} target="_blank" rel="noopener noreferrer">
              <span><strong>载入 LLM Judge 示例</strong><small>文本生成的模型评分专项示例，只准备参考答案、两版模拟回答和规则，载入不生成分数或报告。另行点击「开始评测」才调用 Qoder，可能消耗额度。</small></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </a>
            <a href={`${HELP_SITE}guide/evaluation.html#组合评估`} target="_blank" rel="noopener noreferrer">
              <span><strong>载入组合评估示例</strong><small>混合有/无参考值的 8 条问答，完成参考比对 + 模拟 LLM Judge + 人工复核三维运行并回填部分模拟人工评分，载入即有逐维度状态、规则与报告，不调用真实模型。真实 LLM Judge 需新建评测显式开始。</small></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </a>
            <a href={`${HELP_SITE}guide/getting-started.html#载入全流程示例-四阶段完成`} target="_blank" rel="noopener noreferrer">
              <span><strong>载入全流程示例</strong><small>结构化 RFQ 项目的端到端工作流示例：评测种子 → 模拟被测系统输出（演示）→ 评测配置（模拟 judge + 三维组合评估，含模拟人工回填）→ 汇总报告，四阶段全部完成、配置卡预填、无 stale。全程不调用真实模型；structured 的参考比对按人工规则评分。</small></span>
              <ArrowUpRight size={16} aria-hidden="true" />
            </a>
          </div>
          <p className="detail-note">LLM Judge 是文本生成的评分方式，不是第七种任务类型；组合评估是同一次运行内按样本与维度混合评分方式，也不新增任务类型。四者项目、配置和评测记录互不影响。第一次体验建议先载入六类示例。</p>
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
