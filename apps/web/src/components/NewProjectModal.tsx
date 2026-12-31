import type { Project } from "../types";
import ProjectCreateForm from "./ProjectCreateForm";
import { Modal } from "./ui";

export default function NewProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: (project: Project) => void }) {
  return (
    <Modal
      title="新建评测项目"
      subtitle="项目代表一类算法评测任务。创建后进入五阶段评测流程：① 评测数据 → ② 评测配置 → ③ 评测执行 → ④ 评测抽检（可选）→ ⑤ 评测报告。"
      onClose={onClose}
      ariaLabel="新建评测项目"
    >
      <ProjectCreateForm onCreated={onCreated} onCancel={onClose} />
    </Modal>
  );
}