# AlgoEval Copilot

面向算法效果离线评测的本地工作台：交互统一到项目级**五阶段标注式评测工作流**（① 评测数据 → ② 评测配置 → ③ 评测执行 → ④ 评测抽检 → ⑤ 评测报告），并保留 Agent 对话视图（左侧历史会话、中间对话与交互事件、右侧 Agent 配置）。通过 **ACP（Agent Client Protocol）** 接入本地通用 Agent（默认本机 Qoder CLI），由平台负责规范快照、逐样本标注、度量聚合与报告导出，保证结果可追溯。

核心能力：

- **评测数据（阶段 1）**：导入**已含待评内容**的原始二维表（csv / xlsx / json / jsonl 上传，或 HTTP 拉取）。每行是一条样本，列任意——算法输出 / 回答 / 对象等待评内容，加可选参考与 `topic` / `channel` 等元数据；分页预览。评测表本身就是评测对象，执行不再生成预测。
- **评测配置（阶段 2）**：编写「标准规范」——结构化**标注维度** + 自然语言规则。每个维度含 `{id, name, rules, fields}`，字段定义类型（number / integer / boolean / string / enum / array）、评分范围或枚举值；另有全局规则与 `input_columns`（哪些原始列发给模型）。标注列命名为 `{维度 id}.{字段 key}`；规范 + 评测表生成「原始列 + 标注列」的**宽表骨架**预览。
- **评测执行（阶段 3）**：用 **Agent + 模型** 两级下拉选择裁判（默认 Qoder，可选 Cursor 等；模型来自所选 Agent 的 `--list-models`，支持手动输入）与并发数，经独立 ACP 裁判会话逐行标注——每条样本一次回合产出全部维度。结构化 JSON 输出逐字段校验（类型 / 评分范围 / 枚举），错误按字段隔离。SSE 实时进度（processed / total / 成功 / 失败），逐样本**过程查看器**（提示词 / 模型原始输出 / 解析字段 / 字段错误 / 耗时），支持取消。**模拟执行**模式产出确定性标注，不调用真实模型，用于演示与测试。
- **评测抽检（阶段 4，可选）**：从选中执行的宽表按比例随机抽样（1%–100%，记录种子可复现），人工逐条判定机器标注为**正确 / 部份正确 / 错误**。不建新表——打标直接写入宽表 `inspection.*` 列，元信息存执行目录 sidecar。统计严格正确率与加权正确率（部份按 0.5 计），作为评测数据质量参考。
- **评测报告（阶段 5）**：界面以 **AI 生成报告** 为主——AI 提议指标配置 → 引擎确定性计算真实指标 → AI 撰写分析叙述（数字可复现）；报告头部含数据集 / 规范 / Agent / 模型配置，已完成抽检时附「人工抽检」正确率段。也可经 API / CLI 手工配置度量（mean / pass_rate / distribution / count、group_by 分桶、filters 过滤）。生成 Markdown + JSON 并导出宽表 CSV；null / 错误值不计入分母。
- **ACP 原生接入**：`qoder --acp`（stdio JSON-RPC），流式消息、工具调用、审批请求、运行模式切换、会话恢复；内置测试 Agent 用于无模型依赖的协议联调。
- **本地 Agent 发现与自定义入口**：新建会话自动检查已保存入口及 Qoder、Gemini、OpenCode、Cursor、Claude/Codex ACP 适配器的已安装命令，可保存自定义命令、参数与环境引用；发现和健康检查不启动进程，点击创建后才验证 ACP 并按需认证。Cursor 支持默认未勾选的会话级工作区信任确认，已有信任报错可确认后重新连接，不自动重发消息或修改全局审批权限。
- **Agent 编排**：工作区注入 `evalctl` CLI 与 `AGENTS.md`，Agent 可查看配置、编排评测，事件自动写入会话时间线。
- **一键流水线**：各阶段配置存好后，一次 API 上传数据即按配置自动推进到报告（`POST /projects/{id}/pipeline-runs`）；抽检可选暂停等人工后 continue；异步运行记录+状态查询。
- **单一全流程示例**：左栏「载入全流程示例」（`POST /api/demo/eval`）创建「示例 · RFQ 标注式评测」项目：10 行 RFQ 询价单评测表 → 双维度规范（`completeness.score` 0–10 分 + `usability.verdict` PASS/WARN/FAIL）→ 模拟执行 → 已生成报告（mean / pass_rate / distribution，按 topic 分桶）。打开即核心阶段完成，全程不调用真实模型；再次载入复用同一项目与记录。
- **确认删除**：按项目 ID 选择删除对象，显示关联数据数量并要求输入完整项目名；运行中任务或过期确认会阻止删除。

## 帮助站

在线访问：[AlgoEval Copilot 帮助站](https://chaochen-cloud.github.io/algo-eval-copilot/)。帮助站已部署到 GitHub Pages，仅提供静态文档，不包含本地数据或后端服务。

工作台右上角的 **帮助导引** 提供五阶段评测流程、全流程示例入口与常见问题入口；无会话或侧栏收起时仍可打开。文档在新标签页打开，不会触发评测、调用模型或执行工具。

中文帮助站位于 [`docs/`](docs/index.md)，基于 VitePress，独立于评测工作台。安装 npm 依赖后，运行 `npm run docs:dev`，访问 <http://127.0.0.1:4174>；用 `npm run docs:build` 生成静态产物。推送到 `main` 的变更涉及 `docs/**`、根目录 `package.json` / `package-lock.json` 或 `.github/workflows/docs-pages.yml` 时，帮助站会自动构建部署；仅修改普通业务代码或 README 不触发部署，仍支持手动发布。GitHub Pages 配置、子路径预览和发布步骤见 [维护与发布帮助站](docs/reference/publishing.md)。

## 快速开始

环境要求：Python 3.12（uv 管理）、Node.js 20+、npm；发起真实评测执行需要本机已安装并登录 Qoder CLI（`qoder login`，可通过 `qoder --version` 检查）。

```bash
# 1. 安装依赖
uv sync --directory apps/server --python 3.12
npm install

# 2. 同时启动后端 (127.0.0.1:8000) 与前端 (127.0.0.1:5173)
npm run dev
```

打开 <http://127.0.0.1:5173>。首次使用通过**新建项目弹窗**（名称 / 描述）创建项目，随后按五阶段推进：① 上传或 HTTP 拉取已含待评内容的二维表；② 编写标注维度与规则，预览宽表骨架；③ 选择 Agent（默认 Qoder，可选 Cursor）与模型、并发数发起执行（或勾选模拟执行），实时查看进度与逐样本过程；④ 可选人工抽检，按比例抽样逐条判定正确率；⑤ 由 AI 生成报告（附抽检正确率参考）并下载。想直接查看完成态，点击左栏 **「载入全流程示例」**：RFQ 项目打开即核心阶段完成（10 行、双维度、模拟执行、报告已生成），全程不调用模型；再次点击复用同一项目。

也可以分开启动：

```bash
npm run dev:server   # apps/server: uv run uvicorn app.main:app --port 8000
npm run dev:web      # apps/web: Vite dev server, /api 代理到 127.0.0.1:8000
```

所有数据保存在 `workspace/`（SQLite `app.db`、评测表 / 执行宽表 / 过程记录 / 报告产物、会话工作目录）。需要完全重置时，应先停止服务并备份数据库和文件；启动时会自动初始化 Agent 配置与默认项目。

**评测域归档**：右栏「业务配置」可导出/导入单个项目的评测数据（含 `workflow`、评测表、规范、执行宽表与过程、报告产物，不含 Agent 对话会话），格式为 `.aecproj.zip`（`manifest.json` + `files/`）。导入会生成新项目并重新分配 ID；运行中执行或未就绪评测表时无法导出。

## 界面与使用流程

- **左栏**：项目切换、新建项目、新建会话、载入全流程示例；工作流模式显示五阶段导航（完成对勾，点击直达阶段），对话模式显示按时间分组的历史会话（运行中 / 等待审批 / 异常状态）与搜索。
- **中栏**：评测流程（带连接线的步骤条、阶段目标与「进入下一步」引导、阶段回改）与对话视图切换；对话时间线统一渲染用户消息、Agent 文本、思考过程、工具调用、Agent 计划、审批卡片、执行进度卡片、报告卡片与错误信息。
- **右栏**：`Agent` 页提供新建会话默认 Agent、健康检查、当前会话的 ACP 会话 ID / 工作目录 / 运行模式（Qoder 支持 Default、Accept Edits、Auto、Don't Ask、Yolo），以及命令 / 参数 / 环境变量编辑；`业务配置` 页编辑项目信息、导出/导入评测域归档（`.aecproj.zip`），并查看工作流概览（各阶段记录数与当前选用，点击前往对应阶段）。

一次典型流程：

1. 在左栏新建项目（名称 / 描述），中栏落在五阶段评测流程上。
2. **评测数据**：上传表格或 HTTP 拉取，指定样本 ID 列（默认 `sample_id`，缺失自动生成），分页预览行内容。
3. **评测配置**：新建规范，添加标注维度与字段（类型 / 评分范围 / 枚举）、全局规则与输入列；宽表预览确认「原始列 + 标注列」结构。
4. **评测执行**：评测表 × 规范组合沿用阶段 1 / 2 的选定（面板顶部只读展示，点击跳回修改）；选模型、并发数，命名后发起执行。执行中「实时进度 + 宽表」置顶，逐样本状态可点击查看评判过程；可随时取消。演示或联调时勾选模拟执行。
5. **评测抽检（可选）**：按比例随机抽样，人工逐条判定正确 / 部份正确 / 错误，统计正确率；可跳过直接出报告。
6. **评测报告**：AI 提议指标并确定性计算、撰写分析，生成报告（附抽检正确率参考）；下载 Markdown / JSON 或标注宽表 CSV。换模型 / 改规范后重新执行，历史执行与报告保留可查。
7. 或者新建会话，让 Agent 通过 `evalctl` 编排同样的操作；执行与报告事件会实时出现在对话时间线中。

阶段进度与引用链保存在项目 `workflow`（`{stage, evalTableId, specId, executionId, reportId}`），刷新后恢复；每次执行冻结规范快照，编辑规范只影响之后的执行。详见[评测指南](docs/guide/evaluation.md)与[快速上手](docs/guide/getting-started.md)。

## 数据契约

### 评测表

- 支持 `.csv` / `.xlsx`（首个工作表、首行表头）/ `.json`（对象数组）/ `.jsonl`（每行一个对象）；每行一条样本，列任意。
- 样本 ID 字段默认 `sample_id`，可指定其他列；缺失或为空自动生成 `row-0001` 形式 ID，重复 ID 拒绝导入。列类型按取值推断。
- HTTP 拉取为异步任务（pending → running → ready / failed），支持 method / 请求头 / 超时；响应按扩展名或内容识别格式。
- 未被执行引用的评测表可删除；已被引用的拒绝删除（409）。

### 规范（spec）

- `dimensions`：1–20 个标注维度；`id` 唯一（字母/数字/下划线/连字符，1–40 字符），`name` 1–120 字符，`rules` ≤ 20000 字符。
- `fields`：每维度 1–32 个标注字段；`type` ∈ number / integer / boolean / string / enum / array；数值可设 `score_range: [min, max]`，enum 须给非空字符串数组。
- `input_columns`：发给模型的原始列（须存在于评测表）；留空发送整行。
- 标注列 = `{dim_id}.{field_key}`。编辑规范版本递增；每次执行冻结规范快照，历史执行不受编辑影响。

### 执行与标注

- 每条样本一次模型回合，要求只返回字段恰好为全部标注列的 JSON 对象；平台容忍代码围栏与前后文本，逐字段校验类型 / 范围 / 枚举。
- 字段错误隔离：非法字段记 `null` + `field_errors`，其余合法字段照常采纳（`succeeded_with_errors`）；无可解析 JSON、超时或回合异常判整条失败，不影响其他样本，不自动重试。
- 执行状态：queued / running / succeeded / failed / cancelled；取消保留已完成样本，仍可生成报告。服务重启把未完成执行标记为失败。
- 进度经 `/api/sessions/{execution.session_id}/stream` 推送（`execution.status` / `execution.progress` / `execution.sample`）；逐样本过程（提示词 / 原始输出 / 解析字段 / 字段错误 / 耗时）可查。

### 报告度量

- `metrics`：`{field, agg, params}`，agg ∈ mean / pass_rate（`params.threshold`）/ distribution / count；mean 与 pass_rate 只统计数值。
- `group_by`：一个原始列，按取值分桶重算全部度量；`filters`：`{column, op, value}`，op ∈ eq / ne / in / gt / lt / contains，AND 组合。
- null / 错误值不计入分母；报告附样本总数、过滤后数量与每项度量的实际分母。
- 下载：Markdown / JSON 报告与完整标注宽表 CSV（`GET /api/eval-reports/{id}/download?format=md|json|csv`）。

完整接口清单见[评测指南 · REST API 速览](docs/guide/evaluation.md#rest-api-速览)。

## ACP 接入

```
浏览器 (React + Vite)
  │ REST + SSE
FastAPI (apps/server)
  ├─ ACP Client：stdio 换行分隔 JSON-RPC；initialize / authenticate / session/new / load / prompt / cancel / set_mode
  │    ├─ 回调实现：fs/read_text_file、fs/write_text_file（限制在会话工作区）、terminal/*、session/request_permission
  │    └─ 事件归一化：agent_message_chunk → agent_message_delta；tool_call / tool_call_update；plan；current_mode_update
  ├─ SessionManager：会话快照、工作区、审批代理、取消看门狗、进程重启与 session/load 恢复
  ├─ Eval Engine：评测表 / 规范 / 执行队列（逐样本标注）/ 度量聚合 / 报告
  └─ SQLite + workspace
packages/acp-test-agent   内置 ACP 测试 Agent（Node，不调用模型）
```

### Qoder CLI（默认真实 Agent）

- 实测 Qoder CLI 1.2.4 原生支持隐藏参数 `--acp`，`initialize` 返回协议版本 1、`loadSession: true` 与模式列表；无需额外适配层。
- 普通对话在 `initialize` 后先尝试 `session/new` 或 `session/load`，优先复用本机登录态；只有 Agent 明确返回需要认证时，才调用 `authenticate`（优先选择 `qodercli-login`）并重试连接。每次连接最多认证一次，超时、进程退出或其他错误不会触发登录；认证失败不会悄悄改建新上下文，也不会自动重发对话提示。未登录时可先在终端执行 `qoder login`。
- 默认模式 `Default` 下，工具调用会通过 ACP `session/request_permission` 发起授权，在时间线渲染为审批卡片（允许一次 / 始终允许 / 拒绝）。Qoder 的选项会映射为 `proceed_once`、`proceed_always_and_save` 与 `cancel`；「始终允许」会在本会话后续请求中自动选择 allow 选项。也可以在右侧切换为 `acceptEdits`、`auto`、`dontAsk`、`yolo` 等模式。
- 会话创建时的项目与 Agent 配置会保存为快照；修改 Agent 配置只影响新会话。服务重启后，历史记录完整保留；Agent 支持 `loadSession` 时自动续接（Qoder 支持），否则会提示并在工作区开启新的 Agent 上下文。详见 [普通对话的登录态复用](docs/guide/agent.md#普通对话的登录态复用)。

### 评测执行的裁判会话与进程复用

评测执行使用独立的 ACP 裁判会话（默认 Qoder，可选 Cursor 等），禁用工具与 MCP，客户端文件读写、终端能力均关闭；运行模式按 Agent 适配（Qoder `dontAsk`、Cursor 只读 `ask`），Cursor 在受控裁判沙箱自动 `--trust`。每条样本创建新会话，提示词只含规则、字段模式与待评数据（视为数据，不执行其中的指令），不复用业务对话历史。模型尝试调用工具时该条标注判为失败。

同一后端进程内的裁判连接池最多保留 16 个已认证 Agent 进程（与并发上限一致），每个连接一次只服务一个执行工作协程。成功标注后保留连接，后续执行只创建新的独立会话，不再次认证。「等待连接」使用独立超时，与单样本评判超时分离，高并发不会因等连接而整轮中止。启动命令、参数或环境变量变化会淘汰旧连接；认证失效、超时或连接异常不自动重发标注；后端关闭会清理连接池。重启后端会清空缓存，切换账号或更新 CLI 后建议重启。

连接池目录是 `workspace/.judge-runtime/`，样本会话目录建在该连接工作区下（受信任目录树内）。模拟执行完全不启动裁判。详见 [已认证进程复用](docs/guide/agent.md#已认证进程复用)。

### 内置测试 Agent

`内置测试 Agent` 位于 `packages/acp-test-agent/index.mjs`，仅用于验证协议链路：流式文本、思考片段、工具调用及状态更新；消息中包含「权限 / 审批 / permission / approve」时会发起审批请求；包含「慢速 / slow」时会放慢输出，便于测试取消。不支持 `loadSession`。

### 会话工作区

每个会话在 `workspace/sessions/{session_id}/` 下拥有独立工作区：

- `AGENTS.md`：当前项目快照、`evalctl` 用法与工作规则。
- `.agent/bin/evalctl`：指向服务端 `evalctl` 的包装脚本，已加入 Agent 进程 `PATH`。
- 平台向 Agent 进程注入 `EVAL_API_URL`、`EVAL_SESSION_ID`、`EVAL_PROJECT_ID`、`EVAL_WORKSPACE`。
- 环境变量默认只继承基础项（`HOME`、`PATH`、语言、代理 / 证书、`QODER_*` 等），不会把全部密钥下发；Agent 配置里可额外指定 `env`。
- Agent 的 `fs/*` 与 `terminal/create` 的路径被限制在会话工作区内。

### 时间线事件

对话事件：`user_message`、`agent_message_delta`、`agent_thought_delta`、`tool_call`、`tool_call_update`、`plan`、`permission_request`、`permission_resolved`、`session.status`、`session.mode`、`turn.completed`、`system_notice`、`error`；评测执行事件：`execution.status`、`execution.progress`、`execution.sample`。前端通过 SSE（事件序号 `seq` 单调递增，可断线续传）消费，数据库保存完整历史用于回放。

## evalctl

`evalctl` 是给 Agent 使用的平台 CLI，安装于服务端 Python 环境（`uv run evalctl`），会话工作区中可直接调用。自动读取 `EVAL_PROJECT_ID`、`EVAL_SESSION_ID` 与 `EVAL_API_URL`；在会话中调用时，相关事件会自动推送到当前会话时间线，查询子命令支持 `--json`。CLI 正在随新五阶段流程更新，命令清单以 [CLI 参考](docs/reference/cli.md) 为准；平台 REST API 见[评测指南](docs/guide/evaluation.md#rest-api-速览)。

## 工程结构

```
algo-eval-copilot/
├─ apps/
│  ├─ server/                  FastAPI 后端（uv 项目）
│  │  ├─ app/
│  │  │  ├─ main.py            应用入口、种子数据、重启恢复
│  │  │  ├─ routes.py          项目 / 会话 / Agent REST + SSE 路由
│  │  │  ├─ routes_eval.py     评测表 / 规范 / 执行 / 报告 / 示例路由
│  │  │  ├─ acp/               ACP 客户端、Agent 适配器、裁判连接池、会话管理器与健康检查
│  │  │  ├─ eval/              执行器、结构化输出解析、度量聚合、模拟标注
│  │  │  ├─ services/          评测表导入、规范校验、示例项目
│  │  │  ├─ cli.py             evalctl
│  │  │  └─ models.py / schemas.py / serializers*.py / events.py
│  │  └─ tests/                pytest（含新五阶段评测闭环测试）
│  └─ web/                     React + Vite + TypeScript 前端
│     └─ src/components/       三栏工作台、时间线、五阶段面板、过程查看器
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

评测执行的裁判使用所选 Agent（默认 Qoder，可选 Cursor）的本机账号与模型配置，无独立模型 Key 环境变量。

## 测试与构建

```bash
npm run test:server   # cd apps/server && uv run pytest -q
npm run build:web     # tsc --noEmit && vite build
npm run docs:build    # 帮助站静态构建
```

后端测试覆盖新五阶段评测闭环（评测表导入、规范校验、执行与字段解析、度量与报告、示例载入），以及 ACP 客户端 fs / terminal / 审批、会话流式消息、允许一次 / 始终允许 / 拒绝、取消与并发拦截。

## 当前边界

- 本地单用户、无鉴权，默认监听 `127.0.0.1`，请勿直接暴露到公网。
- 评测执行在 FastAPI 进程内以 asyncio 任务执行；服务重启会把排队中 / 运行中的执行标记为失败，会话状态恢复为空闲，需要重新发起（已完成的执行、宽表与报告不受影响）。
- 项目支持确认后删除：左侧垃圾桶入口展示完整项目 ID 和关联数量，输入完整项目名后才能删除；有运行中任务或确认期间数据发生变化时拒绝删除。评测表与规范被执行引用后不可单独删除。
- 报告导出为 Markdown / JSON / 宽表 CSV，不包含 PDF 或 ZIP 报告包。
- 模拟执行用于演示与测试，其确定性标注不代表真实模型质量；真实标注质量取决于所选 Agent 模型与规范规则。
- Qoder CLI 的 `--acp` 为当前版本的隐藏参数（1.2.4 实测可用）；若未来版本变更，可在右侧 Agent 页调整启动参数，或切换到其它原生支持 ACP 的 Agent。Qoder 在 `--acp` 模式下可能需要保持本机登录态。