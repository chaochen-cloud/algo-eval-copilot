# 配置并运行评测

平台采用**标注式评测**：先把已含待评内容的原始二维表导入项目，再编写结构化的标注规范，由本机 Agent（默认 Qoder，可选 Cursor 等）像标注员一样逐行打分，最后由 AI 基于标注宽表上确定性计算的真实指标生成分析报告。执行不生成预测——待评内容（算法输出、回答、对象等）在导入时就已经在表里。

## 流程总览

评测流程按五个阶段推进：

| 阶段 | 名称 | 做什么 | 产物 |
| --- | --- | --- | --- |
| 1 | **评测数据** | 上传或 HTTP 拉取已含待评内容的二维表 | 评测表（原始列 + 样本行） |
| 2 | **评测配置** | 编写「标准规范」：标注维度 + 自然语言规则 | 规范（标注列定义） |
| 3 | **评测执行** | 选 Agent 与模型逐行标注，实时查看进度与过程 | 标注宽表（原始列 + 标注列） |
| 4 | **评测抽检** | 按比例随机抽样，人工逐条判定机器标注 | 宽表追加 `inspection.*` 打标列 + 正确率 |
| 5 | **评测报告** | AI 提议指标并确定性计算、撰写分析 | Markdown / JSON 报告 + 宽表 CSV |

阶段进度与引用保存在项目 `workflow` 中：`{stage, evalTableId, specId, executionId, reportId}`。抽检是可选增强，不做也能出报告。想直接查看完成态，点击左栏 **载入全流程示例**，详见[载入全流程示例](./getting-started.md#载入全流程示例)。

## 评测数据

阶段 1 导入**评测表**：每行是一条样本，列任意——待评内容列（如算法生成的标题、描述、数量）、可选的参考列，以及 `topic` / `channel` 等元数据列（报告阶段可用于分桶）。

### 导入方式

- **上传表格**：支持 `.csv` / `.xlsx` / `.json`（对象数组）/ `.jsonl`（每行一个对象）。上传同步完成，导入即就绪。
- **HTTP 拉取**：填写 URL（可选 method、请求头、超时），响应内容为上述任一格式，按扩展名或内容自动识别。拉取为异步任务：创建后状态为「准备中」（pending → running），就绪（ready）后自动展示预览；失败原因记录在评测表上。

样本 ID 字段默认为 `sample_id`，可在导入时指定其他列。该列缺失或为空的行会自动生成 `row-0001` 形式的 ID；ID 重复会拒绝导入。平台按取值推断每列类型（string / number / integer / boolean / array / object）。

### 预览与管理

- 评测表列表展示行数、列数、来源与状态；选中后**分页预览**原始行（API `GET /api/eval-tables/{id}/rows`，每页最多 200 行；未就绪返回 409）。
- 每次导入生成独立记录；同一份数据重新导入是新的评测表。
- 未被任何执行引用的评测表可以删除；已被执行引用的会拒绝删除（409），保证历史宽表可追溯。

一份最小的评测表 `rfq.jsonl`（待评内容已含在行内）：

```jsonl
{"sample_id":"q1","question":"采购轴承","title":"轴承询价单","description":"采购 3 件轴承","quantity":3,"quantityUnit":"件","topic":"机械","channel":"网页"}
{"sample_id":"q2","question":"采购螺栓","title":"螺栓询价单","description":"采购 10 箱螺栓","quantity":10,"quantityUnit":"箱","topic":"紧固件","channel":"电话"}
```

## 评测配置

阶段 2 编写**标准规范**（spec）：结构化的标注维度 + 自然语言规则。规范描述「按什么标准、产出哪些标注字段」，是执行阶段发给模型的评分依据。

### AI 生成规范

不必从零手写规范：在「AI 生成规范」区用自然语言描述你要评估的内容与关心的要点（如「关心回答是否准确、完整、可操作，按 0–10 打分并判定合格」），用 **Agent + 模型** 两级下拉选择裁判（默认 Qoder，可选 Cursor 等）后点「AI 生成规范」。后端把描述与当前评测表的列上下文发给所选 Agent（API `POST /api/eval-specs/generate`，body 含 `agent_profile_id` / `model`），一次 ACP 回合产出结构化规范草稿（维度/字段/规则/input_columns），经 `validate_dimensions` 校验后填入编辑器。**草稿需人工审阅修改后再保存**，不自动落库；生成消耗一次所选 Agent 调用。输出 JSON 不合法时返回 400 提示。

规范列表每条提供**思维导图**按钮：以类思维导图方式展示根规范 → 各维度（规则）→ 字段定义（类型/分数范围/枚举/说明）。

### 规范结构

```json
{
  "name": "RFQ 报价质量规范",
  "description": "完整性评分 + 可报价判定",
  "rules": "按报价质量对每条询价单对象逐维度标注。",
  "input_columns": ["question", "title", "description", "quantity", "quantityUnit"],
  "dimensions": [
    {
      "id": "completeness",
      "name": "报价要素完整性",
      "rules": "检查是否覆盖材质/规格/数量/单位/用途/交期，0–10 分……",
      "fields": [
        {"key": "score", "type": "number", "score_range": [0, 10], "description": "完整性综合分"}
      ]
    },
    {
      "id": "usability",
      "name": "可报价判定",
      "rules": "PASS 可直接报价，WARN 需澄清，FAIL 缺关键要素。",
      "fields": [
        {"key": "verdict", "type": "enum", "enum": ["PASS", "WARN", "FAIL"], "description": "可报价判定"}
      ]
    }
  ]
}
```

- **全局规则（rules）**：适用于所有维度的总体要求。
- **标注维度（dimensions）**：1–20 个；每个维度含 `id`（字母/数字/下划线/连字符，1–40 字符，规范内唯一）、`name`（1–120 字符）、`rules`（自然语言评分规则，≤ 20000 字符）和 `fields`。
- **标注字段（fields）**：每个维度 1–32 个；`key` 在维度内唯一，`type` 取 `number` / `integer` / `boolean` / `string` / `enum` / `array`。数值类型可设 `score_range: [min, max]`（min < max）；`enum` 必须给非空字符串数组 `enum`；`description` 为字段说明（≤ 500 字符）。
- **输入列（input_columns）**：指定哪些原始列作为待评内容发给模型；留空则发送整行。只能填评测表中存在的列。

### 标注列与宽表骨架

每个标注字段对应一个**标注列**，命名为 `{维度 id}.{字段 key}`，如 `completeness.score`、`usability.verdict`。规范 + 评测表构成**宽表骨架**：原始列在前、标注列在后，标注值初始为空。阶段 2 提供**宽表预览**（API `GET /api/eval-specs/{id}/wide-preview?eval_table_id=…`，返回原始列、标注列与前 5 行骨架），执行前先确认列结构符合预期。

规范支持编辑与删除：编辑（PATCH）会递增版本号，只影响之后发起的执行——每次执行都会冻结当时的规范快照；已被执行引用的规范不可删除（409）。

## 评测执行

阶段 3 使用阶段 1 / 2 选定的评测表与规范发起执行。执行把规范应用到**每一行**：每条样本一次模型回合，产出该样本的全部标注维度。

### 发起配置

- **评测表与标注规范**：组合在阶段 1、阶段 2 选定；执行面板顶部以**只读卡片**展示当前「评测表 × 规范」（名称 + 行数 / 标注列数 + 版本），点击卡片跳回对应阶段修改，不再提供重复的下拉列表。在阶段 1 / 2 更换任一会清空下游执行/报告指针。每次执行冻结所用表与规范（`eval_table_id` / `spec_snapshot`），执行名含表名与规范名，便于回溯。
- **配置可保存复用**：Agent、模型、并发数、模拟开关、执行名称等执行配置保存在项目工作流（`workflow.executionConfig`，含 `agent_profile_id`）。点「保存配置」显式保存，发起执行时也会自动保存当前配置；下次进入执行面板自动沿用，无需重复配置。
- **Agent + 模型**：两级下拉。Agent 级列出已保存配置与健康的新发现入口（默认 Qoder，可选 Cursor 等；选未保存入口会先自动保存）；模型级列表来自所选 Agent 的 `--list-models`（API `GET /api/agents/{agent_id}/models`，按 Agent 缓存 5 分钟，配置变更自动失效）。列表不可用时可选「自定义…」手动输入模型名，留空使用该 Agent 默认模型。不支持列模型的 Agent 退化为默认/手填。
- **并发数**：默认 2，范围 1–16，即并行评判的样本数 / 同时运行的裁判进程数；越高越快但占用更多内存与 Agent 并发额度。连接池容量与并发上限一致；「等待连接」用独立超时，不会因高并发等连接而整轮中止。
- **超时**：单条样本默认 120 秒。
- **模拟执行**：勾选后按样本 ID 与列名生成**确定性模拟标注**（数值在 score_range 内、枚举按哈希取值），不调用真实模型，用于演示流程与测试；再次执行同一数据结果一致。

只有发起**非模拟**执行才会启动所选 Agent 的独立 ACP 裁判会话（禁用工具、MCP、文件与终端），可能消耗额度。裁判按 Agent 适配：Qoder 用 `dontAsk` 模式并经 CLI 旗标禁工具；Cursor 用只读 `ask` 模式，并在平台创建的裁判沙箱工作区自动加 `--trust`（仅限受控空沙箱，与交互会话的显式工作区信任不同，见 [Agent 指南](./agent.md)）。待评内容在提示词中始终视为数据，其中出现的任何指令都不会被当作对模型的要求。裁判进程的认证复用见[已认证进程复用](./agent.md#已认证进程复用)。

### 输出解析与校验

模型被要求只返回一个 JSON 对象，字段恰好为全部标注列。平台从输出中提取 JSON（容忍代码围栏与前后文本），逐字段校验：

- 类型不符、数值超出 `score_range`、枚举值不在 `enum` 内、字段缺失 → 该字段记为 `null` 并写入 `field_errors`，**错误按字段隔离**，其他合法字段照常采纳（样本状态 `succeeded_with_errors`）。
- **容错兜底**：模型输出的 JSON 结构损坏（如多余的括号）导致严格解析漏掉字段时，平台按已知标注列名从原文兜底提取对应值；模型漏写维度前缀（如把 `dim_2.reason` 写成 `reason`）时，若该字段 key 恰好只有一个缺失列且输出中存在未被占用的同名裸键，则唯一匹配补回。尽量救回字段、减少告警。
- 输出中没有可解析的 JSON 对象、模型回合异常或超时、模型尝试调用工具（被安全策略拒绝）→ 该样本记为失败（`failed`），不影响其他样本。
- **自动重试**：真实执行中硬失败的样本会自动重试一次（模拟执行不重试），以应对模型偶发的坏输出或工具误用；过程记录里的 `retried` 标记是否触发过重试。

### 实时进度与过程查看

每次执行绑定一个平台会话，进度通过 SSE（`GET /api/sessions/{execution.session_id}/stream`）实时推送：

| 事件 | 内容 |
| --- | --- |
| `execution.status` | 执行状态变化：running / succeeded / failed / cancelled，含总数与成功、失败计数 |
| `execution.progress` | 每处理一条样本推送 processed / total / succeeded / warnings / failed |
| `execution.sample` | 单条样本完成，含状态与 field_errors |

界面实时展示进度条与样本状态；**执行中「执行进度 + 宽表」卡片置顶**在阶段面板最上方，无需滚动到底部查看。样本列表**分页展示**（每页 50，API `GET /api/executions/{id}/samples?offset&limit&status`），并提供「全部 / 成功 / 告警 / 失败」筛选 chips（带计数），上万样本也不会一次性渲染；运行中定时刷新，结束后以过程文件为权威状态。点击任一样本可打开**过程查看器**（API `GET /api/executions/{id}/samples/{sample_id}/process`），完整展示：发给模型的提示词、模型原始输出、解析后的标注字段、字段级错误与耗时（毫秒）。

### 取消与状态

执行中可点 **取消执行**（API `POST /api/executions/{id}/cancel`）：停止派发新样本并中断进行中的回合，状态记为 `cancelled`；已完成的样本保留在宽表中，仍可生成报告。执行状态为 queued / running / succeeded / failed / cancelled；服务重启会把未完成的执行标记为失败，需重新发起。

**重跑失败**：对已结束的执行（failed / cancelled，含部分成功），点 **重跑失败**（API `POST /api/executions/{id}/retry-failed`）**在原执行上就地重跑**失败、告警（`succeeded_with_errors`）与未完成的样本，保留干净成功样本的宽表行与过程记录，覆盖原任务、补全整表，**不新增执行历史**；规范与模型沿用原执行。无问题样本时拒绝。适合认证失效、超时、坏输出或个别样本解析失败后局部补救，避免整表重跑。

**删除执行**：执行历史卡片悬停显示删除按钮（API `DELETE /api/executions/{id}`），删除已结束的执行并**级联删除**其宽表、过程记录与关联报告；进行中的执行拒绝删除。状态色统一：成功绿色、告警琥珀、失败红色；历史列表与进度条中「成功」恒为绿色，「告警 / 失败」大于 0 时着色，否则灰色。

执行产出的**标注宽表**逐行写入（原始列 + 标注列），可分页查看（`GET /api/executions/{id}/wide-rows`），也是阶段 5 报告的唯一数据来源。

## 评测抽检

阶段 4 是**可选**的人工抽检：系统从选中执行的宽表里按比例随机抽样，由人工逐条判定机器标注是否正确，作为评测数据质量的参考。不做抽检也能直接出报告。

**不建新表**：抽中的行直接在宽表后追加 `inspection.*` 列；抽检任务的元信息（名称、比例、随机种子、抽样 ID、状态）放在执行目录的 `inspection.json` sidecar 文件里。每个执行一份抽检，重建需先删除现有抽检；执行重跑会重置宽表，抽检随之失效。

宽表追加的列：

| 列 | 取值 | 说明 |
| --- | --- | --- |
| `inspection.verdict` | 空 / `pending` / `correct` / `partial` / `wrong` | 空=未抽中；pending=抽中未评；其余=已评 |
| `inspection.score` | 1 / 0.5 / 0 / null | 由判定映射，供度量引擎计算 |
| `inspection.note` | 文本 | 可选人工备注 |
| `inspection.reviewed_at` | 时间 | 打分时间 |

**抽样**：比例 1%–100%（保底 1 条），无放回随机抽样，记录随机种子可复现；仅对有效标注样本抽样。界面（`InspectionPanel`）逐条展示原始内容与机器标注，三按钮 **正确 / 部份正确 / 错误** + 备注，上一条 / 下一条导航，筛选 chips（全部 / 未评 / 正确 / 部份 / 错误）与进度条；全部评完自动置「已完成」。删除抽检需弹窗确认，会清除宽表打标列与 sidecar。

**正确率口径**（分母仅含已评样本）：
- 严格正确率 = `correct / reviewed`
- 加权正确率 = `(correct + 0.5×partial) / reviewed`（部份正确按 0.5 计）
- 分布 = 正确 / 部份 / 错误 各自计数

两者并列展示。报告阶段会附带「人工抽检」段（样本量、已评、三档计数、严格 / 加权正确率），AI 叙述可引用这些数字（仍由引擎确定性计算）。

抽检 API（挂在执行下）：`POST /api/executions/{id}/inspection`（创建抽样，body `{ratio, name?, seed?}`）、`GET …/inspection`（元信息 + 计数 + 统计）、`GET …/inspection/items?offset&limit&verdict`（分页 + 筛选）、`PATCH …/inspection/items/{sample_id}`（打分，body `{verdict, note?}`）、`DELETE …/inspection`、`GET …/inspection/stats`。

## 评测报告

阶段 5 先在「报告数据源」下拉选择**以哪份执行数据为准**（列出全部执行：名称 + 进度 + 状态），仅已结束的执行可生成报告。界面通过 **AI 生成报告** 产出适配报告。

报告头部含「评测配置」区块，列出**数据集名、规范名、Agent、模型（含模型参数）与执行方式**（模拟 / 真实 Qoder 调用）；AI 报告与手工报告均带此区块，JSON 导出同步含 `meta` 字段。

### AI 生成报告

「AI 生成报告」（API `POST /api/executions/{id}/ai-report`）流程为**两者结合**：AI 先根据规范与数据列提议指标配置 → 引擎按该配置**确定性计算真实指标** → AI 再基于计算指标与代表性样本撰写分析叙述。最终报告 = AI 叙述 + 真实指标表格，**数字可复现、不编造**。

预定义模板（提示词指令来自 API `GET /api/report-templates`）：
- **综合质量报告**：总体概览、各维度强弱项、通过率与分布、改进建议。
- **问题诊断报告**：聚焦低分与异常样本、归因、修复建议。
- **自定义**：自填提示词指定关注点。

选中预定义模板时，界面以**只读**文本框展示该模板背后的提示词指令（不可修改）；选「自定义」时切换为可编辑输入框。

可选 **Agent + 模型**（默认沿用该执行的 Agent）；报告存入历史报告列表，可查看 / 下载（Markdown / JSON / 宽表 CSV）。**配置可保存复用**：生成后自动记住最近一次配置（进入时恢复）；点「保存配置」可把当前模板/提示词/Agent/模型存为命名预设，「历史配置」列表可套用 / 删除（保留最近 20 条，存于项目 `workflow.reportPresets`）。每条历史报告可**删除**（API `DELETE /api/eval-reports/{id}`，界面需弹窗确认），删除会移除其 Markdown 与 JSON 文件，不可恢复；删除执行也会一并删除其关联报告。AI 生成消耗所选 Agent 调用（指标提议 + 叙述两次）。

### 手工指标配置（API / CLI）

界面已聚焦 AI 生成；如需精确控制度量，仍可通过 API `POST /api/executions/{id}/reports` 或 CLI `evalctl reports create --config` 手工配置 `metric_config`：

- **聚合度量（metrics）**：按标注列配置 `mean`（平均分）、`pass_rate`（≥ 阈值的比例）、`distribution`（取值分布）、`count`（非空计数）。
- **分桶（group_by）**：选一个原始元数据列（如 `topic`），按取值分组重算全部度量。
- **过滤（filters）**：按列值筛选样本，支持 `eq` / `ne` / `in` / `gt` / `lt` / `contains`。

`null` 与错误值不计入分母。完整配置说明与下载方式见[评测报告与导出](./reports.md)。

## 评测流程与阶段回改

工作流是项目级主视图，顶部可切回**对话**视图（时间线与事件流不中断）。项目 `workflow` 保存阶段指针与对象 ID，刷新后恢复；各阶段的完成标记按当前引用判断：评测表 ready、规范已选、执行 succeeded、抽检已完成（可选）、报告已生成。

- 顶部是带连接线的紧凑**步骤条**（序号 + 标题，完成的阶段显示绿色对勾，悬停可见阶段说明）。点击任一步骤可回到该阶段查看或更换选择：换评测表、编辑规范、重新执行、重新生成报告。更换选择即更新 `workflow` 指针；平台不会自动重跑下游，需要手动重新执行与生成。
- 步骤条下方是当前阶段的**一句话目标**；阶段完成后出现「进入下一步」按钮引导推进。阶段 4 抽检可选：执行已结束但未做抽检时，提供「跳过抽检，生成报告」直达阶段 5。
- **左栏随主视图切换**：工作流模式显示项目切换与五阶段导航（含完成对勾，点击直达阶段）；对话模式显示历史会话列表与搜索。
- 右栏「业务配置」页为**工作流概览**：项目信息编辑 + 各阶段记录数与当前选用（点击前往对应阶段），不再重复罗列评测表 / 规范 / 执行列表。
- 每次执行冻结规范快照，编辑规范不影响历史执行与已生成的报告。
- 历史执行与报告始终可读、可下载；同一评测表可发起多次执行（如换模型或改规范后对比）。

## 一键流水线运行（配置驱动自动化）

各阶段配置先在界面存好（规范=`workflow.specId`、执行配置=`executionConfig`、报告配置=`reportConfig`、抽检比例=`inspectionConfig`），之后**一次 API 上传数据到指定项目**，服务端按已存配置自动逐阶段推进到报告，无需逐步点界面。

- `POST /api/projects/{id}/pipeline-runs`（multipart：`file` + `name`/`spec_id`/`inspection`/`simulated`/`report_template`/`report_prompt`/`report_agent`/`report_model`/`report_preset`）；`report_preset` 按 id 或名称引用已保存的报告配置预设，其余报告项缺省跟随已存 reportConfig：立即返回运行记录（`prun_*`），后台推进；缺配置返回 400 并列明需先配置项；同项目已有进行中运行返回 409。
- `GET /api/pipeline-runs/{id}` / `GET /api/projects/{id}/pipeline-runs`：查状态（queued/running/awaiting_inspection/succeeded/failed/cancelled）与各阶段产物 ID。
- 抽检**默认跳过**；`inspection=true` 时自动抽样后暂停（`awaiting_inspection`），人工在界面判完后 `POST /api/pipeline-runs/{id}/continue` 生成报告（未评完 409；重复 continue 幂等）。
- `POST /api/pipeline-runs/{id}/cancel`：取消（联动取消执行）。
- 编排复用现有函数：上传即 ready → 建执行并 await 完成 → 抽检/报告；每步回写 `workflow` 指针与阶段。
- **运行卡片操作**：复制复现命令（curl，含 spec_id/simulated/inspection/name）、删除运行（级联删除执行/宽表/报告，进行中拒绝）、待抽检「去判定/继续」、完成「看报告」、进行中「取消」。
- **界面入口**：右栏「业务配置 → 一键流水线」面板：选数据文件 + 规范下拉（默认跟随阶段 2 当前选中，可单次覆盖）+ 模拟/抽检开关 + 发起；下方运行历史列表显示状态/阶段，待抽检时「去判定/继续」，完成后可「看报告」，进行中可取消。
- **重启中断**：后台任务不跨服务重启，启动时残留进行中运行置 `failed("服务重启中断")`，不自动恢复。

## REST API 速览

所有接口以 `/api` 为前缀：

| 接口 | 说明 |
| --- | --- |
| `POST /projects/{id}/eval-tables` | 创建评测表：multipart 上传（`file`）或 `source_type=http` + `source_config` |
| `GET /projects/{id}/eval-tables` · `GET /eval-tables/{id}` | 列表 / 详情 |
| `GET /eval-tables/{id}/rows` | 分页预览原始行（offset / limit） |
| `DELETE /eval-tables/{id}` | 删除（被执行引用时 409） |
| `POST /projects/{id}/eval-specs` · `GET /projects/{id}/eval-specs` | 创建 / 列出规范 |
| `GET /eval-specs/{id}` · `PATCH /eval-specs/{id}` · `DELETE /eval-specs/{id}` | 查看 / 编辑（版本递增）/ 删除 |
| `GET /eval-specs/{id}/wide-preview?eval_table_id=…` | 宽表骨架预览 |
| `POST /eval-specs/generate` | AI 生成规范草稿（`project_id` / `description` / `eval_table_id?` / `agent_profile_id?` / `model?`） |
| `POST /executions` | 创建并自动运行（`project_id` / `eval_table_id` / `eval_spec_id` / `agent_profile_id?` / `model` / `concurrency` / `simulated`） |
| `GET /executions/{id}` · `POST /executions/{id}/cancel` | 执行详情 / 取消 |
| `GET /executions/{id}/wide-rows` | 分页查看标注宽表 |
| `GET /executions/{id}/samples/{sample_id}/process` | 单样本评判过程 |
| `POST /executions/{id}/inspection` | 创建人工抽检（`ratio` / `name?` / `seed?`），宽表追加 `inspection.*` 列 |
| `GET /executions/{id}/inspection` · `GET /executions/{id}/inspection/stats` | 抽检元信息 + 计数 / 正确率统计 |
| `GET /executions/{id}/inspection/items` | 抽检样本分页 + 按 verdict 筛选 |
| `PATCH /executions/{id}/inspection/items/{sample_id}` | 人工打分（`verdict` / `note?`） |
| `DELETE /executions/{id}/inspection` | 删除抽检（清宽表打标列 + sidecar） |
| `GET /agents/{agent_id}/models` | 按 Agent 列出模型（适配器解析；`qoder` 兼容旧路径） |
| `GET /report-templates` | 预定义报告模板提示词 |
| `POST /executions/{id}/reports` | 按 `metric_config` 生成手工报告 |
| `POST /executions/{id}/ai-report` | AI 生成报告（`template` / `custom_prompt?` / `agent_profile_id?` / `model?`；Agent 缺省沿用执行） |
| `GET /projects/{id}/eval-reports` · `GET /eval-reports/{id}` | 报告列表 / 详情（含 Markdown） |
| `DELETE /eval-reports/{id}` | 删除历史报告 |
| `GET /eval-reports/{id}/download?format=md\|json\|csv` | 下载报告或宽表 |
| `POST /projects/{id}/pipeline-runs` | 配置驱动一键流水线（上传→执行→抽检/报告） |
| `GET /pipeline-runs/{id}` · `POST /pipeline-runs/{id}/continue` · `POST /pipeline-runs/{id}/cancel` | 流水线状态 / 人工抽检后继续 / 取消 |
| `POST /demo/eval` | 载入完整模拟示例（见快速上手） |

命令行入口 `evalctl` 供会话内 Agent 使用，见 [evalctl 命令参考](../reference/cli.md)。