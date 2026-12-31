# 评测报告与导出

阶段 5 在执行的**标注宽表**（原始列 + 标注列）上配置度量并生成报告。执行结束（succeeded / cancelled / failed）且已有宽表结果即可生成；取消或失败的执行也能就已完成的样本出报告。界面以 **AI 生成报告** 为主（详见[评测指南](./evaluation.md#ai-生成报告)）；本文说明手工度量配置（API / CLI）。若该执行已完成[人工抽检](./evaluation.md#评测抽检)，报告会附带「人工抽检」段（严格 / 加权正确率），JSON 导出含 `inspection` 字段。

## 配置度量

报告配置（`metric_config`）由三部分组成：

### 聚合度量（metrics）

每项度量作用于一个标注列（`{维度 id}.{字段 key}`，如 `completeness.score`）：

| 聚合 | `agg` | 口径 |
| --- | --- | --- |
| 平均分 | `mean` | 非空数值的算术平均；布尔值与非数值不参与。 |
| 通过率 | `pass_rate` | 数值 ≥ `params.threshold` 的比例（阈值默认 0）。 |
| 取值分布 | `distribution` | 各非空取值的计数，适合枚举列（如 `usability.verdict`）。 |
| 非空计数 | `count` | 有值的样本数；分母为过滤后的全部样本。 |

**`null` 与错误值不计入分母**：执行中解析失败、超出评分范围或模型未返回的字段记为 `null`，不会当作 0 分拉低均值。每项度量都附带实际分母，读报告时先看分母再看数值。

```json
{
  "metrics": [
    {"field": "completeness.score", "agg": "mean"},
    {"field": "completeness.score", "agg": "pass_rate", "params": {"threshold": 7}},
    {"field": "usability.verdict", "agg": "distribution"}
  ]
}
```

### 分桶（group_by）

选一个**原始元数据列**（如 `topic` 或 `channel`），按取值把过滤后的样本分组，每个桶重算全部度量。桶按样本数从多到少排列，空值归入「(空)」桶。分桶用于检查整体表现是否被少数渠道或主题掩盖。

### 过滤（filters）

按列值筛选参与统计的样本，多个条件按 AND 组合。每个条件为 `{column, op, value}`：

| `op` | 含义 |
| --- | --- |
| `eq` / `ne` | 等于 / 不等于（保持 JSON 类型语义） |
| `in` | 取值在给定数组内 |
| `gt` / `lt` | 大于 / 小于（仅数值列，布尔值不参与） |
| `contains` | 字符串包含 |

过滤既可筛原始列（如 `channel eq 网页`），也可筛标注列（如 `usability.verdict ne FAIL`）。报告会同时给出样本总数与过滤后数量。

## 生成与下载报告

1. 通过 API `POST /api/executions/{id}/reports`（body 为 `{title?, metric_config}`）或 CLI `evalctl reports create --config` 提交手工度量配置生成报告；`metric_config` 缺省时报告只含样本计数。界面用户直接用阶段 5 的 **AI 生成报告**。
2. 报告即时渲染 Markdown：总体度量表 + 各分桶度量表，每行附分母。同一执行可多次生成，历史报告在列表中保留，配置随报告保存。
3. 下载三种格式（API `GET /api/eval-reports/{id}/download?format=…`）：
   - **Markdown**（`format=md`）：完整报告文本。
   - **JSON**（`format=json`）：标题、执行 ID、度量配置与结构化结果，便于程序处理。
   - **宽表 CSV**（`format=csv`）：执行的完整标注宽表（原始列 + 标注列，含 BOM，Excel 可直接打开），对象 / 数组单元格序列化为 JSON 文本。

报告与宽表可能包含待评内容、模型标注与元数据；分享前请先检查敏感字段。没有 PDF 导出，也没有 ZIP 报告包。

## 阅读建议

- 先核对**分母**：标注失败或字段错误多的列，均值与通过率只反映成功标注的部分；到阶段 3 的过程查看器检查失败样本的字段错误。
- 分布度量适合枚举判定列；数值列同时看 mean 与 pass_rate，阈值变化只需重新生成报告，不必重新执行。
- 换模型或改规范后重新执行，再分别生成报告对比；历史执行与报告不受影响。执行与规范快照的关系见[引导工作流与阶段回改](./evaluation.md#引导工作流与阶段回改)。