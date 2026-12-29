# evalctl 命令参考

`evalctl` 是本地评测服务的 CLI。它要求后端已启动；在 `apps/server/` 下用 `uv run evalctl` 执行，在 Agent 会话工作区中通常可以直接用 `evalctl`。

| 环境变量 | 用途 |
| --- | --- |
| `EVAL_API_URL` | 本地 API 地址，默认 `http://127.0.0.1:8000`。 |
| `EVAL_PROJECT_ID` | 当前项目的默认 ID。 |
| `EVAL_SESSION_ID` | 关联运行和报告到当前会话时间线。 |

## 查看资源

```bash
cd apps/server
uv run evalctl projects list
uv run evalctl projects show <project_id>
uv run evalctl datasets list --project <project_id>
uv run evalctl datasets show <dataset_id> --preview 5
uv run evalctl results list --dataset <dataset_id>
uv run evalctl runs list --dataset <dataset_id> --limit 10
```

以下命令中的 `<...>` 都需要替换为实际 ID，不是要直接复制到 shell 的重定向符号。使用默认项目时，可先设置 `EVAL_PROJECT_ID`。

## 创建评测并生成报告

在 `apps/server/` 下执行；数据路径替换为本机文件路径：

```bash
uv run evalctl datasets upload /path/to/labels.jsonl --project <project_id> --name '标注集 v1' --metadata-fields channel
uv run evalctl results upload /path/to/predictions.jsonl --dataset <dataset_id> --name '候选 v2 预测'
uv run evalctl runs create --dataset <dataset_id> --result-set <result_set_id> --name '候选 v2' --slice-fields channel
uv run evalctl runs show <candidate_run_id> --json
uv run evalctl compare <candidate_run_id> --baseline <baseline_run_id>
uv run evalctl reports create --run <candidate_run_id> --baseline <baseline_run_id>
```

- `results create` 可通过 `--provider-type command` 或 `--provider-type http` 调用其他[结果来源](../guide/evaluation.md#_2-选择预测结果来源)。`--config` 接受 JSON 对象字符串或 `@文件`。Agent（离线）项目禁止此入口，必须用 `results upload` 导入轨迹；RAG 与 Agent 的结构化格式见[评测指南](../guide/evaluation.md#rag-评测-第一阶段)。
- `results upload` 支持 `--value-fields`（`{预测字段: 来源字段}` JSON 对象、字段名数组 / 逗号分隔列表，或 `@文件`）把多列拼成对象 prediction，`--metadata-fields`（逗号分隔）把 `elapsed,http_code,retries` 等结果列并入样本 metadata；两者也可放进 command / HTTP 的 `--config`。不设置时保持单字段 `--value-field` 行为。示例见[rfq raw-results 对象导入](../guide/evaluation.md#rfq-raw-results-对象导入)。
- `runs create` 可用 `--metrics` 覆盖指标配置；不传则使用项目的默认指标。`--slice-fields` 不传则使用项目的默认分桶字段。
- `results create` 和 `runs create` 默认等待完成；要立即返回资源 ID，使用 `--no-wait`。之后可用 `results show` 或 `runs show` 查询状态。
- 去掉 `reports create` 的 `--baseline` 会生成单次运行报告；终端会打印下载地址。
- REST `POST /api/reports`（ReportCreate）支持可选 `config` 字段定制报告结构：`{"sections": {"basic": true, "quality": true, "metrics": true, "perClass": true, "confusion": true, "samples": true, "slices": true, "warnings": true, "scoreStatus": true, "perDimension": true, "rubricConfig": true, "gate": true}, "metrics": ["accuracy"], "sliceFields": ["channel"], "sampleLimit": 20}`。`sections` 中置 `false` 的板块不写入 markdown；`metrics` / `sliceFields` / `dimensions` 为 `null` 或省略表示全部纳入；`dimensions` 为评分列 ID（评判作业 ID）列表，过滤逐列板块与对比逐列清单；`thresholds` 为 `{评分列 ID: 通过阈值}` 对象，仅单运行报告有效——用快照冻结的逐样本分数按新阈值重算本报告展示的通过率，不改运行存储指标与晋升门禁，阈值须在该列评分范围内；对比报告传入 `thresholds` 返回 400。`sampleLimit` 限制结构化任务判定明细条数（默认 20）。标注宽表导出走 `GET /api/runs/{id}/wide-table/export?format=csv|xlsx&mode=folded|expanded&dimensions=a,b`（运行须已完成）。`config` 为 `null` 或省略时生成包含全部板块的完整报告（现行为），配置会记入报告包 `report.json` 的 `meta.config`。CLI `reports create` 暂未提供 `--config` 参数，需要定制时走 REST 或工作流阶段 4 的报告结构配置。
- 查看具体子命令的选项，例如 `uv run evalctl runs create --help`。

## 数据集导入与标注作业

评测种子（原始数据）直接导入为项目数据集（工作区级资产层已移除）；标注作业把 agent / human 评分落地为可复用的派生结果集。

```bash
cd apps/server
# 预览字段（不落库）：本地表格或 HTTP
uv run evalctl datasets preview --file /path/to/raw.xlsx
uv run evalctl datasets preview --config '{"url":"http://127.0.0.1:9000/rows","method":"GET","response_field":"results"}'
# 上传导入项目数据集（csv/xlsx/json/jsonl，同步，按项目任务类型校验标注）
uv run evalctl datasets upload /path/to/raw.xlsx --project <project_id> --name '询价数据集' \
  --field-mapping '{"sample_id_field":"id","label_field":"label","metadata_fields":["channel"]}'
# HTTP 拉取导入（异步，默认等待就绪）
uv run evalctl datasets import-http --project <project_id> --name 'HTTP 表' --config @http.json \
  --reference-policy optional --metadata-fields channel
uv run evalctl datasets list --project <project_id>
uv run evalctl datasets show <dataset_id> --preview 5
# 标注作业：agent 运行 / human 导入
uv run evalctl annotations create --dataset <dataset_id> --name '清晰性标注' \
  --annotator-type agent --rubric '按清晰性 0–10 分' --source-result-set <预测结果集_id>
uv run evalctl annotations run <job_id>
uv run evalctl annotations create --dataset <dataset_id> --name '人工复核' --annotator-type human --rubric '…'
uv run evalctl annotations import <job_id> /path/to/scores.csv
# agent generate 模式：生产结构化输出（非评分）
uv run evalctl annotations create --dataset <dataset_id> --name 'RFQ 生成' \
  --annotator-type agent --mode generate --output-schema '{"title":"string","description":"string","quantity":"integer","quantityUnit":"string"}'
uv run evalctl annotations run <job_id>
uv run evalctl annotations list --project <project_id>
uv run evalctl annotations show <job_id>
# 编辑作业配置（只影响未来快照，历史修订不变）
uv run evalctl annotations update <job_id> --name '新名称' --rubric '改后的规则' --pass-threshold 8
# 删除作业（被历史快照或其他作业引用则归档，否则物理删除及其派生集）
uv run evalctl annotations delete <job_id>
```

- `datasets preview` 用 `--file`（本地表格）或 `--config`（http JSON / @文件）二选一；返回字段、前 20 行与行数。`--field-mapping` 接受 `{sample_id_field,label_field,metadata_fields}` JSON 或 @文件，映射键覆盖 `upload` 的同名扁平参数（`--sample-id-field` / `--label-field` / `--metadata-fields`）。
- `datasets upload` 同步导入并做任务级标注校验，成功即 ready；`datasets import-http` 异步准备（pending → running → ready / failed），默认等待就绪，`--no-wait` 立即返回。`--reference-policy` / `--metadata-fields` 两个入口语义一致。数据集未就绪时 `GET /api/datasets/{id}/preview` 返回 409。
- `annotations create` 的 `--source-result-set` 为 agent 标注提供待评预测上下文；`run` 仅适用于 agent 作业（默认等待就绪并打印新修订派生集 ID），`import` 仅适用于 human 作业。每次 run / import 产生新修订新派生集（`provider_type=annotation`，带 provenance），旧集不可变可读。
- **编辑与删除**：`annotations update <job_id>` 改作业当前配置（`--name/--rubric/--rule-version/--min-score/--max-score/--pass-threshold/--output-schema`，按需传），**只影响之后的新快照**——历史修订与已冻结快照不变；改了规则但未重跑时 `config_stale=true`（前端提示需重跑生效）。`annotations delete <job_id>`：若有正在执行的运行引用则 409 拒绝；若被已完成/失败的历史快照或其他作业（`source_result_set_id`）引用则**归档**（`archived_at` 置位，保留记录与派生集，默认列表不再显示、不可再运行/勾选；API `GET /api/annotations?include_archived=true` 可查归档）；无任何引用则物理删除作业及其派生结果集与产物文件。**单条历史修订永不删改**，换规则用 update + 重跑或新建作业。归档/删除接口为 `PATCH /api/annotations/{id}` 与 `DELETE /api/annotations/{id}`。
- **标注作业双模式（`--mode`）**：`judge`（默认）评判标注，派生集 `provider_type=annotation`，值为 `{score,status,reason,reviewer}`；勾选参与宽表快照的 agent judge 作业须有就绪的最新修订派生集，其评分冻结为对应评分列；`generate` 生产输出，必填 `--output-schema`（1–32 个字段，字段名以字母开头、类型限 string/number/integer/boolean/object/array/null），可选 `--rubric` 作为自定义任务/评分规则文本（拼入生成提示词，≤8000 字符；留空用通用指令），不接受 `--source-result-set`，派生集 `provider_type=generation`、值为符合 schema 的预测对象（`value_field=prediction`），provenance 含 `mode=generate` 与 `schema_sha256`，可在阶段②选为待评主结果集。generate 作业禁止 `import`（返回 400），也不能作为评分列参与宽表快照。两种模式都只有显式 `run` 才调用本机 Qoder。
- **多字段评分示例**：generate 配合 `--rubric` 可产多字段结构化评分（子维度分 + 总判定 + 风险标记 + 理由）。前端「标注作业」generate 模式提供「载入示例（多字段评分）」一键预填提示词全文与配套 schema（`clarity_score`/`completeness_score`/`accuracy_score`/`actionability_score`/`overall_verdict`/`risk_flags`/`reason`）；全流程示例项目预置了模拟多字段 judge 作业与 annotation 派生集、模拟 generate 作业与 generation 派生集（model-free），无 Qoder 时也可直接查看多字段输出。提示词全文见 `agent-scoring-prompt.md`。
- agent 评判作业的最新修订派生集在宽表快照中冻结为对应评分列的来源（`runs create --jobs <jobId,…>`）；generation 集可在阶段②「历史结果集」选为待评主结果集。
- **项目工作流血缘（`workflow`）**：`PATCH /api/projects/{id}` 接受 `workflow` JSON 对象，后端按浅合并存储（保留旧键、覆盖同名键，上限约 16KB），不新增端点；形状由前端写入（`{version,stage,datasetId,datasetChecksum,stage2,stage3,stage4,updatedAt}`），后端视为 opaque JSON。`stage2` 可含 `config`（HTTP 设置）与 `configFingerprint`/`appliedFingerprint`；`stage3` 可含 `metricSpecs`、`annotationJobs`（评判作业 ID 列表）、`sliceFields` 与同名字段指纹（旧项目的 `combination` / `judgeJobs` 键仅历史保留）。指纹为配置的稳定 JSON 序列化：保存设置写 `configFingerprint`，成功执行写 `appliedFingerprint`，两者不同即该阶段及下游 stale（前端手动重跑，后端不调度）；历史 workflow 无指纹字段时不参与该比对。因后端仅浅合并顶层键，前端保存阶段设置时自行合并完整 `stage2`/`stage3` 对象。`projects show --json` 可读取 `workflow`。旧项目默认 `workflow={}`、旧标注作业默认 `mode=judge`；启动自迁移为 `datasets` 补齐来源 / 状态列，并在旧库存在 `data_assets` 表时回填溯源后删除该表（详见[评测指南的迁移与兼容](../guide/evaluation.md#迁移与兼容)）。

## 宽表快照和人工评分

先选一个 **文本生成** 项目，用[混合评分示例](../guide/evaluation.md#混合评分示例)保存数据与预测文件。在 `apps/server/` 下执行，把 `<...>` 替换为真实项目 ID、上一步返回的资源 ID 或当前修订号：

```bash
uv run evalctl datasets upload /path/to/mixed-data.jsonl --project <project_id> \
  --name '混合标注' --reference-policy optional --metadata-fields topic,review_queue
uv run evalctl results upload /path/to/mixed-results.jsonl --project <project_id> \
  --dataset <dataset_id> --name '客服回答'
# 机评列：agent judge 作业（run 才调用 Qoder）
uv run evalctl annotations create --dataset <dataset_id> --name '回答质量' \
  --annotator-type agent --rubric '按是否回应问题、是否给出可操作的下一步各给 0 到 5 分。' \
  --min-score 0 --max-score 10 --pass-threshold 8 --source-result-set <result_set_id>
uv run evalctl annotations run <agent_job_id>
# 人工列：human judge 作业（不启动模型）
uv run evalctl annotations create --dataset <dataset_id> --name '客服人工复核' \
  --annotator-type human --rubric '对可核实且可执行的客服指引按 0 到 10 分评分。' --min-score 0 --max-score 10
uv run evalctl runs create --project <project_id> --dataset <dataset_id> \
  --result-set <result_set_id> --name '客服宽表快照' \
  --jobs <agent_job_id>,<human_job_id> --slice-fields topic
uv run evalctl runs show <run_id> --json
uv run evalctl reports create --run <run_id>
uv run evalctl runs import-human-scores <run_id> /path/to/mixed-human.csv \
  --expected-revision <revision> --json
uv run evalctl reports show <report_id> --json
```

- `datasets upload --reference-policy` 接受 `required`（默认）或 `optional`（允许缺少参考值）；后者只能用宽表快照（`--jobs`）。structured 任务同样必须用 `--jobs`。
- `runs create --jobs` 接受逗号分隔的评判作业 ID 列表（1–20 个，重复自动去重），每个作业产出一列评分，评分列 ID 即作业 ID。与 `--metrics` 互斥；宽表快照不应用项目默认指标，`--slice-fields` 仍可省略。作业须属于当前项目且使用同一数据集、为 judge 模式：**agent 作业须已有就绪的最新修订派生集**（`provider_type=annotation`；CLI / API 创建不会自动重跑作业，先 `annotations run`，工作流界面的 **发起执行** 才会自动重跑并轮询到就绪）；human 作业无需修订，其评分列保持待评，运行后用 `runs import-human-scores` 回填。旧 `--combination` 已移除，使用即报错；API 旧 `combination` payload 返回 400 迁移提示「评测模式（combination）已移除，请改用 annotation_jobs」。模型调用发生在标注作业 run 时，`runs create` 本身只读取已落地数据、不调用 Qoder。
- 首次 `reports create` 可保存导入前快照；记录其报告 ID 以便后续查阅。导入命令所需的 `--expected-revision` 从 `runs show --json` 的 `summary.combination.revision` 读取（内部存储键仍为 `summary.combination`）。如发生修订冲突，先读取最新运行、核对已有评分，再决定是否重试。
- `runs import-human-scores` 接受 JSON、JSONL 或 CSV，只能导入到已完成的宽表快照运行；每行 `dimension_id` 填 human 评判作业 ID（即人工评分列 ID）。命令返回更新后的运行；要获取完整结果，用 `--json`，并从 `summary.combination.report_id` 读取回填后的当前报告 ID，作为 `reports show` 的 `<report_id>`。同一批次若没有产生变化，不会创建新修订。旧报告 ID 仍可查看；详见[宽表快照报告与修订](../guide/reports.md#宽表快照报告与修订)。
- `compare` 与 `reports create --baseline` 支持两次已完成的宽表快照运行：输出按样本 × 评分列的 regression / fix / changed_output / new / removed 清单、逐列指标差值与晋升门禁状态；快照运行不能与普通评测运行互相对比。门禁批准通过 API 记录：`POST /api/runs/{run_id}/promotion`，body `{"approved": true, "reviewer": "批准人", "note": "可选备注"}`（`approved: false` 撤销）；批准绑定当前修订，回填后需重新批准。判定口径见[快照回归对比与晋升门禁](../guide/evaluation.md#快照回归对比与晋升门禁)。

直接调用 API 时，`POST /api/datasets` 通过 multipart 字段 `reference_policy` 指定策略；`POST /api/runs` 在普通创建参数外传 `"annotation_jobs": ["<job_id>", …]`，省略 `metric_specs` 或设为 `[]`。运行接口返回 `summary.combination`（内部存储键不变），其中 `dimensions` 为冻结的评分列配置（列 ID 即作业 ID），`revision` 为当前运行修订号；回填后包含 `report_id`。通过 `POST /api/runs/{id}/human-scores` 提交 multipart `file` 和 `expected_revision`，响应为更新后的同一运行。
