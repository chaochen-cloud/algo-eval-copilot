# 能力清单：组织盘点 × AlgoEval Copilot

- 对照文档：[AI Evaluation current inventory Dec 2026](https://visable.atlassian.net/wiki/spaces/QA/pages/954171642/AI+Evaluation+current+inventory+Dec+2026)
- 更新时间：2026-12-31（Confluence 正文未自动拉取，组织侧「现状」列待 PM 按 Wiki 逐行填写）
- 产品侧状态定义：**已实现** / **已实现未充分验证** / **规划中** / **不覆盖（由其他工具负责）**

## 1. 组织侧能力类型（Inventory 结构占位）

以下为 Bo sync / Inventory 类文档常见分层，用于和 Wiki 表格对齐；**「组织现状」默认可填「见 Confluence」直至人工核对**。

| 类别 | 典型能力 | 组织现状（待 Wiki） | AlgoEval 定位 |
| --- | --- | --- | --- |
| A. 平台原生 Agent 评测 | Atlassian Rovo Evals（accuracy / resolution / rubric / manual bulk） | 待核对 | **不覆盖**；数据可导出为 CSV 后转入本平台做二次标注（S2） |
| B. 测试管理平台 AI | Qase AI DEN、用例生成等 | 待核对 | **不覆盖**；评测产物可登记到 Qase 用例/运行（流程集成待需求） |
| C. 离线 LLM-as-Judge | 表格数据集 + rubric + 批量打分 | 待核对 | **核心覆盖**（五阶段工作流） |
| D. 人机混合 QA | 抽检、仲裁、校准 | 待核对 | **覆盖**（阶段 4 抽检） |
| E. 评测数据管理 | 黄金集、版本、来源追溯 | 待核对 | **部分覆盖**（评测表版本、执行冻结 spec 快照、宽表 jsonl） |
| F. 报告与治理 | 对外汇报、审计、指标定义 | 待核对 | **部分覆盖**（AI 报告 + 确定性指标；审计链待增强） |
| G. 在线 / 生产评测 | 采样、监控、A/B | 待核对 | **不覆盖**（离线工作台） |
| H. 研发工具链 | Cursor、Qoder、CI 门禁 | 待核对 | **部分覆盖**（ACP 多 Agent、`evalctl` CLI；CI 门禁未做） |

## 2. 产品能力明细（已验证 / 未验证）

| 能力项 | 说明 | 状态 | 验证记录 |
| --- | --- | --- | --- |
| 五阶段工作流 | 数据→配置→执行→抽检→报告 | 已实现 | 服务端 139 测试 + 浏览器 |
| 评测数据导入 | 上传 + HTTP 异步拉取 | 已实现 | 测试 + 文档 |
| 标注规范 | 维度/字段/规则、`input_columns`、宽表预览 | 已实现 | 测试 |
| AI 生成规范 | ACP 一次回合草稿 + 校验 | 已实现 | Qoder、Cursor 真实调用 |
| 评测执行 | 并发逐行标注、SSE、过程查看、取消、模拟执行 | 已实现 | 含 300 行真实执行 |
| 就地重跑失败/告警 | 同配置补跑 | 已实现 | 测试 |
| 重跑时改 Agent/模型/并发 | retry 可选配置 | 规划中 | REQ-008 待评审 |
| 评测抽检 | 种子可复现、三档判定、`inspection.*` | 已实现未充分验证 | 测试+浏览器；大规模未验 |
| AI 生成报告 | 指标提议 + 引擎计算 + 叙述 | 已实现 | Qoder、Cursor |
| 报告配置预设 | 命名保存、最近 20 条 | 已实现（UI 开发中） | 见当前分支 `useEvalWorkflow` |
| 手工 metric_config | API / `evalctl` | 已实现 | 测试 |
| 多 Agent 裁判 | Qoder、Cursor 适配器 | 已实现未充分验证 | Cursor 高并发 REQ-010 |
| Gemini/OpenCode/Claude/Codex | 适配器扩展 | 规划中 | REQ-009 |
| Agent 对话 + evalctl | 编排评测 | 已实现 | 文档 + 联调 |
| 全流程 RFQ 示例 | 模拟、不调模型 | 已实现 | demo API 测试 |
| 帮助站 + 工作台导引 | GitHub Pages | 已实现 | docs:build |
| Jira/Qase 双向同步 | 需求/用例/结果 | 不覆盖 | 工具已接入环境，产品未集成 |

## 3. 差距摘要（供 Bo sync / 迭代规划）

| 差距 | 影响 | 建议去向 |
| --- | --- | --- |
| Inventory 与产品映射未在 Wiki 双向链接 | 组织重复建设、工具选型不清 | PM 完成 §1「组织现状」列；Wiki 回链本仓库 `pm/` |
| 大规模执行与抽检 | 发布门禁信心不足 | REQ-010 + 性能测试计划 |
| 版本对比与可视化 | 回归分析效率 | 新 REQ：执行/报告 diff 或对比视图 |
| 与 Qase 运行结果联动 | QA 闭环在平台外 | 新 REQ：导出格式或 API 对接（优先级访谈后定） |
| 在线采样 → 离线评判 | 生产问题回流慢 | 短期 HTTP 拉取；长期单独 pipeline |