# AlgoEval Copilot

面向算法效果离线评测的本地工作台：交互统一到项目级**四阶段引导工作流**（① 评测种子 → ② 评测数据 → ③ 评测配置 → ④ 汇总报告），并保留 Agent 对话视图（左侧历史会话、中间对话与交互事件、右侧 Agent / 业务配置）。通过 **ACP（Agent Client Protocol）** 接入本地通用 Agent（默认本机 Qoder CLI），由平台负责数据集对齐、指标计算、基线对比与报告导出，保证指标可复现、结果可追溯。

核心能力：

- **ACP 原生接入**：`qoder --acp`（stdio JSON-RPC），流式消息、工具调用、审批请求、运行模式切换、会话恢复；内置测试 Agent 用于无模型依赖的协议联调。
- **本地 Agent 发现与自定义入口**：新建会话自动检查已保存入口及 Qoder、Gemini、OpenCode、Cursor、Claude/Codex ACP 适配器的已安装命令，可保存自定义命令、参数与环境引用；发现和健康检查不启动进程，点击创建后才验证 ACP 并按需认证。Cursor 支持默认未勾选的会话级工作区信任确认，已有信任报错可确认后重新连接，不自动重发消息或修改全局审批权限。
- **三类结果来源**：阶段 2 上传被测系统输出（JSONL / CSV / XLSX，可自定义样本 ID / 预测值 / 对象字段映射与 metadata 字段）、本机命令、HTTP 接口（batch / per_sample，含 headers / 密钥环境变量 / 并发 / 超时 / 重试高级配置）。
- **数据集导入与标注作业（P1）**：评测种子（原始数据）直接导入为**项目级数据集**（本地表格 csv/xlsx/json/jsonl 上传同步导入，或 HTTP 拉取异步导入），数据集同时保留导入溯源（来源 / 字段映射 / 校验和 / 状态）与归一化评测输入；**标注作业**（agent；human 作业可读/可导入）把 Qoder 规则评分落地为可复用的**派生结果集**（带 provenance 与修订），宽表快照按评判作业引用这些派生集（每个作业一列评分）。运行内 inline judge 已统一移除，agent 作业评分列自动绑定最新修订派生集。
- **结果浏览**：阶段 2「历史结果集」内置结果浏览器，按项目查看已保存的产品输出，仅显示当前种子数据集的获取类（上传 / 接口 / 命令）结果集，支持名称 / 文件名搜索、刷新、分页（含 failed / pending，仅 ready 可选用）、分页预览与重命名；原始文件保留附加字段，无需先发起评测。
- **六类任务 + 结构化对象**：分类、排序 / 推荐、文本生成（含 LLM Judge）、回归、RAG 与离线 Agent；另有 `structured` 结构化对象类型（如 RFQ 的 `{title, description, quantity, quantityUnit}` 输出），仅用评判作业宽表快照评分。内置指标插件接口。
- **RAG 第一阶段**：结构化问题、参考答案与检索结果导入，检索 Recall@K、Qoder 回答正确性和忠实度评分；两个模型指标独立配置与缓存，仅开始评测才可能消耗额度。
- **离线 Agent 第一阶段**：导入状态快照和工具轨迹，受限 JSON Pointer 成功条件校验、工具名称／参数子集一对一匹配；失败与缺失结果纳入成功率分母，不执行或重放工具。
- **完整评测闭环**：数据集 → 结果集 → 评测运行 → 分桶分析 → 基线对比（普通评测）→ Markdown + JSON 报告包。
- **宽表快照（评判作业评分列）**：阶段③勾选多个评判作业，每个作业产出一列评分（agent 作业发起执行时先重跑取最新修订，human 作业保持待评、运行后回填）；待评预测统一取阶段②主结果集，参考值统一取数据集 label。允许缺少参考值；评分原始数据冻结在快照里，报告时可调整列筛选、分桶与每列通过阈值覆盖（仅影响该报告展示）。按评分列展示，不合成总分；支持同数据集快照运行间的回归对比（regression / fix / changed_output / new / removed 清单）与「零回归 + 人工批准」晋升门禁。参考值比对（reference 维度）已移除，规则比对仅保留在原生任务的标准指标模式。
- **结构化对象（中等档）**：`structured` 任务接受对象 prediction；上传时可用对象字段映射把多列拼成对象，`elapsed` / `http_code` / `retries` 等列可并入样本 metadata 并用于分桶。评分复用评判作业评分列（机评 / 人工）；不含规则 DSL 引擎、performance 维度或在线 OAuth2 / Confluence / Jira 集成。
- **Agent 编排**：工作区注入 `evalctl` CLI 与 `AGENTS.md`，Agent 可查看配置、发起评测、对比和生成报告，事件自动写入会话时间线。
- **单一全流程示例**：左栏「载入全流程示例」创建结构化 RFQ 项目，端到端覆盖四阶段引导工作流：评测种子数据集 → 模拟被测系统输出（演示）与双模拟 judge 派生集 → 双 Agent judge 作业评分列宽表快照（多字段评审 + 报价要素完整性，全机评模拟）→ 报告。打开即四阶段完成、各阶段配置预填、无 stale；structured 没有确定性参考比对插件，评估全部经评判作业评分列；全程不调用真实模型，模拟作业重跑仍产出模拟输出；自建真实 agent 作业运行才调用 Qoder。再次载入复用同一项目与记录。
- **确认删除**：按项目 ID 选择删除对象，显示关联数据数量并要求输入完整项目名；运行中任务或过期确认会阻止删除。

## 帮助站

在线访问：[AlgoEval Copilot 帮助站](https://chaochen-cloud.github.io/algo-eval-copilot/)。帮助站已部署到 GitHub Pages，仅提供静态文档，不包含本地数据或后端服务。

工作台右上角的 **帮助导引** 提供四阶段评测流程、全流程示例入口、当前任务的专属指南与常见问题入口；无会话或侧栏收起时仍可打开。文档在新标签页打开，不会触发评测、调用模型或执行工具。

中文帮助站位于 [`docs/`](docs/index.md)，基于 VitePress，独立于评测工作台。安装 npm 依赖后，运行 `npm run docs:dev`，访问 <http://127.0.0.1:4174>；用 `npm run docs:build` 生成静态产物。推送到 `main` 的变更涉及 `docs/**`、根目录 `package.json` / `package-lock.json` 或 `.github/workflows/docs-pages.yml` 时，帮助站会自动构建部署；仅修改普通业务代码或 README 不触发部署，仍支持手动发布。GitHub Pages 配置、子路径预览和发布步骤见 [维护与发布帮助站](docs/reference/publishing.md)。

## 快速开始

环境要求：Python 3.12（uv 管理）、Node.js 20+、npm；接入真实 Agent 需要本机已安装并登录 Qoder CLI（`qoder login`，可通过 `qoder --version` 检查）。

```bash
# 1. 安装依赖
uv sync --directory apps/server --python 3.12
npm install

# 2. 同时启动后端 (127.0.0.1:8000) 与前端 (127.0.0.1:5173)
npm run dev
```

打开 <http://127.0.0.1:5173>。首次使用通过**新建项目弹窗**（名称 / 任务类型 / 描述）创建项目，随后按四阶段推进：① 导入项目数据集（上传 / HTTP）或选用历史数据集；② 选用历史结果集或获取待评数据（上传被测系统输出 / 调用被测接口 / 本机命令）；③ 勾选评判作业或配置指标并命名运行后发起执行；④ 配置报告结构并生成报告。想直接查看完成态，点击左栏 **「载入全流程示例」**：结构化 RFQ 项目打开即四阶段完成（模拟 generate/双 judge）、配置卡预填、无 stale，全程不调用模型；再次点击复用同一项目。旧的六类 / LLM Judge / 组合评估示例入口已移除。

也可以分开启动：

```bash
npm run dev:server   # apps/server: uv run uvicorn app.main:app --port 8000
npm run dev:web      # apps/web: Vite dev server, /api 代理到 127.0.0.1:8000
```

所有数据保存在 `workspace/`（SQLite `app.db`、数据集 / 结果 / 运行 / 报告产物、会话工作目录）。需要完全重置时，应先停止服务并备份数据库和文件；启动时会自动初始化 Agent 配置与默认项目。

## 重复示例清理与保留规则

已有重复示例应先核对清单并备份，再按项目 ID 确认删除：保留分类、排序、文本生成、回归各自最新的完整示例，并额外保留有关联会话的项目，不清理普通业务项目。完整示例需具备数据集、两版预测、已完成的评测及可用的对比报告。清理后分类仍有两个同名项目，可能是为了同时保留最新示例与旧会话，不是重复渲染。

一次本地维护已按此规则清理 9 个旧示例，保留 6 个项目及所有会话；该数量仅用于说明清理结果，并非软件预设。维护备份位于 `workspace/.cleanup-backups/<批次>/`。程序不会自动批量清理，界面单项目删除也不会自动生成该维护备份。详细步骤见 [清理旧重复示例](docs/guide/getting-started.md#清理旧重复示例) 与 [确认删除项目](docs/guide/getting-started.md#删除项目)。

## 界面与使用流程

- **左栏**：项目切换、新建项目（聚焦工作流内联表单）、新建会话、按时间分组的历史会话（运行中 / 等待审批 / 异常状态）、搜索、载入全流程示例。
- **中栏**：引导工作流（四阶段推进与阶段回改）与对话视图切换；对话时间线统一渲染用户消息、Agent 文本、思考过程、工具调用、Agent 计划、审批卡片、评测运行卡片（指标实时更新）、结果集状态、报告卡片与错误信息。
- **右栏**
  - `Agent`：新建会话默认 Agent、健康检查、当前会话的 ACP 会话 ID / 工作目录 / 运行模式（Qoder 支持 Default、Accept Edits、Auto、Don't Ask、Yolo），以及命令 / 参数 / 环境变量编辑。
  - `业务配置`：项目任务类型、默认指标与参数、分桶字段、数据集预览、评测运行列表。

一次典型流程：

1. 在引导工作流内联新建项目，选择任务类型（六类 + structured）；默认指标与分桶字段可在右侧 `业务配置` 调整。
2. 阶段 1 导入项目数据集（指定字段映射、参考值策略与分桶字段），或选用历史数据集。
3. 阶段 2 获取待评数据：上传被测系统输出（可自定义字段映射）/ 调用被测接口（含高级配置）/ 本机命令 / 已有结果集浏览器选用。
4. 阶段 3 勾选评判作业（或配置普通指标）、命名运行后 **发起执行**（先顺序重跑选中的 agent 作业，再冻结宽表快照）；阶段 4 查看 / 导出宽表（样本 × 评分列，折叠 JSON 或展开多列），配置报告结构（含评分列选择与通过阈值覆盖）并生成报告。
5. 在运行详情中查看指标、数据质量、分类别指标 / 混淆矩阵 / Judge 理由、分桶指标与样本得分；在「对比」页选择基线运行查看指标差异、分桶差异与样本胜负；在「报告」页生成并下载报告包。
6. 或者新建会话，让 Agent 通过 `evalctl` 完成同样的操作；运行与报告会实时出现在对话时间线中。

同一数据集有的样本带标注、有的不带时，导入数据集时选择 **允许缺少参考值**，阶段 3 会自动使用 **宽表快照**。勾选评判作业后发起执行；只有重跑 agent 作业才可能调用 Qoder。human 作业评分列在运行完成后于详情选择 **导入人工评分**，更新当前样本和报告；之前导出的报告仍是原修订。参见[混合评分示例](docs/guide/evaluation.md#混合评分示例)和[报告修订说明](docs/guide/reports.md#宽表快照报告与修订)。

阶段 2「已有结果集」浏览器按创建时间倒序查看记录，筛选数据集和来源，预览原始产品输出及附加字段；列表分页展示，内容每页最多 20 行。原始文件不可用时显示规范化记录；准备中、失败或文件缺失会明确提示，仅 ready 结果集可选用。历史查看不创建评测，不调用 Agent。详细操作见 [查看历史结果集](docs/guide/evaluation.md#查看历史结果集)。

> 说明：旧版「新建评测」向导的多数据集选择器已随向导一并移除——引导工作流按项目单数据集推进；需要评测其他数据集时，在阶段 1 重新导入或选用历史数据集。

## 数据契约

### 数据集

- 支持 `.jsonl`、`.json`（对象数组 / 带数组字段的对象）与 `.csv`；每一行一条样本。
- 样本 ID 字段（默认 `sample_id`）必填且唯一；标注字段（默认 `label`）默认必需。使用 **允许缺少参考值** 后可以省略标注列、逐行省略、填 `null` 或留空 CSV 单元格。`0`、`false` 和合法的空相关集不是缺失；已提供的参考值仍须符合任务类型。
- 允许缺少参考值的数据集只能用于宽表快照；要求参考值的数据集可选普通评测或宽表快照。分桶字段（metadata）默认为除 ID / 标注外的全部字段，也可在上传时指定。
- 不同任务类型的标注格式：

| 任务类型 | `label`（标注） | 结果值（默认 `prediction`） |
| --- | --- | --- |
| classification | 类别标签（标量） | 预测类别（标量） |
| ranking | 相关 ID 列表（如 `["a","b"]`），或 `{ID: 相关度}`，也支持 `[{"id":"a","grade":2}]` | 有序 ID 列表（JSON 数组，或 `a,b,c` 字符串） |
| generation | 参考文本，或参考答案数组 | 生成文本 |
| regression | 数值 | 数值 |
| structured | 可选约束 / 期望类别（任意 JSON，建议配合 **允许缺少参考值**） | 非空 JSON 对象（如 `{title, description, quantity, quantityUnit}`），须使用评判作业宽表快照 |

### 结果来源

创建结果集时指定 `sample_id_field` 与 `value_field`（默认 `sample_id` / `prediction`），按样本 ID 与数据集对齐；重复 ID 会直接拒绝，缺失 / 多余 / 无效样本会在评测运行的「数据质量」中单独统计。

- **对象预测映射（可选）**：上传或命令 / HTTP 来源可配置 `value_fields`（`{"预测字段":"来源字段"}` 对象或字段名数组），把多列拼成对象 prediction，适合 rfq-creator-ai 的 raw-results 平铺输出；`metadata_fields` 把 `elapsed` / `http_code` / `retries` 等结果列并入样本 metadata，可用于分桶。不配置时保持单字段行为不变。

- **上传文件**：`.jsonl` / `.json` / `.csv`，每行包含样本 ID 与预测值字段。
- **本机命令**：不经过 shell 直接执行 `command + args`，可配置 `cwd`、`env`、`timeout_seconds`、`output_file`（默认 `predictions.jsonl`）。
  - 平台注入环境变量：`EVAL_DATASET_PATH`（标准化数据集 JSONL）、`EVAL_OUTPUT_PATH`（输出文件绝对路径）、`EVAL_DATASET_ID`、`EVAL_RESULT_ID`、`EVAL_WORKSPACE`。
  - `command` / `args` / `cwd` 支持 `{dataset_path}`、`{output_path}`、`{workspace}` 等占位符。
  - 命令退出码非 0 或超时会失败并保留 `command.stdout.log` / `command.stderr.log`；未写输出文件时尝试解析标准输出。
- **HTTP 接口**：
  - `batch` 模式：`POST {"dataset_id", "samples": [{"sample_id","label","metadata","record"}]}`，响应为结果数组，或 `{"results": [...]}`（字段名可配 `batch_response_field`）。
  - `per_sample` 模式：逐条 `POST {"sample_id","label","metadata","record"}`，响应为 JSON 值，或含 `prediction` / `value` / 自定义 `response_field` 的对象。
  - 支持 `headers`（值可写 `${ENV_VAR}` 引用环境变量）、`api_key_env`（读取后作为 `Authorization: Bearer`）、`concurrency`、`timeout_seconds`、`retries`（仅对 5xx 与网络错误重试）。

## 指标说明

| 类型 | `type` | 指标与参数 |
| --- | --- | --- |
| 分类 | `classification` | `accuracy`；主 `precision` / `recall` / `f1` 由 `average`（`macro` 默认 / `weighted` / `micro` / `binary`）决定；`binary` 或提供 `positive_label` 时输出正类 P/R/F1；另含 `macro_f1`、`weighted_f1`、`micro_f1`、分类别指标与混淆矩阵。 |
| 排序 | `ranking` | `params.k_values`（默认 `[5, 10]`）：`ndcg@K`（指数增益）、`mrr`、`recall@K`、`hitrate@K`；预测中重复 ID 仅保留首次出现；无相关项时相关系数为 0。 |
| 生成 | `generation` | `exact_match`、`token_f1`；`normalize`（默认 `true`：NFKC、小写、去标点、合并空白）；`token_mode`：`whitespace`（默认）或 `char`（适合中文）。多参考答案取最大值。 |
| LLM Judge | `llm_judge` | 仅用于生成任务；固定使用本机 Qoder CLI 的独立 ACP 裁判会话，返回 `{"score": 数字, "reason": "..."}`，输出平均分与通过率。`transport=acp`、`agent_profile_id=qoder`；参数包括 `pass_threshold`（默认 `8`）、`min_score` / `max_score`（默认 0 / 10）、`rubric`、`timeout_seconds`（默认 120 秒）、`concurrency`（默认 1，最多 4）。不单独配置模型接口或 LLM Key。 |
| 回归 | `regression` | `mae`、`rmse`、`r2`（样本数 < 2 或方差为 0 时 `r2` 为空）。 |

LLM Judge 复用 Agent 页面中的 Qoder 配置和本机 `qoder login` 登录态，不再读取独立 LLM Key 或使用 HTTP 模型接口。每条样本创建独立裁判会话，评分输入仅包含规则、参考答案和预测；业务会话历史、evalctl 上下文不注入，工具、MCP、文件和终端操作禁用。只有显式开始评测才获取裁判连接：健康的已认证进程可跨评测复用，首次或失效时才创建并认证；每条样本仍创建独立会话，可能消耗 Qoder 额度。分数与理由经校验后缓存于该运行的 `judge_acp_cache.json`，缓存键包含 Qoder 配置、Rubric 与样本内容；分桶重算复用，新运行不复用旧缓存。旧 HTTP 评分缓存不混用。启动时转换现有项目的 Judge 配置，保留规则与阈值；历史运行记录不改写。

- 单个指标失败（例如 Qoder 裁判认证失败或评分超时）不会中断其他指标：运行会完成并在告警中提示；若全部指标失败则运行失败。
- 分桶字段来自数据集的 metadata；每个桶重新计算全套指标（最多展示样本数最多的 30 个取值）。
- 普通评测对比时校验两次运行必须同数据集、同任务类型且均已完成。样本胜负按任务主指标计算（分类 `accuracy`、排序最大 K 的 `ndcg@K`、生成 `token_f1`、回归 `mae`），样本级翻转基于主指标的逐样本得分。宽表快照运行之间使用回归对比：按样本 × 评分列生成 regression / fix / changed_output / new / removed 清单，晋升门禁要求零回归 + 当前修订的人工批准（`POST /api/runs/{id}/promotion`）；快照与普通运行不能互相对比。
- 报告导出为 zip：`report.md`、`report.json`，以及候选 / 基线的样本级 `samples.jsonl`。

## RAG 与离线 Agent 评测

新建项目可以选择 `rag` 或 `agent`，不改变原四类示例或历史运行。沿用 JSONL／JSON 使用 `sample_id`、`input` 和结构化 `label`；选择 **允许缺少参考值** 时可以不填 `label`，但 RAG 的 `input.question` 和 Agent 的 `input.goal` 仍必填。预测文件每条包含 `sample_id` 和结构化 `prediction`；额外信息应放在 `prediction` 对象内，避免标准化时丢失。

- **RAG**：`input.question`；`label.references`、`label.relevant_ids`；`prediction.answer`、`prediction.retrieved_contexts=[{id,text}]`。检索召回默认 K=5、10；正确性与忠实度默认 0–10 分，分别使用参考答案与实际检索证据，不自动附带 metadata。缺少对应证据不编造评分，缓存包含问题与上下文。
- **Agent**：`input.goal`；`label.checks=[{path,op,value}]`（JSON Pointer、`eq`／`exists`），`label.expected_tool_calls=[{name,arguments}]`；`prediction.status`、`final_state`、`tool_calls=[{name,arguments,status,result}]`。仅允许上传／复用离线轨迹，不支持 command／HTTP 来源；成功要求完成状态与全部规则满足，缺失、无效、失败、超时均纳入分母。

样本页可展开输入、检索证据、状态检查和工具匹配，报告包保留完整结构化数据。Agent 校验只针对上传的快照，不独立证明真实业务操作；RAG 模型指标使用模拟裁判验证输入、缓存与失败处理，未发起真实 Qoder RAG 评分。完整格式、配置与指标口径见 [RAG 第一阶段](docs/guide/evaluation.md#rag-评测-第一阶段) 和 [Agent 离线评测](docs/guide/evaluation.md#agent-离线评测-第一阶段)。

## 结构化对象与快照回归门禁（中等档）

新建项目选择 `structured`（结构化对象）。 prediction 为非空 JSON 对象；参考值多为约束 / 期望类别而非 golden 文本，建议上传数据集时选择 **允许缺少参考值**。该类型没有参考指标插件，评测强制使用评判作业宽表快照，评分列来自机评 / 人工作业。

- **rfq raw-results 导入**：结果文件每行如 `{"sample_id":"q1","title":"…","description":"…","quantity":3,"quantityUnit":"件","elapsed":1.2,"http_code":200,"retries":0}`。上传时设置对象字段映射 `{"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}`、metadata 字段 `elapsed,http_code,retries`，即得到对象 prediction 与可分桶的运行元数据。嵌套 `prediction` 对象的单字段上传同样支持。
- **快照回归对比**：同数据集的两次已完成快照运行可在「对比」页比较，按样本 × 评分列输出 regression（评分失败或得分下降）、fix（失败转已评分或得分提升）、changed_output（输出变化但得分未回归）、new / removed（新增 / 移除的单元或样本）清单。待评 / 不适用不计为回归。
- **晋升门禁**：零回归 + 当前修订的人工批准（记录批准人、备注与修订号）才判定通过；人工回填产生新修订后批准自动失效，需重新批准。对比报告包含门禁状态与全部清单。

以上能力已在隔离工作区通过后端测试与前端构建验证（agent 作业使用模拟裁判）；未用真实 Qoder 验证 structured 任务的评分质量。规则 DSL 引擎、performance 维度、在线 OAuth2 与 Confluence / Jira 集成不在本档范围。操作细节见 [结构化对象评测](docs/guide/evaluation.md#结构化对象评测-中等档) 与 [快照回归对比与晋升门禁](docs/guide/evaluation.md#快照回归对比与晋升门禁)。

## 数据集导入 / 标注作业 / 宽表快照引用（P1）

目标流程：先导入项目数据集（原始数据）→ 选评测方式（模板任务，或 LLM/Agent 像人一样再标注产出新结果数据）→ 平台对最终数据做宽表快照评测。

- **项目级数据集**（工作区级资产层已移除）：`POST /api/datasets`（multipart 上传，可选 `field_mapping` JSON，映射键覆盖扁平字段参数）同步导入并按项目任务类型校验标注；`POST /api/datasets/http`（JSON `source_config`）异步导入，状态 pending → running → ready / failed；`POST /api/datasets/preview` 先预览字段供映射（不落库）；`GET /api/datasets/{id}/preview` 支持 offset/limit 分页，未就绪返回 409。支持 csv / xlsx（openpyxl）/ json / jsonl 与 HTTP 拉取（GET/POST + 鉴权 + 重试）。数据集持久化 `source_type` / `source_config` / `field_mapping` / `checksum` / `status` / `error` 溯源。
- **标注作业**：`POST /api/annotations` 建 agent / human 作业；agent `POST /annotations/{id}/run` 调本机 Qoder 裁判逐样本评分（失败隔离），human `POST /annotations/{id}/import` 导入评分文件。两者都经 `finalize_result_rows` 物化 `provider_type=annotation` 的**派生结果集**，`provider_config.provenance` 记录 job id / rubric sha256 / rule_version / 裁判 identity / agent_info；重跑产生新修订新结果集，旧集不可变可读。`PATCH /annotations/{id}` 编辑作业配置（只影响未来快照，历史修订不变，改规则未重跑标 `config_stale`）；`DELETE /annotations/{id}` 删除作业——被历史快照或其他作业引用则归档（保留记录、默认隐藏），无引用则级联删除派生集与文件，运行中引用拒绝；单条历史修订永不删改。
- **宽表快照 per-job**：`POST /api/runs` 传 `annotation_jobs`（评判作业 ID 列表，1–20 个），每个作业生成一列评分，列 id = 作业 id（跨运行稳定，便于回归对比）；待评预测固定取运行主结果集（阶段②产出），参考值统一取数据集 label。agent 作业自动绑定最新就绪修订派生集（存在 / ready / 同项目 / 同数据集 / provider_type 校验在创建运行时执行），human 作业保持 pending + 运行级导入。旧 `combination` 维度 payload 返回 400 迁移错误；参考值比对（reference）已移除。
- **迁移说明**：历史运行的 stored plan / samples 不改写、仍可读取与生成报告、参与对比（旧维度 id 与新作业 id 列对比会呈现全部 new / removed）；启动时 `BEGIN IMMEDIATE` + inspect 自迁移为 `datasets` 新增 `source_type` / `source_config` / `field_mapping` / `status` / `error` / `updated_at` 列，旧库存在 `data_assets` 表时按 `asset_id` 回填溯源后删除该表（`datasets.asset_id` 保留为不再使用的可空孤儿列）；checksum 语义不变。六类任务、structured 与晋升门禁行为不变。

CLI：`evalctl datasets {preview,upload,import-http,list,show}`、`evalctl annotations {create,run,import,list,show}`。详见 [CLI 参考](docs/reference/cli.md) 与 [评测指南](docs/guide/evaluation.md)。本档后端已通过 213 项测试（含数据集 xlsx/HTTP 导入、字段映射覆盖、自迁移回填与幂等、标注修订、作业评分列、缺失标注、legacy 拒绝与旧运行可读、报告阈值覆盖）；前端已提供阶段 1 数据集导入面板（上传表格 / HTTP → 预览 → 字段映射 + 参考值策略）、数据集历史浏览器（搜索 / 预览 / 用作种子 / 重命名，当前种子置顶、其余按创建时间倒序）、标注作业弹窗（agent rubric 编辑 / human 导入 / run 重跑修订）、阶段③作业勾选单面板与「建标注作业」快捷、运行详情逐单元 provenance 展示。

## ACP 接入

```
浏览器 (React + Vite)
  │ REST + SSE
FastAPI (apps/server)
  ├─ ACP Client：stdio 换行分隔 JSON-RPC；initialize / authenticate / session/new / load / prompt / cancel / set_mode
  │    ├─ 回调实现：fs/read_text_file、fs/write_text_file（限制在会话工作区）、terminal/*、session/request_permission
  │    └─ 事件归一化：agent_message_chunk → agent_message_delta；tool_call / tool_call_update；plan；current_mode_update
  ├─ SessionManager：会话快照、工作区、审批代理、取消看门狗、进程重启与 session/load 恢复
  ├─ Eval Engine：结果来源 / 指标注册表 / 运行队列 / 对比 / 报告
  └─ SQLite + workspace
packages/acp-test-agent   内置 ACP 测试 Agent（Node，不调用模型）
```

### Qoder CLI（默认真实 Agent）

- 实测 Qoder CLI 1.2.4 原生支持隐藏参数 `--acp`，`initialize` 返回协议版本 1、`loadSession: true` 与模式列表；无需额外适配层。
- 普通对话在 `initialize` 后先尝试 `session/new` 或 `session/load`，优先复用本机登录态；只有 Agent 明确返回需要认证时，才调用 `authenticate`（优先选择 `qodercli-login`）并重试连接。每次连接最多认证一次，超时、进程退出或其他错误不会触发登录；认证失败不会悄悄改建新上下文，也不会自动重发对话提示。未登录时可先在终端执行 `qoder login`。
- 默认模式 `Default` 下，工具调用会通过 ACP `session/request_permission` 发起授权，在时间线渲染为审批卡片（允许一次 / 始终允许 / 拒绝）。Qoder 的选项会映射为 `proceed_once`、`proceed_always_and_save` 与 `cancel`；「始终允许」会在本会话后续请求中自动选择 allow 选项。也可以在右侧切换为 `acceptEdits`、`auto`、`dontAsk`、`yolo` 等模式。
- 会话创建时的项目与 Agent 配置会保存为快照；修改 Agent 配置只影响新会话。服务重启后，历史记录完整保留；Agent 支持 `loadSession` 时自动续接（Qoder 支持），否则会提示并在工作区开启新的 Agent 上下文。

本次普通会话变更通过全部 95 项后端测试；已在 Qoder CLI 1.2.4 上通过隔离后端真实 HTTP 接口验证创建与后端重启后的恢复，原 ACP 会话 ID 保持不变，`authenticate` 调用 0 次，真实 Qoder 的 `session/prompt` 调用 0 次。未验证真实模型对话或过期登录的浏览器交互。当前运行的后端需重启后生效，请先等待运行中的任务结束；详见 [普通对话的登录态复用](docs/guide/agent.md#普通对话的登录态复用)。

### 已认证裁判进程复用

同一后端进程内的裁判连接池最多保留 4 个已认证 Qoder 进程，每个连接一次只服务一个工作线程。成功评分后保留连接，后续评测只创建新的独立会话，不再次认证，也不共享业务对话历史。首次使用、扩容或进程失效时按需连接。

启动命令、参数或环境变量变化会淘汰旧连接；忙碌连接完成当前工作后关闭，其他评测不会被强行中断。修改名称或保存相同启动配置不重新认证。认证失效、超时或连接异常不自动重发评分；后端关闭会清理连接池。重启后端会清空缓存，切换账号或更新 CLI 后建议重启。

连接池目录是 `workspace/.judge-runtime/`，样本会话目录在对应运行的 `judge/` 下。此优化使用假的 ACP 客户端测试跨评测复用、并发隔离、配置失效与取消清理，未发起真实评分；下述历史实机验证不包含新连接池的真实跨评测评分。详见 [已认证进程复用](docs/guide/agent.md#已认证进程复用)。

### 独立 Qoder 裁判的验证范围

LLM Judge 复用本机 Qoder 登录态，但使用独立 ACP 进程、工作目录和逐样本会话，不复用业务聊天上下文；`dontAsk` 模式下禁用工具与 MCP，客户端文件读写、终端能力均关闭。

2026-12-24 已使用当前裁判参数，在 **Qoder CLI 1.2.4 / ACP v1** 上完成真实 `initialize` 握手和 `qodercli-login` 认证，并创建两个 ID 不同、未复用业务历史的裁判会话，均成功设为 `dontAsk`。本次没有发送 `session/prompt`，未实际评分；测试进程和临时工作区已清理。

此结果只验证连接、认证和会话创建，不证明实际评分质量或未来登录态。评分解析、缓存和失败清理由假的 ACP 客户端测试；真实评分须另行明确启动。Agent 页健康检查仅检查可执行命令和配置的绝对脚本路径，不执行程序或查询版本，不能代替完整认证验证。详见 [独立裁判会话的实机验证](docs/guide/agent.md#已完成的实机验证)。

### 内置测试 Agent

`内置测试 Agent` 位于 `packages/acp-test-agent/index.mjs`，仅用于验证协议链路：流式文本、思考片段、工具调用及状态更新；消息中包含「权限 / 审批 / permission / approve」时会发起审批请求；包含「慢速 / slow」时会放慢输出，便于测试取消。不支持 `loadSession`。

### 会话工作区

每个会话在 `workspace/sessions/{session_id}/` 下拥有独立工作区：

- `AGENTS.md`：当前项目快照、任务类型、默认指标、`evalctl` 用法与工作规则。
- `.agent/bin/evalctl`：指向服务端 `evalctl` 的包装脚本，已加入 Agent 进程 `PATH`。
- 平台向 Agent 进程注入 `EVAL_API_URL`、`EVAL_SESSION_ID`、`EVAL_PROJECT_ID`、`EVAL_WORKSPACE`。
- 环境变量默认只继承基础项（`HOME`、`PATH`、语言、代理 / 证书、`QODER_*` 等），不会把全部密钥下发；Agent 配置里可额外指定 `env`。
- Agent 的 `fs/*` 与 `terminal/create` 的路径被限制在会话工作区内。

### 时间线事件

`user_message`、`agent_message_delta`、`agent_thought_delta`、`tool_call`、`tool_call_update`、`plan`、`permission_request`、`permission_resolved`、`session.status`、`session.mode`、`turn.completed`、`result_set.status`、`eval.run`、`report.created`、`system_notice`、`error`。前端通过 SSE（事件序号 `seq` 单调递增，可断线续传）消费，数据库保存完整历史用于回放。

## evalctl

`evalctl` 是给 Agent 使用的平台 CLI，安装于服务端 Python 环境（`uv run evalctl`），会话工作区中可直接调用。自动读取 `EVAL_PROJECT_ID`、`EVAL_SESSION_ID` 与 `EVAL_API_URL`。

```bash
evalctl projects list
evalctl projects show
evalctl datasets list
evalctl datasets show <dataset_id> --preview 5
evalctl datasets upload data.jsonl --name "测试集 v1" --metadata-fields channel,difficulty
evalctl results list --dataset <dataset_id>
evalctl results create --dataset <dataset_id> --name "v2 预测" \
  --provider-type command --config '{"command":"python3","args":["/absolute/path/to/predict.py"]}'
evalctl runs create --dataset <dataset_id> --result-set <result_set_id> --name "v2 候选"
evalctl runs show <run_id>
evalctl compare <run_id> --baseline <baseline_run_id>
evalctl reports create --run <run_id> --baseline <baseline_run_id> --title "v1 → v2 对比"
```

- `runs create` 默认等待完成，支持 `--no-wait`。普通评测用 `--metrics` 覆盖项目默认指标；`--slice-fields` 缺省用项目默认分桶字段。
- 宽表快照使用 `datasets upload --reference-policy optional`（仅当允许缺少参考值时）和 `runs create --jobs <作业ID,...>`（不与 `--metrics` 同传；旧 `--combination` 已移除）。用 `runs show <run_id> --json` 获取当前修订，再执行 `runs import-human-scores <run_id> scores.csv --expected-revision <revision>`。`compare` 与 `reports create --baseline` 支持快照运行间的回归对比与门禁；对象导入用 `results upload --value-fields … --metadata-fields …`。详见 [CLI 宽表快照示例](docs/reference/cli.md#宽表快照和人工评分)。
- 在会话中调用时，运行与报告事件会自动推送到当前会话时间线；`runs show` 等查询子命令支持 `--json`。

## 工程结构

```
algo-eval-copilot/
├─ apps/
│  ├─ server/                  FastAPI 后端（uv 项目）
│  │  ├─ app/
│  │  │  ├─ main.py            应用入口、种子数据、重启恢复
│  │  │  ├─ routes.py          REST + SSE 路由
│  │  │  ├─ acp/               ACP 客户端、独立 Qoder 裁判、会话管理器与健康检查
│  │  │  ├─ eval/              指标、结果来源、运行器、对比、报告
│  │  │  ├─ services/demo.py   示例项目
│  │  │  ├─ cli.py             evalctl
│  │  │  └─ models.py / schemas.py / serializers.py / events.py
│  │  └─ tests/                pytest（基础指标、RAG／Agent 指标与导入闭环、历史结果集、裁判缓存与认证复用、普通会话恢复、确认删除与回滚、审批）
│  └─ web/                     React + Vite + TypeScript 前端
│     └─ src/components/       三栏工作台、时间线、配置面板、评测 / 报告弹窗
├─ packages/acp-test-agent/    测试用 ACP Agent（Node）
├─ scripts/dev.sh              一键启动前后端
└─ workspace/                  运行时数据（已 gitignore）
```

## 配置项

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AEC_WORKSPACE_DIR` | `<repo>/workspace` | 数据与产物根目录 |
| `AEC_DATABASE_URL` | `sqlite:///<workspace>/app.db` | 数据库连接串 |
| `AEC_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | 注入 Agent 的 `EVAL_API_URL`；如修改后端端口 / 主机，需要同步设置，否则 `evalctl` 无法访问 |

LLM Judge 无独立模型 Key 环境变量；裁判使用本机 Qoder 的账号与模型配置。HTTP 算法结果来源的鉴权配置与 Judge 无关，仍可按需使用。

## 测试与构建

```bash
npm run test:server   # cd apps/server && uv run pytest -q
npm run build:web     # tsc --noEmit && vite build
```

后端测试覆盖：四类指标与已知数值、LLM Judge 打分与缓存、数据集 / 结果集校验、三种结果来源（上传 / 命令 / 批量与逐条 HTTP）、评测运行、对比、报告与 zip、ACP 客户端 fs / terminal / 审批、会话流式消息、允许一次 / 始终允许 / 拒绝、取消与并发拦截。

## 当前边界

- 本地单用户、无鉴权，默认监听 `127.0.0.1`，请勿直接暴露到公网。
- 评测任务在 FastAPI 进程内以 asyncio 任务执行；服务重启会把排队中 / 运行中的任务标记为失败，会话状态恢复为空闲，需要重新发起或继续对话（已完成的会话历史不受影响）。
- 项目支持确认后删除：左侧垃圾桶入口展示完整项目 ID 和关联数量，输入完整项目名后才能删除；有运行中任务或确认期间数据发生变化时拒绝删除。删除关联数据库记录和平台工作区产物，不影响其他项目、Agent 配置或外部脚本。数据集 / 运行尚无单独删除接口，数据集与结果集为不可变快照。
- 报告导出为 Markdown + JSON + zip，不包含 PDF。
- 分桶最多保留样本数最多的 30 个取值（会标注截断）。
- Qoder CLI 的 `--acp` 为当前版本的隐藏参数（1.2.4 实测可用）；若未来版本变更，可在右侧 Agent 页调整启动参数，或切换到其它原生支持 ACP 的 Agent。Qoder 在 `--acp` 模式下可能需要保持本机登录态。
