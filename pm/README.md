# 项目管理目录（pm/）

本目录存放 AlgoEval Copilot 的项目管理文件，由 PM 维护，与帮助站 `docs/`（VitePress 构建产物来源）相互独立，不参与帮助站构建与部署。

## 目录结构

| 目录 / 文件 | 用途 | 对应阶段 |
| --- | --- | --- |
| `project-plan.md` | 项目计划：背景、需求范围、阶段、里程碑、Bo sync / Inventory 对齐 | 全程 |
| `requirements/backlog.md` | 需求池（REQ-xxx） | 需求收集与迭代 |
| `requirements/capability-inventory.md` | 组织 Inventory × 产品能力对照与验证状态 | 需求收集 |
| `requirements/scenarios-dec2026.md` | 已识别评测场景与 Inventory 映射表 | 需求收集、Bo sync |
| `requirements/interviews/` | 用户访谈记录（按需创建） | 需求收集 |
| `design/` | 系统设计文档、方案评审记录 | 系统设计 |
| `testing/` | 测试计划、用例清单、回归记录 | 测试 |
| `release/` | 发布检查清单、发布记录 | 上线 |

## 约定

- 需求条目统一登记在 `requirements/backlog.md`，编号规则 `REQ-xxx`，后续可同步到 Jira。
- 功能变更须遵守根目录 `AGENTS.md`：同一次变更内同步更新帮助站文档（`docs/`），本目录文件不替代帮助站文档。
- 文档中明确区分：已实现 / 仅准备完成 / 已验证 / 未验证，不将未执行的操作描述为已完成。