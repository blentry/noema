# 08 外部 AI 协议

CLI 和 MCP 共用七个动词：`discover`、`check`、`freeze`、`run`、`submit`、`inspect`、`register`。

| 动词 | mode / projection | 作用 |
|---|---|---|
| discover | describe / list / search / methods / terms | 发现 Component、分类、子目标规则、术语及折叠 children 摘要 |
| check | validate / plan / change | 校验 Goal、规划 Component、检查 Component 草案和 Goal 版本变化 |
| freeze | — | 固定 Goal、Component 版本、realization、输入和预算 |
| run | — | 执行根 Component，返回 execution_ref |
| submit | — | 提交 Component 草案或外部产物并运行检查 |
| inspect | report / gap / verdict / trace / artifact / status | 读取报告、Gap、Judgment、递归 Execution、产物和状态 |
| register | component / package | 发布 Component 或 Package |

`register(mode=component)` 是唯一 Component 发布入口。`check(mode=validate)` 检查组件草案或词汇包并返回可登记的定义。标准词汇可从本地提交的固定格式来源导入。`register(mode=package)` 可独立发布词汇包，或发布固定工程成员的 Package。响应回显 action 及 mode 或 projection。unknown action 使用 requested_action 字段，不伪造有效 action。

`discover` 的 Component 卡片显示根 interface、contract 摘要、realization 类型、声明的适用对象、children 数量和展开引用。默认折叠子 Component。词条卡片显示稳定 ID、种类、首选语言标签、定义、来源和使用端口。同一概念的别名合并展示；同标签的不同 ID 各自保留。`run` 返回根 execution_ref，递归 trace 通过 `inspect(projection=trace)` 获取。

报告固定 Snapshot、Goal、词汇包、映射和解析规则，含搜索边界、预算与 stop_reason。完整范围耗尽后才允许报告 missing_capability。默认报告预算和卡片数来自部署配置。

首次导入文件使用 `submit` 的 `file`、`port` 和可选 `media_type`。返回的 `blob_ref` 定位原始字节，`artifact_ref` 同时固定端口和媒体类型。新的组件可用 `executor_digest=blob_ref` 和 `binding={"type":"python","function":"run"}` 调用本机 Python 源码。函数接收命名输入和参数，返回按输出端口命名的字典。脚本中的 `check(values, parameters)` 可用其源码摘要作为契约 `check_ref`。

`register(mode=component)` 使用组件引用和 `status` 更新生命周期。包的 `pins` 固定成员。查询返回的 `ref` 可交给 `discover(mode=describe)` 读取完整组件。恢复运行向 `run` 提交 `execution_ref` 和新请求键；重复投递同一请求沿用原键。[正式协议 Schema](../../src/kernal/schemas/protocol.schema.json)

`inspect(projection=status)` 返回剩余预算及暂停原因。调用预算在组件边界记账。需要追加时可发 `run`，在 `execution_ref` 旁传 `additional_budget`（含 `expansions` 和 `wall_ms`）。同一请求键只追加一次。用 `inspect(projection=trace)` 的 `step_id` 可以取指定的子树，例如 `root/sensor`。
