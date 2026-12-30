# evalctl 命令参考

`evalctl` 是本地评测服务的 CLI，对应五阶段流程：**评测数据 → 评测配置 → 评测执行 → 评测抽检 → 评测报告**（抽检目前经界面 / REST API 操作）。它要求后端已启动；在 `apps/server/` 下用 `uv run evalctl` 执行，在 Agent 会话工作区中通常可以直接用 `evalctl`。

| 环境变量 | 用途 |
| --- | --- |
| `EVAL_API_URL` | 本地 API 地址，默认 `http://127.0.0.1:8000`。 |
| `EVAL_PROJECT_ID` | 当前项目的默认 ID（多数命令的 `--project` 缺省值）。 |

全局 `--json` 输出完整 JSON。`<...>` 需替换为实际 ID。`--config` 类参数接受 JSON 字符串或 `@文件路径`。

## 项目

```bash
cd apps/server
uv run evalctl projects list
uv run evalctl projects show <project_id>
```

## 阶段① 评测数据（eval-tables）

构造一张**已含待评内容**的原始二维表（上传 csv/xlsx/json/jsonl）。详见[评测数据](../guide/evaluation.md#评测数据)。

```bash
uv run evalctl eval-tables list --project <project_id>
uv run evalctl eval-tables upload /path/to/table.csv --project <project_id> --name '询价单评测表' --sample-id-field sample_id
uv run evalctl eval-tables show <table_id>
uv run evalctl eval-tables rows <table_id> --offset 0 --limit 20
uv run evalctl eval-tables delete <table_id>
```

- `upload` 同步导入并推断列类型，成功即 `ready`；`sample_id` 缺失时按行自动生成。HTTP 拉取走工作流界面或 REST `POST /api/projects/{id}/eval-tables`（`source_type=http` + `source_config`）。
- `delete` 在被执行引用时拒绝（409）。

## 阶段② 评测配置（eval-specs）

编写规范：结构化标注维度 + 自然语言规则。详见[评测配置](../guide/evaluation.md#评测配置)与[规范结构](../guide/evaluation.md#规范结构)。

```bash
uv run evalctl eval-specs list --project <project_id>
uv run evalctl eval-specs create --project <project_id> --config @spec.json
uv run evalctl eval-specs show <spec_id>
uv run evalctl eval-specs delete <spec_id>
```

`spec.json` 示例（标注列名为 `{维度id}.{字段key}`）：

```json
{
  "name": "RFQ 报价质量规范",
  "rules": "按报价质量对每条询价单对象逐维度标注。",
  "input_columns": ["question", "title", "description", "quantity", "quantityUnit"],
  "dimensions": [
    {"id": "completeness", "name": "完整性", "rules": "按报价要素完整性 0–10 打分",
     "fields": [{"key": "score", "type": "number", "score_range": [0, 10], "description": "完整性综合分"}]},
    {"id": "usability", "name": "可报价判定", "rules": "判定是否可直接报价",
     "fields": [{"key": "verdict", "type": "enum", "enum": ["PASS", "WARN", "FAIL"]}]}
  ]
}
```

- 字段类型限 `number/integer/boolean/string/enum/array`；`number/integer` 可设 `score_range:[min,max]`，`enum` 须给非空 `enum` 数组。`delete` 在被执行引用时拒绝。

## 阶段③ 评测执行（executions）

选 Qoder 模型发起评判，逐样本标注并回写宽表。详见[评测执行](../guide/evaluation.md#评测执行)。

```bash
uv run evalctl executions create --project <project_id> --table <table_id> --spec <spec_id> \
  --name '候选评测' --model 'Auto' --concurrency 2
uv run evalctl executions list --project <project_id>
uv run evalctl executions show <execution_id>
uv run evalctl executions wide-rows <execution_id> --offset 0 --limit 20
uv run evalctl executions cancel <execution_id>
# 删除执行（级联删除宽表/过程记录/关联报告；进行中拒绝）
uv run evalctl executions delete <execution_id>
# 重跑失败/未完成样本（在原执行上就地覆盖，保留已成功，不新增执行历史）
uv run evalctl executions retry-failed <execution_id>
# 模拟执行（不调用真实模型，用于演示/测试）
uv run evalctl executions create --project <project_id> --table <table_id> --spec <spec_id> --simulated
```

- `create` 默认等待完成并打印进度（processed/total），`--no-wait` 立即返回。`--model` 缺省用 Qoder 当前模型；可选模型见 `GET /api/agents/qoder/models`（即 `qoder --list-models`）。
- 每样本一次 ACP 回合产出所有维度，逐字段解析校验（类型/范围/枚举），错误隔离。实时进度与逐样本过程（prompt/原始输出/解析字段）走工作流界面或 SSE `/api/sessions/{execution.session_id}/stream`。
- `cancel` 取消进行中的执行，保留已完成部分的宽表。
- `delete` 删除已结束的执行，**级联删除**其宽表、过程记录与关联报告及产物文件；进行中（queued/running）拒绝（409）。REST：`DELETE /api/executions/{id}`。工作流界面执行历史卡片悬停显示删除按钮。
- `retry-failed` 针对已结束（failed/cancelled/succeeded）的执行，**在原执行上就地重跑失败与未完成的样本**，保留已成功样本的宽表行与过程记录，覆盖原任务、补全整表，**不新增执行历史**；规范与模型沿用原执行。无失败样本时返回 400。REST：`POST /api/executions/{id}/retry-failed`（返回更新后的同一执行）。

## 阶段④ 评测报告（reports）

对执行宽表配置度量生成报告。详见[评测报告](../guide/reports.md#配置度量)。

```bash
uv run evalctl reports create --execution <execution_id> --title '报价质量报告' --config @metrics.json
uv run evalctl reports list --project <project_id>
uv run evalctl reports show <report_id>
```

`metrics.json` 示例：

```json
{
  "metrics": [
    {"field": "completeness.score", "agg": "mean"},
    {"field": "completeness.score", "agg": "pass_rate", "params": {"threshold": 7}},
    {"field": "usability.verdict", "agg": "distribution"}
  ],
  "group_by": ["topic"],
  "filters": [{"column": "channel", "op": "eq", "value": "RFQ"}]
}
```

- 聚合限 `mean/pass_rate/distribution/count`；`pass_rate` 用 `params.threshold`。`group_by` 按原始列分桶，`filters` 支持 `eq/ne/in/gt/lt/contains`。null/错误值不计入分母。
- `reports show` 打印 markdown；下载 md/json/csv 走 `GET /api/eval-reports/{id}/download?format=md|json|csv`。

## REST 速览

完整端点见[REST API 速览](../guide/evaluation.md#rest-api-速览)。演示示例：`POST /api/demo/eval` 载入一个完整的模拟核心阶段示例（10 行 RFQ 表、双维度、模拟执行、报告），无需真实模型。