# 08 外部 AI 协议

CLI 和 MCP 使用相同的动作、JSON 请求和响应。开始工程项目时提供含 `project.json` 的目录。内核固定实际读到的材料、源文件和库快照。

| 动作 | 请求及返回 |
|---|---|
| `plan` | `payload.project` 指向工程目录，预览可选路线、搜索范围和缺口。在组件层用 `mode=component/validate/change/freeze` 规划、校验、修订或冻结 |
| `run` | `payload.project` 新建任务。响应给出 `project_ref`、状态、已尝试路线、预算、产物和判断 |
| `submit` | 向 `project_ref` 提交 `step`、`check` 或具名 `material` 声明，更新本次任务并写回工程目录。用于已冻结组件执行时也可提交材料 |
| `resume` | 按 `project_ref` 继续，可附 `additional_budget`，或用 `observed_action` 提交未决外部动作的结果 |
| `discover` | `waiting` 查询待处理任务。组件使用 `list/search/describe`，规则和术语使用 `methods/terms` |
| `inspect` | `project` 读项目，`receipt` 读请求回执，`artifact` 分页读产物。另有组件运行的 `status/trace/verdict`、计划的 `report/gap` 和库的 `qualification/impact/usage` |
| `register` | 用 `component/package/qualification` 登记组件、包或反例处置。项目步骤发布时提交 `project_ref`、`step_id` 和稳定接口，用 `qualify` 运行固定的包验收 |

项目清单可在 `ports` 中一次声明探头、时钟等具名端口，材料与步骤直接用名称引用。引用处可补充对象和字段的约束，已声明的属性须一致，字段按 JSON 指针逐项合并。指定方向的端口只能用在对应方向。目标输出名用于同等可行路线之间的选择，可行性和交付成本优先。已登记类型从词汇包取得编码，局部类型缺省使用 JSON，原始文件用端口的 `encoding: "bytes"` 声明。

项目的步骤可以声明参数的有限选项和成本，或有界整数、有理数及线性约束。搜索从所需产物向输入回溯，候选运行按独立判据评估。完整枚举且满足成本目标时可给出 `optimal=true`。只有一个求解见证、预算耗尽或缺少可支持的判据时，要同时阅读搜索状态与逐项判断。[项目格式](../../src/kernal/schemas/project.schema.json)

```json
{"action":"plan","payload":{"project":"examples/cold-chain"}}
```

`run`、`submit`、`resume` 等写请求还带 `request_key`。同一次重发使用同一键。项目的 `outputs` 使用交付物名称作为键，值为 `inspect(projection=artifact)` 可读取的内容摘要。项目尝试里列出的 `executions` 是登记组件的执行引用，可继续读取它们的输入、输出与子调用轨迹。[完整协议](../../src/kernal/schemas/protocol.schema.json) · [补件实例](../../scripts/accept_projects.py)

工程判据可以声明 `predicate`。实际选用了已登记组件时，内核按本次输入、判断轴与命题查找适用的独立资格记录，并在判断中列出 `evidence_refs`。缺少依据时提交带参考材料的检查器。

## 组件、资格与单次调用

`register(mode=component)` 是唯一 Component 发布入口。`plan(mode=validate)` 检查组件草案或词汇包并返回可登记的定义。标准词汇可从本地提交的固定格式来源导入。`register(mode=package)` 可独立发布词汇包，或发布固定工程成员的 Package。响应回显 action 及 mode 或 projection。unknown action 使用 requested_action 字段，不伪造有效 action。

`discover` 的 Component 卡片显示根 interface、contract 摘要、realization 类型、声明的适用对象、children 数量和展开引用。默认折叠子 Component。词条卡片显示稳定 ID、种类、首选语言标签、定义、来源和使用端口。同一概念的别名合并展示；同标签的不同 ID 各自保留。`run` 返回根 execution_ref，递归 trace 通过 `inspect(projection=trace)` 获取。

报告固定 Snapshot、Goal、词汇包、映射和解析规则，含搜索边界、预算与 stop_reason。完整范围耗尽后才允许报告 missing_capability。默认报告预算和卡片数来自部署配置。

首次导入文件使用 `submit` 的 `file`、`port` 和可选 `media_type`。返回的 `blob_ref` 定位原始字节，`artifact_ref` 同时固定端口和媒体类型。新的组件可用 `executor_digest=blob_ref` 和 `binding={"type":"python","function":"run"}` 调用本机 Python 源码。函数接收命名输入和参数，返回按输出端口命名的字典。脚本中的 `check(values, parameters)` 可用其源码摘要作为契约 `check_ref`。

`register(mode=component)` 使用组件引用和 `status` 更新生命周期。包的 `pins` 固定成员。查询返回的 `ref` 可交给 `discover(mode=describe)` 读取完整组件。恢复运行向 `resume` 提交 `execution_ref` 和新请求键；重复投递同一请求沿用原键。[正式协议 Schema](../../src/kernal/schemas/protocol.schema.json)

`inspect(projection=status)` 返回剩余预算及暂停原因。调用预算在组件边界记账。需要追加时可发 `resume`，在 `execution_ref` 旁传 `additional_budget`（含 `expansions` 和 `wall_ms`）。同一请求键只追加一次。用 `inspect(projection=trace)` 的 `step_id` 可以取指定的子树，例如 `root/sensor`。

资格用例按 Package 摘要运行，结果固定实现与适用范围。未取得所需资格的路线可显式指定探索用途。[组件库治理](10-library-governance.md)
