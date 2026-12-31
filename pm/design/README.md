# 系统设计文档

每条入选需求一份设计文档，命名 `REQ-xxx-design.md`，须包含：

1. 方案与备选方案对比；
2. 扩展方式判定：插件式扩展（适配器 / 指标配置 / ACP 接入点）or 结构性改动（需评审通过后开发）；
3. 对现有功能的影响面；
4. 帮助站文档影响清单（AGENTS.md 要求同一次变更同步更新 `docs/`）。

## 当前架构基线（2026-12-31，重构后）

- **五阶段领域模型**：`EvalTable`（评测表）→ `EvalSpec`（规范）→ `Execution`（执行，冻结规范快照）→ 宽表 jsonl（原始列 + 标注列 + `inspection.*`）→ `EvalReport`。旧 Dataset/ResultSet/AnnotationJob/EvalRun/组合评估模型已移除。
- **裁判适配器层** `apps/server/app/acp/adapters.py`：按 Agent 分派 CLI 参数 / 模型解析 / 认证 / 模式 / 信任；`Judge`（原 QoderJudge）通用化；新增 Agent = 加适配器实例 + `adapter_for` 分支。
- **抽检不建新表**：人工判定写入宽表 `inspection.*` 列，元信息存执行目录 `inspection.json` sidecar。
- **报告双通道**：AI（提议指标→确定性计算→叙述）与手工 `metric_config`（API/CLI）；抽检统计作为参考段。
- **前端**：`useEvalWorkflow` 驱动五阶段；`AgentModelPicker` 两级选择；重视图 memo + 常挂载保证切换性能。

已交付的结构性改动（REQ-001/004）先于本目录设计文档流程完成，属既成基线；后续需求按上述模板补设计文档。