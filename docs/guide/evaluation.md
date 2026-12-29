# 配置并运行评测

平台按样本 ID 将数据集和算法预测对齐，再按所选指标或评分规则评测。不使用模型评分时，无需连接 Agent。

## 1. 配置项目并上传数据集

1. 点击左栏「当前项目」旁的 `+` 打开新建项目弹窗（尚无项目时也可点工作流空状态卡片中的 **新建项目** 按钮），选择分类、排序、文本生成、回归、RAG、Agent（离线）或结构化对象。任务类型决定可用指标和字段格式。
2. 在 **业务配置 → 项目配置** 设置默认指标和分桶字段。例如用 `channel` 对比不同渠道的表现。
3. 在阶段 1 导入项目数据集：上传表格（csv/xlsx/json/jsonl）或 HTTP 拉取，映射样本 ID 和标注字段（默认 `sample_id`、`label`），选择参考值策略后直接导入为当前项目的数据集（导入时按项目任务类型做标注校验）。分桶字段不填时，平台会把标注和 ID 之外的字段作为元数据。阶段 1 还提供本项目数据集历史浏览器（搜索、刷新、分页与预览，当前种子置顶、其余按创建时间倒序）：对历史数据集点 **用作种子** 即可直接选用，不重新导入；在详情区点 **重命名** 可修改数据集名称（仅改名称，不影响校验和与下游血缘）；选用会更新项目 `workflow` 的种子血缘（`stage1` 与 `datasetId` / `datasetChecksum`），数据集变化时下游按校验和标记 stale。
4. 用 **预览** 检查字段和示例行。每次导入会生成一个独立的数据集记录；需要与基线比较时，两次运行要选同一个数据集记录，而不是重新导入一份同名数据。

上传支持 UTF-8 CSV、每行一个对象的 JSONL，以及 JSON 对象数组。样本 ID 要唯一。复杂标注或预测（如数组、相关度对象）优先使用 JSONL，避免 CSV 把结构化字段当成文本。

最小的分类数据集 `labels.jsonl`：

```jsonl
{"sample_id":"s1","label":"退款","channel":"网页"}
{"sample_id":"s2","label":"物流","channel":"电话"}
```

对应的预测文件 `predictions.jsonl`：

```jsonl
{"sample_id":"s1","prediction":"退款"}
{"sample_id":"s2","prediction":"退款"}
```

这份预测有 2 条有效配对，准确率为 `0.5`。文件里的行序不影响匹配。

## 2. 选择预测结果来源

在引导工作流阶段 2 中获取待评数据（默认使用阶段 1 引用的数据集）。可以复用已就绪的结果集，或通过下列任一方式新建结果集：

| 来源 | 适合场景 | 配置要点 |
| --- | --- | --- |
| 上传文件 | 已有预测结果 | 上传 JSONL、JSON 或 CSV，映射样本 ID 与预测值字段（默认 `sample_id`、`prediction`）。展开「对象预测映射」可把多列拼成对象 prediction，并把附加列并入 metadata（见[结构化对象评测](#结构化对象评测-中等档)）。 |
| 本机命令 | 用已有预测脚本生成结果 | 分开填写程序和 JSON 参数数组。平台不经过 shell，脚本从 `EVAL_DATASET_PATH` 读取标准化 JSONL，向 `EVAL_OUTPUT_PATH` 写预测；未生成输出文件时，平台尝试解析标准输出。 |
| HTTP 接口 | 算法已有推理服务 | 指定 URL 和逐条（`per_sample`）或整批（`batch`）模式。按需设置超时、重试和密钥环境变量名。 |

### 本机命令约定

例如：执行命令填 `python3`，参数填 `["/absolute/path/to/predict.py", "{dataset_path}", "{output_path}"]`，其中脚本需要自行实现读入和预测。默认工作目录是该结果集的工作目录，因此建议使用脚本的绝对路径；日志保存在结果目录的 `command.stdout.log`、`command.stderr.log` 中。命令按服务进程用户的权限运行，仅运行你信任的脚本。

标准化输入行包含 `sample_id`、`label`、`metadata` 和原始 `record`。为避免将答案泄漏给算法，预测脚本应只取必要的输入字段，不要把 `label` 或 `record` 里的原始标注当成特征。

### HTTP 接口约定

- **整批**：POST `{"dataset_id":"…","samples":[…]}`；接口返回预测数组或 `{"results":[…]}`，每条预测需带样本 ID。用 `evalctl` 或 API 可设置 `batch_response_field`。
- **逐条**：每次 POST 一条样本；接口可返回 `{"prediction": ...}`、自定义响应字段，或直接返回 JSON 值。

两种模式发送的样本都含 `sample_id`、`label`、`metadata`、`record`，因此只连接你信任且允许接收这些数据的服务；确保推理端只使用输入字段。敏感头部值用 `${ENV_VAR}` 引用，或配置 `api_key_env` 让服务端读取 Bearer Token；不要把明文密钥填进表单。网络错误和 HTTP 5xx 才会按配置重试。

## 查看历史结果集

结果集是用户上传的算法、Agent 或其他产品输出数据。每次保存都会产生独立记录，不要求已经发起评测，历史查看也不会触发评分或 Agent 调用。

1. 在左侧选择所属项目，打开引导工作流阶段 2 的 **已有结果集** 浏览器（旧版「历史结果集」弹窗已并入此处）。
2. 仅显示 **当前种子数据集** 的获取类结果集（上传 / 接口 / 命令），按创建时间倒序排列；可以搜索名称、ID 或文件名，并可刷新。
3. 点击列表中的一条记录，查看创建时间、来源、字段映射、匹配数量及记录内容；failed / pending 记录也会列出并提示状态，仅 ready 结果集可点 **用作待评结果**。列表分页展示，内容每页最多 20 行。
4. 上传原始文件存在时，显示其原始字段，包括置信度、解释或其他附加字段；原始文件不可用或来源不是上传文件时，明确标为 **规范化记录**，显示样本 ID 和产品输出值。

可以查看文本、数值、数组和对象。准备中或失败的结果集会显示状态，不伪装成空记录；准备完成后点击 **刷新**。缺失或无法解析的文件会给出错误提示。

如果只是保存一份产品输出，在阶段 2 上传文件即可；结果集立即保存，阶段 3 **发起执行** 前不会创建评测运行。之后可以在「已有结果集」浏览器查看并复用。删除所属项目会一并删除结果集，浏览器不提供单独删除操作。

## 3. 设置指标并开始评测

阶段 2 产出待评结果集后，在阶段 3 确认样本匹配数，选择指标与分桶字段（普通评测），或勾选评判作业生成宽表快照，命名运行后点 **发起执行**。可在评测运行列表打开详情；如果运行关联到了会话，中间时间线也会显示运行卡片。

| 任务类型 | 标注与预测 | 常用指标与参数 |
| --- | --- | --- |
| 分类 | 标注和预测均为类别标签 | Accuracy、Precision、Recall、F1、混淆矩阵。支持宏平均（默认）、加权、微平均和 Binary；Binary 需指定正类标签。 |
| 排序 | 标注为相关 ID 列表或 ID 到相关度的映射，预测为有序 ID 列表 | NDCG@K、MRR、Recall@K、HitRate@K。K 默认为 `5, 10`；预测中的重复 ID 保留首次。 |
| 文本生成 | 标注为参考答案或其数组，预测为文本 | Exact Match、Token F1。默认可归一化大小写和标点；中文可选择 `char` 分词。 |
| 回归 | 标注和预测均为数值 | MAE、RMSE、R²。样本不足 2 个或标注方差为零时，R² 为空。 |
| 结构化对象 | 标注为可选约束 / 期望类别，预测为非空 JSON 对象 | 无参考指标插件；强制使用宽表快照，评分来自评判作业的评分列（agent 机评 / human 人工），见[结构化对象评测](#结构化对象评测-中等档)。 |

### 可选：用 LLM Judge 评分

文本生成任务可以额外勾选 **LLM Judge**。裁判固定使用本机 **Qoder CLI · ACP**，复用 Agent 页面中的 Qoder 启动配置及 `qoder login` 登录态，无需单独设置模型接口或 LLM Key。这里只需要设置评分标准和通过阈值。Qoder 使用的模型由其自身配置或启动参数决定。

LLM Judge 仍属于文本生成任务，不是第七种任务类型。第一次体验流程可先载入左栏 **全流程示例**，详见 [载入全流程示例](./getting-started.md#载入全流程示例-四阶段完成)。

只有显式发起执行后，平台才获取 Qoder ACP 裁判连接：优先复用已认证的健康进程，首次使用或连接失效时按需创建。每条待评分样本仍创建独立会话，不加载业务对话历史。裁判只接收评分规则、参考答案与预测，文件、终端和工具操作禁用；当前请求不自动附带原始问题或 metadata。Agent 返回 JSON 分数与理由，平台验证并汇总；可能消耗 Qoder 额度，并非免费。

同一次运行内缓存有效评分，分桶重算不重复请求裁判；新运行会重新评分。认证失败、超时、工具请求或非法评分会显示为该指标的错误，不生成假分数；常规文本匹配指标仍可完成。历史 HTTP 评分缓存不用于 ACP 裁判。

已认证进程可在同一后端生命周期内跨评测复用；命令、参数或环境变量变化会使旧连接失效，服务关闭会清理连接池。认证失效或评分异常时不自动重发，避免重复计费。进程复用、并发隔离及清理使用假的 ACP 客户端测试，本次没有发起真实评分；历史实机握手与会话创建验证见 [实机验证结果](./agent.md#已完成的实机验证)。

## RAG 评测（第一阶段）

新建项目选择 **RAG**，上传 JSONL 或 JSON 对象数组；默认字段仍为 `sample_id`、`label`、`prediction`，结构化内容放在 `input`、`label` 与 `prediction` 内，不要把检索字段仅作为预测文件的其他顶层列。

标注数据 `rag-labels.jsonl`：

```jsonl
{"sample_id":"r1","input":{"question":"退款多久到账？"},"label":{"references":["3个工作日内到账"],"relevant_ids":["d1"]},"topic":"退款"}
```

结果数据 `rag-results.jsonl`：

```jsonl
{"sample_id":"r1","prediction":{"answer":"3个工作日内到账","retrieved_contexts":[{"id":"d1","text":"退款在3个工作日内到账。"}]}}
```

在阶段 3 评测配置（指标 / 分桶字段）中配置：

| 指标 | 数据要求与口径 |
| --- | --- |
| 检索召回 | `label.relevant_ids` 为非空 ID 数组；检索列表按数组顺序排名，重复 ID 保留首次。Recall@K 为前 K 个检索 ID 命中的标注 ID 数除以标注 ID 数，默认 K 为 5、10。文档或片段粒度由你选择，但两侧 ID 必须一致。 |
| 回答正确性 | 使用 `input.question`、`label.references` 和 `prediction.answer`；Qoder 按事实正确性和完整性评分，默认 0–10 分，可修改 Rubric。 |
| 忠实度 | 使用问题、回答和实际 `retrieved_contexts[].text`，不把参考答案作为检索证据；Qoder 按证据支持与矛盾情况评分，默认 0–10 分，可修改 Rubric。 |

只检查检索时取消勾选两个模型评分项；载入或上传数据、保存配置不会调用模型。显式发起执行后，每个启用的模型维度可能消耗 Qoder 额度，评分失败不会自动重发。

缺失或无效预测计入检索召回并按 0 处理；缺少非空标注 ID 的样本不纳入召回平均值并给出说明。正确性缺少参考答案、忠实度缺少实际检索文本或回答缺失时，不生成假分数；模型维度只汇总可评分样本，需同时看评测样本数量、告警和样本明细。两个模型维度的错误互不掩盖，也不影响可完成的检索指标。

同一次运行的评分缓存按维度、问题、参考答案或检索上下文、回答、评分标准及裁判配置区分；分桶重算复用缓存，新运行重新评分。在运行详情 **样本 → 查看证据 / 轨迹** 检查完整输入、检索内容、分数和评分理由。

当前不包含在线检索器、知识库管理、引用质量或无答案拒答专项指标。模型指标的输入、缓存与失败处理使用模拟裁判测试；尚未验证真实 Qoder 的 RAG 评分质量。

## Agent 离线评测（第一阶段）

新建项目选择 **Agent（离线）**。只能上传或复用已上传的离线结果，不支持 command／HTTP 来源，也不会执行、重放工具或访问真实业务系统。下文的普通离线校验不调用模型。

标注数据 `agent-labels.jsonl`：

```jsonl
{"sample_id":"a1","input":{"goal":"完成订单退款"},"label":{"checks":[{"path":"/refund/status","op":"eq","value":"completed"}],"expected_tool_calls":[{"name":"refund","arguments":{"order_id":"o1"}}]},"topic":"退款"}
```

轨迹结果 `agent-results.jsonl`：

```jsonl
{"sample_id":"a1","prediction":{"status":"completed","final_state":{"refund":{"status":"completed"}},"tool_calls":[{"id":"c1","name":"refund","arguments":{"order_id":"o1"},"result":{"ok":true},"status":"completed"}]}}
```

### 成功条件与工具格式

- `input.goal` 为非空目标文本；`label.checks` 必须为非空规则数组。
- `checks.path` 使用 JSON Pointer：`/a/b` 指向嵌套字段，`/items/0` 指向数组首项，`~1` 表示 `/`、`~0` 表示 `~`，空路径指向整个状态。
- `op=eq` 比较 `final_state` 中对应值与 `value`，保持 JSON 类型语义（`true` 不等于 `1`）；`op=exists` 只检查字段存在，允许其值为 `null`。不接受脚本或表达式。
- 任务 `status` 必须为 `completed`、`failed`、`timeout` 或 `cancelled`；完成状态必须提供 `final_state`。
- `tool_calls` 必须是数组，每条包含工具 `name`、`arguments` 对象及上述四种 `status` 之一，可附带 ID、结果与其他记录字段。
- 启用工具指标时需提供 `expected_tool_calls`；每条包含 `name`、`arguments` 对象。缺失该字段表示不可评测，显式 `[]` 表示预期不调用工具。

### 指标与失败口径

| 指标 | 口径 |
| --- | --- |
| 任务成功率 | 只有 `status=completed` 且所有成功规则通过才成功；缺失、无效、失败、超时结果均纳入数据集样本分母并判失败。 |
| 工具调用精确率 | 成功实际调用中与期望名称一对一匹配的数量 / 所有实际调用数。 |
| 工具调用召回率 | 名称一对一匹配的成功调用数 / 期望调用数。 |
| 工具参数匹配率 | 名称和期望参数子集都匹配的成功调用数 / 期望调用数；允许额外参数和不同调用顺序，不要求唯一标准轨迹。 |
| 工具错误率 | 每条有效轨迹中非 completed 调用数 / 实际调用数，再取样本平均；无调用的有效轨迹为 0，缺失或无效轨迹不编造调用错误率。 |

工具指标以有明确期望调用的样本为统计范围；显式无期望且无实际调用时，精确率、召回率与参数匹配率为 1。缺失或无效结果的调用匹配指标按 0 处理；不要仅看工具指标而忽略任务成功率。

运行详情 **样本 → 查看证据 / 轨迹** 展示状态规则实际值、通过情况、工具调用和匹配索引；失败样本保留，不会从列表和任务成功率分母中删除。报告包保留完整结构化样本。

成功校验只能证明上传快照满足条件，不能独立证明业务系统真的发生了操作；轨迹和状态来源应可信，并在分享前脱敏。原四类任务的有效配对统计口径保持不变。

## 结构化对象评测（中等档）

新建项目选择 **结构化对象**（`structured`）。它面向 rfq-creator-ai 这类输出结构化对象的算法：prediction 是 `{title, description, quantity, quantityUnit}` 这样的 JSON 对象，参考值多为约束或期望类别，而不是可直接比对的 golden 文本。

- 该类型**没有参考指标插件**，项目默认指标为空；评测强制使用 **宽表快照**：勾选评判作业（agent 机评或 human 人工），每个作业产出一列评分，不再提供「参考值比对」或维度配置表单（旧组合维度配置仅历史运行可读）。
- `label` 不强制格式，可保存约束 / 期望类别等 JSON；建议上传数据集时选择 **允许缺少参考值**。`input` 可保存原始请求文本，供 Agent 裁判评分时使用。
- prediction 校验只要求是非空 JSON 对象且至少有一个非 null 字段值；字段级业务规则请写进评判作业的 Rubric，本档不提供规则 DSL 引擎，也不含 performance（耗时 / 重试）指标、在线 OAuth2 或 Confluence / Jira 集成。

### rfq raw-results 对象导入

结果文件可以是平铺多列的 raw-results（JSON 数组或 JSONL），例如 `raw-results.json`：

```json
[
  {"sample_id":"q1","title":"轴承询价单","description":"采购 3 件轴承","quantity":3,"quantityUnit":"件","elapsed":1.2,"http_code":200,"retries":0},
  {"sample_id":"q2","title":"螺栓询价单","description":"采购 10 箱螺栓","quantity":10,"quantityUnit":"箱","elapsed":2.5,"http_code":200,"retries":1}
]
```

在阶段 2「上传被测系统输出」展开「字段映射」：

- **对象字段映射**填 `{"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}`（`{预测字段: 来源字段}`，两侧字段名可以不同）；也可以填字段名数组 `["title","description","quantity","quantityUnit"]` 按同名取值。设置后覆盖单字段「预测值字段」。
- **结果附加 metadata 字段**填 `elapsed,http_code,retries`。这些列会并入每条样本的 metadata，在样本页可见，并可作为分桶字段（例如按 `http_code` 分桶查看各评分列表现）。评判作业作用于全部样本，不再按元数据筛选评分范围。

不配置映射时保持原有单字段行为：结果行里嵌套的 `prediction` 对象（`{"sample_id":"q1","prediction":{"title":"…"}}`）可直接上传。命令行等价写法：

```bash
uv run evalctl results upload /path/to/raw-results.json --dataset <dataset_id> --name 'rfq v1' \
  --value-fields '{"title":"title","description":"description","quantity":"quantity","quantityUnit":"quantityUnit"}' \
  --metadata-fields elapsed,http_code,retries
```

命令 / HTTP 来源也可在 `provider_config` 中配置同样的 `value_fields` / `metadata_fields`（HTTP `per_sample` 的响应值本身已是对象时无需映射）。

### 开始结构化宽表快照评测

上传结果后进入阶段 3，向导会强制宽表快照。典型配置：创建一个或多个 agent 评判作业（Rubric 描述字段完整性、数量与单位一致性等，以阶段②结果集为待评上下文），勾选后发起执行，每个作业产出一列评分。agent 评分在标注作业中完成——只有显式运行该 agent 评判作业才调用本机 Qoder 并可能消耗额度；快照运行本身只读取冻结的派生集。human 评判作业的人工评分列在运行后回填，见混合评分示例。想直接查看结构化项目的完整流程，可点击左栏 **载入全流程示例**：它预置模拟 generate 派生集与两个模拟 agent 评判作业（RFQ 多字段评审 + RFQ 报价要素完整性），产出两列评分的宽表快照（全机评模拟），四阶段完成、无 stale，详见 [载入全流程示例](./getting-started.md#载入全流程示例-四阶段完成)。

本档能力已通过后端测试（agent 评判作业使用模拟裁判）与前端构建验证；尚未用真实 Qoder 验证 structured 任务的评分质量。

## 4. 先检查覆盖率，再看分数

详情页的 **数据质量** 分别显示有效配对、缺失预测、无效预测和多余预测。原四类任务的指标只基于有效配对；RAG 和 Agent 按上文各自口径处理缺失和失败样本。不同运行的覆盖率相差较大时，不宜直接把指标高低当成算法优劣。分桶由你选择的元数据字段决定，每个字段最多保留样本最多的 30 个取值。

## 数据集导入与标注作业（P1）

推荐流程是「先导入项目数据集（原始数据）→ 选评测方式（模板任务，或 LLM/Agent 像人一样再标注产出新结果数据）→ 对最终数据做宽表快照评测」。

### 导入项目数据集

数据集是**项目级**的评测种子，同时承载原始导入溯源（来源类型 / 来源配置 / 字段映射 / 校验和 / 状态）与归一化后的评测输入。支持本地表格（`.csv` / `.xlsx` / `.json` / `.jsonl`）与 HTTP 拉取（GET/POST，支持鉴权头、`api_key_env`、超时与重试）。工作区级数据资产层已移除，导入直接归属项目；跨项目复用请重新导入或各自维护数据文件。

1. 预览字段（不落库）：`evalctl datasets preview --file raw.xlsx`，或 HTTP `evalctl datasets preview --config '{"url":"http://…","method":"GET","response_field":"results"}'`。返回 `fields`、前 20 行样例与行数，供字段映射。
2. 上传导入（同步）：`evalctl datasets upload raw.xlsx --project <project_id> --name '询价数据集' --field-mapping '{"sample_id_field":"id","label_field":"label","metadata_fields":["channel"]}'`。映射键覆盖同名扁平参数（`--sample-id-field` / `--label-field` / `--metadata-fields`）；导入时按项目任务类型做标注校验，成功即 ready，归一化为 `{sample_id,label,metadata,record}` 行并保留原始 record 与源文件。
3. HTTP 导入（异步）：`evalctl datasets import-http --project <project_id> --name 'HTTP 表' --config @http.json --reference-policy optional`。状态 pending → running → ready / failed，默认等待就绪（`--no-wait` 立即返回）；失败原因记录在数据集 `error` 字段，未就绪时预览接口返回 409。

xlsx 由后端 openpyxl 解析（首个工作表、首行表头）；HTTP 响应可为数组、`{"results":[…]}` 等数组字段对象，或 JSONL/CSV 文本。

### 标注作业：把评分落地为可复用数据

标注作业（`AnnotationJob`）把「像人一样再标注」产出的评分物化为**派生结果集**（`provider_type=annotation`），而不是在评测运行内临时打分。

- **agent 作业**：`evalctl annotations create --dataset <ds> --name '清晰性标注' --annotator-type agent --rubric '…' --source-result-set <预测结果集>`（`--source-result-set` 提供待评预测上下文），再 `annotations run <job_id>`。作业用本机 Qoder 裁判逐样本评分，失败逐样本隔离为 `{score:null,status:failed,reason}`；只有显式 run 才调用模型并可能消耗额度。
- **human 作业**：`annotations create --annotator-type human …`，再 `annotations import <job_id> scores.csv`（csv/xlsx/json/jsonl）。校验规则与运行级人工回填一致：样本须存在、分数在范围内、failed 须填理由且不填分数、重复键拒绝。human 作业被勾选参与宽表快照时，其评分列在快照中保持待评，运行完成后用运行级 **导入人工评分** 回填（快照不读取作业修订）。
- **agent generate 模式**：`annotations create --annotator-type agent --mode generate --output-schema '{…}' [--rubric '任务/评分规则文本']`，再 `annotations run`。与 judge 的单 `{score,reason}` 不同，generate 按 `output_schema` 产**多字段**结构化预测（`provider_type=generation`，`value_field=prediction`），可附自定义任务/评分规则文本（拼入提示词，输入仍视为待评数据防注入）；不接受 `--source-result-set`，禁止 import。前端 generate 模式提供「载入示例（多字段评分）」一键预填提示词与 schema（clarity/completeness/accuracy/actionability 子分 + overall_verdict + risk_flags + reason），全流程示例项目预置了模拟多字段 generate 派生集供无 Qoder 时查看。
- 每次 run / import 产生**新修订**与新派生结果集，`provider_config.provenance` 记录 `annotator`、job id、`rubric_sha256`、`rule_version`、裁判 `judge_identity` 与 `agent_info`（human 无裁判信息）；旧修订结果集不可变、仍可读。`annotations show <job_id>` 查看 `revisions` 列表。
- **编辑与删除作业**：作业卡片提供「编辑」「删除」。编辑（`PATCH /api/annotations/{id}` / `annotations update`）改名称、Rubric、规则版本、分数范围、阈值或 output_schema，**只影响之后的新快照**，历史修订与已冻结快照不变；改规则未重跑时 `config_stale=true`，卡片提示「需重跑生效」。删除（`DELETE /api/annotations/{id}` / `annotations delete`）按引用情况分流：正在执行的运行引用 → 409 拒绝；已完成/失败的历史快照或其他作业引用 → **归档**（保留记录与派生集，默认列表隐藏、不可再运行或勾选）；无引用 → 物理删除作业及其派生集与文件。**单条历史修订永不删改**——换规则用编辑 + 重跑，或新建作业（新作业 = 新评分列）。

agent 评判作业的最新修订派生集在发起执行时冻结为对应评分列的来源（内部仍记为 `annotation_source`）；generation 派生集可在阶段②选为待评主结果集。宽表快照只读取这些已落地数据，不在运行内调用裁判。

### 迁移与兼容

- 旧组合评估 payload（`combination`）已移除：`POST /api/runs` 传入时返回 400 迁移提示「评测模式（combination）已移除，请改用 annotation_jobs」；CLI 旧 `--combination` 直接报错。更早已移除的运行内 inline Agent 评分同样不再可用，需先建评判作业再勾选执行。
- 历史运行的已存方案 / 样本不改写，仍可读取、生成报告、参与对比与门禁；旧报告中的「维度」即旧方案的评分单元。
- 数据资产层已合并进数据集：`datasets` 表新增 `source_type` / `source_config` / `field_mapping` / `status` / `error` / `updated_at` 列（启动时 `BEGIN IMMEDIATE` + inspect 自迁移）；`annotation_jobs` 表同样自迁移补 `archived_at` 列（归档时间戳，可空）；启动时还会恢复上次进程遗留的 `running` 作业——已有完成修订的回到 `ready`（最新派生集仍可用），从未完成的标记 `failed` 并提示重跑，避免重启后作业卡在「正在运行」而无法重跑；旧库存在 `data_assets` 表时按 `asset_id` 回填溯源后删除该表，`datasets.asset_id` 保留为不再使用的可空孤儿列。checksum 语义不变（upload 为源文件 SHA-256，HTTP 为规范 JSON SHA-256），历史血缘可比。六类任务、structured 与晋升门禁行为不变。
- 本档后端已验证（数据集 xlsx/HTTP 导入、字段映射覆盖、自迁移回填与幂等、标注修订与 provenance、宽表快照评分列、缺失标注失败态、legacy 拒绝、旧运行可读）；前端 UI 已实现（真实 agent 标注作业 run 需本机 Qoder 登录态）。

### 界面操作

- **导入数据集**：阶段 1 下方的导入面板。第一步选择「上传表格」（csv/xlsx/json/jsonl）或「HTTP 拉取」（url/method/响应字段/请求头/请求体），点 **预览字段并继续** 查看字段与样例行；第二步填数据集名称、映射样本 ID / 标注 / 元数据字段并选择参考值策略，点 **导入数据集**。上传同步完成即 ready；HTTP 异步准备，面板轮询到 ready / failed。
- **选用历史数据集**：阶段 1 的数据集历史浏览器支持搜索 / 刷新 / 分页 / 预览，当前种子置顶、其余按创建时间倒序；对就绪数据集点 **用作种子** 直接选用，不重新导入；详情区点 **重命名** 修改数据集名称（仅改名称，数据内容与下游血缘不变）。
- **标注作业**：在阶段 3 宽表快照面板下方的作业区打开作业面板。填名称、标注者（Agent / Human）、Rubric、版本与分数范围；agent 可选预测上下文结果集。agent 点 **运行 / 重跑** 调用 Qoder 产生新修订派生集；human 点 **导入评分** 上传 csv/xlsx/json/jsonl。面板列出此数据集的作业与各修订派生集 ID。
- **作业勾选**：在阶段 3 勾选参与执行的评判作业（agent / human，1–20 个，重复去重）；待评预测固定取阶段②主结果集，参考值统一取数据集 label。agent 作业须有就绪的最新修订派生集；human 作业评分列保持待评，运行后在详情 **人工评分** 页回填。
- **查看来源**：运行详情 **样本** 页逐单元显示标注 provenance（标注者、作业、修订、规则版本、是否模拟）；**对比** 页与晋升门禁、**报告** 页行为不变。

## 引导工作流与阶段回改

引导工作流是项目级主视图：新建项目后中栏落在工作流上，按「评测种子 → 评测数据 → 评测配置 → 汇总报告」四阶段推进；顶部可切回 **对话** 视图，时间线与事件流保持不中断。阶段进度与血缘存于项目 `workflow`，主视图选择存于浏览器 `aec.mainView`，刷新后恢复。想直接查看四阶段完成态，可点击左栏 **载入全流程示例**：结构化 RFQ 项目预置数据集 → 模拟被测系统输出（演示）与双模拟 judge 派生集 → 双评判作业评分列宽表快照（全机评模拟）→ 报告的完整血缘，配置卡预填、无 stale，载入不调用模型，详见 [载入全流程示例](./getting-started.md#载入全流程示例-四阶段完成)。

项目建好后可在引导工作流顶部点击对应阶段卡，回改之前阶段的设置：

- **阶段 1**：分 **历史种子 / 导入种子** 两个 tab，顶部展示当前数据集摘要。历史种子为数据集历史浏览器（搜索 / 刷新 / 分页 / 预览，当前种子置顶、其余按创建时间倒序），可对历史数据集点 **用作种子** 直接选用、点 **重命名** 修改名称；导入种子重新导入数据集。数据集校验和变化会把下游标记 stale（重命名不改变校验和）。数据集已删除时整链重跑报错「数据集已删除，请重新导入」。
- **阶段 2**：分 **历史结果集 / 获取结果集** 两个 tab（与阶段 1 布局一致）。历史结果集为内置浏览器（搜索 / 筛选 / 刷新 / 分页 / 预览，仅 ready 可选），仅显示当前种子数据集的获取类结果集（上传 / 接口 / 命令）；选中即用作待评数据，详情区点 **重命名** 可修改结果集名称（仅改名称，数据与血缘不变）。评判 / 生成派生集不列入获取历史：评判派生集由阶段③勾选的评判作业引用（generation 集可在阶段②选为主结果集）；当前绑定的派生集（如示例的模拟 generate 集）仍在详情区展示并标「派生集 · 当前绑定」。有已保存结果集时默认落在此 tab 并预选。获取结果集含上传被测系统输出（默认）/ 调用被测接口 / 本机命令：上传块可自定义样本 ID / 预测值 / 对象字段映射与 metadata 字段；调用被测接口块可自定义结果集名称，支持 batch / per_sample 与 headers / 密钥环境变量 / 并发 / 超时 / 重试高级配置，并提供 **仅保存设置**（只记录配置，不创建结果集）；本机命令块配置命令 / 参数 / 环境变量 / 输出文件 / 工作目录 / 超时，重跑按已保存配置重建。judge 评判作业在阶段 3。
- **阶段 3**：单面板选择评测方式（**普通评测 / 宽表快照**；structured 任务与允许缺少参考值的数据集强制宽表快照），运行名称、分桶字段与保存 / 执行按钮在公共区。普通评测预填已保存的指标；宽表快照勾选参与执行的评判作业（存入 `stage3.annotationJobs`，1–20 个），下方作业区可创建 / 运行 judge 作业。**保存配置** 只记录设置；**发起执行** 先顺序重跑选中的 agent 评判作业并轮询到就绪（取最新修订），再创建宽表快照运行，并把本次执行配置记为已应用；human 作业不重跑，其评分列运行后回填。
- **阶段 4**：顶部为 **标注宽表**——待评数据逐行 join 各评分列（样本 × 评分列），支持折叠 JSON（每列一个对象列）/ 展开多列（status / score / reason）切换、分页与导出 CSV / XLSX（`GET /runs/{id}/wide-table/export`，按全量样本计算列）。下方 **报告结构配置** 选择报告板块、纳入的指标与分桶字段、**评分列** 与样本明细条数上限，并可按列填写 **通过阈值覆盖（仅本报告）**：只重算本报告展示的通过率，不改快照存储指标与晋升门禁。评分列选择联动报告逐列板块 / 样本明细与宽表预览 / 导出的默认列（宽表可临时覆盖，不改配置）。**保存报告配置** 后点 **生成报告** 按配置生成；**恢复全开** 回到包含全部板块与全部评分列、清空阈值覆盖的默认报告。配置与已生成报告不一致时阶段 4 标记 stale。

stale 语义：保存设置时写入 `configFingerprint`，成功执行时写入 `appliedFingerprint`；两者不同（或上游数据集 / 结果集 / 标注修订变化，或阶段 3 勾选的评判作业缺失 / 修订不符，或阶段 4 报告配置与已生成报告不一致）时该阶段及下游显示 stale 徽章。**平台不会自动重跑**——在阶段卡片或工作流工具栏手动点 **重跑此阶段及下游** / **一键整链重跑**，重跑按已保存配置执行，完成后可重新生成报告。历史项目没有指纹字段时不受此比对影响，仍按数据集 / 结果集 / 修订血缘判断 stale。

保存设置为合并写入：不会丢失已记录的 `resultSetId` / `jobId`，也不会推进 `workflow.stage`；历史运行、报告与保留弹窗（运行详情、标注作业、删除项目、帮助导引）行为不变。

## 宽表快照

宽表快照是阶段 3 的评测方式之一（取代旧「组合评估」）：不再配置维度方案，而是勾选多个**评判作业**（agent 机评或 human 人工），每个作业产出**一列评分**。评分列 ID 即作业 ID，跨运行保持稳定，因此同一作业在不同运行中的评分列可以直接做回归对比。一次运行就是一张**宽表快照**：把待评预测、数据集 label 与各评分列按样本 join 后冻结，原始分数不再变化；报告时再调整统计口径（评分列筛选、分桶字段、按列覆盖通过阈值）。

导入数据集默认仍要求标注；如需混合有、无参考值的样本，在阶段 1 导入时启用 **允许缺少参考值**，预览时可核对该策略。启用后，整列缺失、逐行省略、JSON `null` 或 CSV 空单元格都表示没有参考值。`0`、`false` 和合法的空相关集不是缺失，已提供的值仍须符合任务类型。RAG 的 `input.question` 和 Agent（离线）的 `input.goal` 仍然必填，已提供的结构化标注仍会校验。

**参考值比对（`method=reference`）已从快照路径完全移除**：规则式参考比对只保留在原生六类任务（分类 / 排序 / 文本生成 / 回归 / RAG / Agent 离线）的普通评测（`metric_specs`）模式。允许缺少参考值（`reference_policy=optional`）的数据集不再有参考值评分，改用评判作业评分列；结构化对象项目同样强制宽表快照。快照配置随运行保存，不修改项目默认指标或旧运行。

想直接看效果，可点击左栏 **载入全流程示例**：结构化 RFQ 项目用两个模拟 agent 评判作业（RFQ 多字段评审 + RFQ 报价要素完整性）产出两列评分并完成宽表快照，分数与理由为模拟输出，载入不调用真实模型。在运行详情 **概览 → 查看评分列配置与评分规则** 可查看各列规则；工作流各阶段卡预填同一配置；模拟作业重跑仍为模拟输出，自建真实 agent 作业运行才调用 Qoder。详见 [载入全流程示例](./getting-started.md#载入全流程示例-四阶段完成)。

### 评分列与执行口径

- **勾选作业**：阶段 3 宽表快照面板列出本数据集的 judge 评判作业（agent / human），勾选 1–20 个参与执行（重复 ID 自动去重）。每列冻结作业的 Rubric、规则版本、分数范围与通过阈值，作用于**全部样本**，不再按参考值有无或元数据筛选范围；元数据字段可用作分桶字段，在报告里按桶查看各列表现。
- **发起执行**：先顺序重跑选中的 **agent** 作业并轮询到就绪，取最新修订派生集（`provider_type=annotation`）作为该列来源，再创建运行、冻结宽表。**human** 作业不重跑：其评分列保持待评（pending），运行完成后在详情用 **导入人工评分** 回填（不读取作业修订）。
- **agent 列**：评分在标注作业中完成——作业用本机 Qoder CLI 的独立 ACP 裁判会话逐样本打分，仅发送显式 `input`、`prediction` 和规则，落地为带 provenance 的派生结果集；快照运行只读取该派生集，不在运行内调用裁判。待评文本始终是数据，裁判禁用工具、MCP、文件及终端。
- **API / CLI**：`POST /api/runs` 传 `annotation_jobs: [job_id, …]`（不与 `metric_specs` 同传）；CLI 为 `evalctl runs create --jobs <jobId,…>`。通过 API / CLI 创建时，agent 作业须已有就绪的最新修订派生集（同项目、同数据集；先 `annotations run`），human 作业无需修订。structured 任务与允许缺少参考值的数据集必须传 `annotation_jobs`。旧 `combination` payload 返回 400 迁移提示「评测模式（combination）已移除，请改用 annotation_jobs」；CLI 旧 `--combination` 直接报错。
- **费用与失败**：只有显式运行 agent 评判作业才可能调用 Qoder 并消耗额度；上传文件、保存配置、创建快照运行、查看报告、分桶或导入人工评分不会发起模型请求。单条评分异常在作业内逐样本隔离为失败，不自动重试，也不清空其他成功结果。Agent（离线）项目仍只上传或复用已有轨迹，不执行、不重放工具。

历史运行的已存方案与样本不改写：旧「组合评估」运行（含参考值比对与人工维度）仍可读取、生成报告并参与对比，其报告中的「维度」即旧方案的评分单元。

### 混合评分示例

选一个 **文本生成** 项目。将下面几段内容分别保存为相应文件。数据包含一条有参考回答的样本、两条无参考回答的样本。文件是操作素材，不是评测结果；实际评分和报告以运行输出为准。本示例未用真实 Qoder 发起评分。

`mixed-data.jsonl`：上传时选择 **允许缺少参考值**，把 `topic`、`review_queue` 设为元数据字段。

```jsonl
{"sample_id":"s1","input":{"question":"哪里能查看物流？"},"label":"在订单详情页查看物流。","topic":"物流","review_queue":false}
{"sample_id":"s2","input":{"question":"可以改收货地址吗？"},"topic":"物流","review_queue":true}
{"sample_id":"s3","input":{"question":"发票抬头填错了怎么办？"},"label":null,"topic":"发票","review_queue":true}
```

`mixed-results.jsonl`：在阶段 2 上传预测，沿用 `sample_id` 与 `prediction` 字段映射。

```jsonl
{"sample_id":"s1","prediction":"请在订单详情页查看物流。"}
{"sample_id":"s2","prediction":"请先查看是否已发货。如果未发货，可在订单详情页尝试修改地址。"}
{"sample_id":"s3","prediction":"请在开票记录中查看处理方式。"}
```

准备两个评判作业（机评 + 人工），再用它们的作业 ID 发起宽表快照。可用 `topic`（或 `review_queue`）分桶：

```bash
# 机评列：回答质量（agent judge，需本机 Qoder 登录态；只有 run 才调用模型）
uv run evalctl annotations create --dataset <dataset_id> --name '回答质量' \
  --annotator-type agent --rubric '按是否回应问题、是否给出可操作的下一步各给 0 到 5 分。不要凭空推断商家政策。' \
  --min-score 0 --max-score 10 --pass-threshold 8 --source-result-set <result_set_id>
uv run evalctl annotations run <agent_job_id>
# 人工列：客服人工复核（human judge，不启动模型）
uv run evalctl annotations create --dataset <dataset_id> --name '客服人工复核' \
  --annotator-type human --rubric '对可核实且可执行的客服指引按 0 到 10 分评分，无法核实可标为失败并说明原因。' \
  --min-score 0 --max-score 10
uv run evalctl runs create --dataset <dataset_id> --result-set <result_set_id> \
  --name '客服宽表快照' --jobs <agent_job_id>,<human_job_id> --slice-fields topic
```

两列都作用于全部样本：机评列在发起执行时重跑取最新修订（CLI 创建则要求作业已有就绪修订）；人工列保持待评，运行后回填。

`mixed-human.csv`：这是一个人工提交示例，不是平台生成的结果。在运行完成后，从详情选择 **导入人工评分**。`dimension_id` 填 human 评判作业 ID（即人工评分列 ID）。如需保留导入前的状态，先保存一份运行报告。

```csv
sample_id,dimension_id,status,score,reason,reviewer
s1,<human_job_id>,scored,9,指引与参考答案一致,示例复核人
s2,<human_job_id>,scored,8,区分未发货场景且指引可执行,示例复核人
s3,<human_job_id>,failed,,缺少开票政策材料无法核实,示例复核人
```

评分文件支持 JSON 对象数组、JSONL 与带表头的 CSV。每行用 `sample_id`、`dimension_id` 定位；`status` 可为 `scored` 或 `failed`，有分数时可省略该字段，默认 `scored`。评分行需提交范围内的有限数值 `score`；失败行需说明 `reason`，不填分数；`reviewer` 可选。只能填已完成运行中的人工评分列单元，可补待评结果或更正已导入的人工失败，不能覆盖已有成功人工评分。文件中有重复键、未知 ID、超范围分数或任何其他无效行，整批不会写入。完整命令见 [evalctl 宽表快照和人工评分](../reference/cli.md#宽表快照和人工评分)。

### 阅读评分列结果

运行详情按评分列和分桶显示总样本数、适用数以及各状态的计数和原因。运行完成不等于每个单元都已评分：

| 状态 | 含义 |
| --- | --- |
| `scored` | 有有效评分。指标为已评分样本的平均分；作业设了通过阈值时另有通过率。 |
| `pending` | human 评分列适用，且预测有效，等待导入评分。 |
| `failed` | 缺预测、预测无效、标注评分异常或人工报告失败。待评和评分失败不当作零分。 |
| `not_applicable` | 新快照的评分列作用于全部样本，不产生该状态；仅旧存储运行的参考维度可能保留。 |

同时看实际分母和无值原因。宽表快照不合成总分；同数据集的快照运行之间可做[回归对比与晋升门禁](#快照回归对比与晋升门禁)。报告可在人工回填后生成新版，旧快照保留。

### 快照回归对比与晋升门禁

同一数据集上两次**已完成的宽表快照运行**可以在运行详情 **对比** 页比较（快照运行不能与普通评测运行互相对比；普通六类的对比行为不变）。评分列 ID 即作业 ID，跨运行稳定，同一作业的列自动对齐。对比按样本 × 评分列给出五类清单：

| 清单 | 判定 |
| --- | --- |
| regression（回归） | 基线已评分的单元在候选中评分失败，或共同得分下降。 |
| fix（修复 / 提升） | 基线失败的单元在候选中已评分，或共同得分提升且无下降。 |
| changed_output（输出变化） | 预测内容变化，但该样本没有任何回归或提升单元。 |
| new（新增） | 候选新增的评分列单元或样本。 |
| removed（移除） | 基线独有、候选中不存在的评分列单元或样本。 |

待评（pending）与不适用不计为回归；人工评分列尚未回填时不会产生虚假回归。每类清单最多展示 200 条，超出会在告警中说明总数。页面同时展示逐列的指标差值（平均分、通过率）。

**晋升门禁**要求同时满足：零回归单元 + 当前修订的人工批准。在对比页填写批准人与备注后点 **记录人工批准**；批准绑定当时的修订号，人工回填产生新修订后自动失效，需重新批准，也可随时 **撤销批准**。门禁状态、回归数与批准信息会写入对比报告（**生成对比报告**）。API 为 `POST /api/runs/{run_id}/promotion`，body `{"approved": true, "reviewer": "…", "note": "…"}`。报告级的通过阈值覆盖只改变该报告展示的通过率，不影响门禁判定。

该门禁是流程标记，不会自动切换基线或修改任何运行数据；是否采纳候选版本仍由人决定。

宽表快照路径由后端测试（agent 作业使用模拟裁判）与前端构建覆盖，含混合数据导入、机评 + 人工评分列、错误批次拒绝、人工回填与新旧报告快照；回填不重新请求裁判。未使用真实 Qoder 验证登录、模型表现或额度消耗。

下一步：[普通评测对比与报告导出](./reports.md)，或查看[宽表快照报告与修订](./reports.md#宽表快照报告与修订)。
