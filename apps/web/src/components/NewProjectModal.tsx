import type { Project } from "../types";
import ProjectCreateForm from "./ProjectCreateForm";
import { Modal } from "./ui";

export default function NewProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: (project: Project) => void }) {
  return (
    <Modal
      title="新建评测项目"
      subtitle="项目代表一类算法评测任务。创建后进入四阶段引导工作流：① 评测种子 → ② 评测数据 → ③ 评测配置 → ④ 汇总报告。"
      onClose={onClose}
      ariaLabel="新建评测项目"
    >
      <ProjectCreateForm onCreated={onCreated} onCancel={onClose} />
    </Modal>
  );
}