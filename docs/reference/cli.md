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
- `runs create` 可用 `--metrics` 覆盖指标配置；不传则使用项目的默认指标。`--slice-fields` 不传则使用项目的默认分桶字段。
- `results create` 和 `runs create` 默认等待完成；要立即返回资源 ID，使用 `--no-wait`。之后可用 `results show` 或 `runs show` 查询状态。
- 去掉 `reports create` 的 `--baseline` 会生成单次运行报告；终端会打印下载地址。
- 查看具体子命令的选项，例如 `uv run evalctl runs create --help`。
