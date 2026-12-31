# 已识别评测场景（2026-12）

与 [Bo sync prep · AI evaluation Dec 2026](https://visable.atlassian.net/wiki/spaces/QA/pages/944734238/Bo+sync+prep+AI+evaluation+Dec+2026)、[AI Evaluation current inventory Dec 2026](https://visable.atlassian.net/wiki/spaces/QA/pages/954171642/AI+Evaluation+current+inventory+Dec+2026) 对照使用。下文「产品已落地」指 AlgoEval Copilot 当前实现；「组织盘点」指 Confluence 清单中常见类型，具体条目需在 Wiki 认证后逐项核对并更新本表。

## 场景总表

| ID | 场景名称 | 典型对象 | 评测方式 | 产品支持（AlgoEval Copilot） | 组织盘点对齐（待 Wiki 核对） | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | RFQ / 结构化抽取质量 | 询价单字段（标题、描述、数量等） | 多维度打分 + 合格判定；按 topic 分桶报告 | **已落地**：全流程示例「RFQ 标注式评测」；模拟 + 真实 Agent 裁判 | 生成式 / 表单类 AI 输出离线质检 | 与 Visable B2B 询价链路高度相关 |
| S2 | 离线「宽表 + LLM 裁判」 | 表里已有模型输出或人工基线 | 导入二维表 → 规范 → 逐行标注 → 报告 | **已落地**：五阶段主路径；支持 csv/xlsx/json/jsonl、HTTP 拉取 | Inventory 中「批量 LLM Judge / 离线评测集」类条目 | 执行不跑推理，只评判已有列 |
| S3 | 规范起草与迭代 | 新任务或新品类 | 自然语言描述 → AI 生成规范草稿 → 人工改 | **已落地**：AI 生成规范（Qoder/Cursor 已验） | 统一 rubric / 维度模板 | 草稿不落库，需人工审阅保存 |
| S4 | 发布前回归对比 | 同评测表、不同模型/规范/提示 | 多次执行保留快照；报告并列查看 | **已落地**：历史执行与报告；换配置重新执行 | 模型/Prompt 版本对比、防退化 | 缺自动 diff 看板（可进 backlog） |
| S5 | 机器标注可信度 | 高价值或争议样本 | 比例抽样 + 人工三档（正确/部份/错误） | **已落地**：阶段 4 抽检；写入 `inspection.*`；报告附严格/加权正确率 | 人机混合评测、抽检 SLA | 千级大规模抽检 **未验证** |
| S6 | 报告与汇报 | PM / QA / 算法负责人 | AI 提议指标 + 确定性计算 + 叙述 | **已落地**：AI 报告；md/json/csv；报告配置预设（开发中） | 审计留痕、对外汇报格式 | 手工 `metric_config` 仍走 API/CLI |
| S7 | 对话式编排评测 | 熟 Agent 用户 | `evalctl` + 会话时间线 | **已落地**：Agent 对话模式与工作区注入 | 降低平台学习成本 | 与五阶段 UI 互补 |
| S8 | 多 Agent 裁判 | 团队工具栈不一 | Qoder / Cursor 等 ACP Agent | **已落地**：适配器层；Cursor 小样本已验 | Inventory 中「工具链多样化」 | 高并发限流 **未充分验证**（REQ-010） |
| S9 | RAG / 检索增强问答 | 回答 + 引用片段 | 相关性、 groundedness、完整性 | **部分**：宽表可承载 context/answer 列；无内置 retrieval 指标插件 | Inventory 常见 RAG 评测 | 需规范维度设计；旧 RAG demo 已随模型重构移除 |
| S10 | 客服 / Agent 解析率 | 对话或单轮 prompt | Resolution rate、多轮轨迹 | **不直接覆盖**：本平台为表格式离线标注，非对话轨迹评测 | 常与 Atlassian Rovo Evals 等重叠 | 可导出 CSV 做前置数据，评判仍在 S2 |
| S11 | 平台内置 Agent 评测 | Rovo 等 | CSV 题库、accuracy / rubric | **不在范围**：由各自 SaaS 提供 | Inventory 中平台原生 eval | AlgoEval 定位 complementary |
| S12 | 在线 / 生产监控 | 流量采样 | 实时指标、告警 | **不在范围** | Inventory 中 online eval | 未来可通过 HTTP 拉取采样表间接支持 |

## 按角色的典型路径

| 角色 | 主要场景 ID | 路径摘要 |
| --- | --- | --- |
| 算法 / ML | S2, S4, S5 | 准备含输出的评测表 → 写/生成规范 → 选 Agent+模型执行 → 可选抽检 → 出报告对比版本 |
| QA | S1, S5, S6 | 定义维度与抽检比例 → 校准裁判 → 用正确率评估是否可发布 → 归档宽表与报告 |
| PM / 负责人 | S6, S4 | 看 AI 报告与分桶指标 → Bo sync 用 Markdown/JSON 说明质量与风险 |

## 与 Confluence 同步说明

1. 打开 [Inventory Dec 2026](https://visable.atlassian.net/wiki/spaces/QA/pages/954171642/AI+Evaluation+current+inventory+Dec+2026)，将表中每一行映射到上表「组织盘点对齐」列，并补充缺失场景为 S13+。
2. 打开 [Bo sync prep](https://visable.atlassian.net/wiki/spaces/QA/pages/944734238/Bo+sync+prep+AI+evaluation+Dec+2026)，把会议决策、优先级、负责人写入 `pm/project-plan.md` §2、§7 及 `pm/requirements/backlog.md` 新 REQ。
3. 本文件与 `capability-inventory.md` 在 Wiki 有更新时同批修订，并在 `project-plan.md` 进展快照中注明日期。