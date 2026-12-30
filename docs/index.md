---
layout: home

title: 帮助中心
hero:
  name: AlgoEval Copilot
  text: 算法效果评测帮助中心
  tagline: 导入已含待评内容的二维表，编写标注规范，让本机 Qoder 模型逐行评判，再生成可下载的报告。也可以让本地 Agent 编排评测。
  actions:
    - theme: brand
      text: 五阶段快速上手
      link: /guide/getting-started#快速上手
    - theme: alt
      text: 查阅评测指南
      link: /guide/evaluation

features:
  - title: 评测数据与评测配置
    details: 上传或 HTTP 拉取已含待评内容的二维表；编写标注维度与自然语言规则，预览「原始列 + 标注列」的宽表骨架。
    link: /guide/evaluation
    linkText: 查看数据与规范
  - title: 评测执行与评测报告
    details: 选择 Qoder 模型逐行标注，实时进度与逐样本过程查看；配置 mean / pass_rate / distribution / count 度量、分桶与过滤，下载 Markdown、JSON 与宽表 CSV。
    link: /guide/reports
    linkText: 查看度量与导出
  - title: 连接本地 Agent
    details: 接入 Qoder CLI 或内置测试 Agent，了解工具审批、会话记录和 evalctl 用法。
    link: /guide/agent
    linkText: 查看 ACP 接入
  - title: 载入全流程示例
    details: 一键载入 10 行 RFQ 模拟示例，核心阶段全部完成、不调用真实模型；删除项目前核对 ID 与关联数据。
    link: /guide/getting-started#载入全流程示例
    linkText: 查看示例与删除
---