# 08 外部 AI 协议

外部 AI 可以直接提交已经澄清的目标。Noema 在当前有权读取的库中搜索，返回一份简短的英文报告。AI 自主决定下一轮是冻结已有路线、继续自动搜索、提供材料，还是修改局部流程。

## 同一组操作

Python 3.12 应用层接受 JSON 对象。CLI 从 stdin 读请求，stdout 返回单个 JSON 结果，诊断写入 stderr。MCP 使用官方 Python SDK 的 stdio 传输，工具名称与操作名称相同。MCP `tools/list` 公布下表固定操作，工具参数对应 `payload`，应用层根据工具名补上 `action` 后与 CLI 共享校验、权限和处理逻辑。两种入口均可按引用取回完整对象。[MCP 工具与结构化响应](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [Python SDK](https://github.com/modelcontextprotocol/python-sdk)

请求使用 `{action,payload}`，成功响应使用 `{action,result}`。结构化调用错误使用 `{action,error:{code,path,message}}`。CLI 退出码依次为良构业务结果 0、内部错误 1、输入/不可用引用/权限错误 2、服务运行环境故障 3。已打开的库缺少某个计划所需的工具时，返回带 `environment` 缺口的业务结果。写操作的 payload 提供 `request_key`。服务持久化已提交的请求内容摘要和响应。重复写入可返回同一结果，同键异内容返回 `key_conflict`。错误码为 `invalid_request`、`unknown_action`、`reference_unavailable`、`forbidden`、`key_conflict`、`version_conflict`、`environment` 和 `internal`。未知动作可回显该名称；错误路径采用 JSON Pointer，空串表示整个请求。

| 操作 | 请求的必需信息 | 结果及用途 |
|---|---|---|
| `describe` | 可省略全部字段。可传分类 ID 或分页游标 | 当前快照、支持的协议版本、领域和可展开的分类摘要，区分可交付配方与仅可提供局部模块的分类。 |
| `capabilities.list` | 可选分类、游标 | 当前快照的可见简卡和下页游标，包括条目与适用范围引用。 |
| `catalog.search` | 英文查询、所需产物或已有材料至少一项，可传分类提示 | 有匹配依据的候选卡片、通道和游标。游标固定快照、策略、权限和查询。 |
| `precheck` | goal、可选材料引用 | 规范化的目标、未绑定字段与校验诊断。 |
| `plan.check` | 首次 goal，可续查 report_ref 与 delta | 按公开 Schema 输出紧凑规划报告。每轮保存可重放的内部报告与范围，并生成引用。 |
| `plan.explain` | report_ref，可选 gap_ref、node_id 或分页游标 | 范围、选中/拒绝原因、条件差异、阻塞见证和未探索分支，可分页读取。 |
| `plan.freeze` | report_ref、plan_ref、获准的执行预算、request_key | 核对权限、预算和计划依赖，绑定目标版本、具体条目版本和材料，返回冻结计划引用。尚待外部交付的步骤列明接手人和验收条件。 |
| `plan.run` | 冻结计划引用、request_key，可附已有执行引用 | 新建或继续执行，返回执行引用、成功步骤和下一个交付位置。 |
| `plan.status` | 执行引用 | 读取已完成步骤、当前待办、剩余预算和产物引用。 |
| `solution.submit` | 执行引用、步骤 ID、产物引用、request_key | 按该步骤声明的检查器验证，返回判断或具体反例，记录提交者。 |
| `verdict.get` | 执行引用或主张引用 | 给出每项验收的证据种类、等级、范围和未满足项。 |
| `artifact.get` | 内容摘要，可选字节范围 | 按调用者权限读取固定字节与媒体类型。MCP 可先返回资源链接。 |
| `trace.get` | 计划、执行或判断引用，可选游标 | 固定快照上的来源、节点、转换、检查与下游依赖。 |
| `capability.register` | 已检验条目、visibility、request_key，可附来源缺口 | 原子登记一个条目并返回新快照。材料、能力、适配器和配方共用此动作。 |
| `request_change` | 原 goal_ref、新 goal、变更理由、request_key | 创建带父引用的新目标版本，返回规范化差异。在新一轮 `plan.check` 中重新核对受影响义务。 |

## 首次、续查与局部替换

[协议 Schema](schemas/protocol.schema.json) 定义全部十五个动作的请求、成功响应与统一错误结构，其中 `plan.check` 支持首次请求、续查和简短业务响应。JSON Schema Draft 2020-12 校验形状和条件。引用内容、权限、端口相容性、范围完备见证及字节上限由应用层检查。[英文动作案例集](examples/action_cases.json) 为每个非规划动作给出请求与成功响应，另含每个动作的失败样例及错误信封反例。样例摘要为独立测试对象的占位标识。[JSON Schema](https://json-schema.org/draft/2020-12)

- **首次。** `goal` 携带所需输出和验收条件。可附 `material_refs`、`recipe`、`category_hints`、`budget` 或固定 `registry_key`。分类提示可多选或省略。若业务规则需要一个尚无答案的事实，保留待确认分支并返回具体问题。[首次请求](examples/protocol/start.valid.json)
- **继续自动搜索。** `report_ref` 固定目标、库、规则版本和已读材料，`delta.op = more_search` 增加工作量及时间预算。服务恢复已查状态和未探索分支，返回 `parent_report_ref`。至少多查一个允许的分支或给出停止依据。引用无法在原权限与快照下恢复时返回 `reference_unavailable`。换快照需首次提交。预算耗尽时，AI 可以选择让机器续查。[续查请求](examples/protocol/continue-search.valid.json) · [耗尽报告](examples/protocol/unfinished.valid.json)
- **提供事实或材料。** `delta.op = provide_material` 引用目标缺口和新材料。要求材料已登记、可读，并能满足该缺口签名。补材料产生新报告和新的材料范围摘要，确定其可能影响的生产者、替代路线和使用方。已证实且依赖一致的局部结果可复用。[补材料请求](examples/protocol/provide-material.valid.json)
- **主动改一段流程。** `delta.op = replace_subgraph` 指定待替换节点和内嵌配方。以节点原有的输入、输出和验收条件为边界，把新子图接回原计划，保留独立分支，重新查找下游绑定并检查根验收。上轮无可引用节点时，可以首次提交同一目标及包含替代拆法的配方。[局部配方请求](examples/protocol/replace-subgraph.valid.json)
- **修改需求。** 改控制目标、最大误差等要求须显式产生新目标版本。服务拒绝同一条续查请求同时覆盖 goal 和 report_ref。[无效续查](examples/protocol/silent-goal-change.invalid.json)

已确认的项目硬约束随目标保存。候选证据不足可以提议澄清或邀请 AI 给出新配方。存在完整解决方案时允许先返回一个见证，AI 无需等全范围搜索结束。[有效路线示例](examples/protocol/witness.valid.json)

## 简短报告与搜索状态

`report_ref` 指向已持久化的完整结果，不含该结果自身的引用。服务对完整对象取摘要后生成简版投影。无向量通道时，证据链和缓存同样记录当次可用通道。结构枚举固定稳定顺序与最大扩展次数。墙钟超时还需保存实际检查的节点和余下队列，按引用可取回当时结果。

| 字段 | 确切含义 |
|---|---|
| `goal_ref`、`plan_ref` | 本次结构化目标的版本和已提出的完整或部分计划。 |
| `level` | 正在回答的层次 `realizable`、`bindable`、`assured`、`executable`。运行就绪只覆盖该计划的环境与预算。 |
| `status` | `planned` 有该层次达标的路线。`partial` 有实际可复用的局部方案，尚有待办。`blocked` 有带范围的阻塞见证。`unknown` 表示预算、归属或判定条件让所问问题尚无答案。`refuted` 有形式见证说明根目标在指定条件下冲突。 |
| `scope` | `registry_key` 固定库快照。`bounds_ref` 指向完整搜索记录，包含深度、量化域、预算、可见库策略、材料、规则、转换和求解片段。简版回显 `depth_bound`、`fragment`、`search_state` 和 `stop_reason`。 |
| `confirmed_steps`、`cards`、`gaps` | 可复用步骤、候选及其匹配依据、当前能证实的缺口。每个 gap 含种类、责任方、见证和下一步。预算耗尽等运行观察可独立记录。 |
| `next_actions`、`more_details` | 调用方可以选的下一步以及是否有额外详情。详单/检索见证用 `plan.explain` 读取。 |

查询发动前从目标和快照编译有限搜索范围。对闭合的范围完成所有相关生产者和转换检查后，记录 `search_state=complete`、`stop_reason=scope_exhausted` 和可重放的范围见证。仅在该条件下允许报告 `missing_capability`。已确定的环境阻塞、根目标矛盾或某一具体接法的冲突各有自己的检查见证。该接法的失败不能排除其他方案。仅查看前 K 条、超时或碰到不可判定条件时记录 `incomplete`，并返回实际做到的局部结果或 `unknown`。[穷尽范围产生的缺口](examples/protocol/exhaustive-gap.valid.json) · [越界否定反例](examples/protocol/ranked-gap.invalid.json)

**默认输出预算是零到三张卡片，4096 字节。** CLI 计量完整紧凑响应的 UTF-8 字节。MCP 计量返回给模型的全部应用可见内容（含结构化对象、任何文字、链接及包装字段）。使用紧凑 JSON，先留出必要字段、阻塞见证引用和下一步，按相关性加入步骤及卡片。装不下的长文本与详情存在 `report_ref`，设置 `more_details=true`。MCP 避免重复附送报告全文，显式展开时分页。客户端记录实际阅读 token 和轮次，校验时还要分别断言字节数与卡片数上限。

## 操作验收

按倒立摆库中已有的通用构建、驱动检查和仿真能力提交循迹目标。先读短报告。若未搜完则只加预算。若缺传感器标定则只补对应材料。若需要从灰度阵列估计横偏则提交局部子图。每轮均验证保留分支的条目和输入摘要相同。已变动之处有新的绑定、根目标验收和材料范围。查出可行项排第十一、目标改版、游标跨快照、超额响应、以及无读取权限的引用均有独立的失败断言。[双项目验收种子与命令](evidence/two_projects/README.md) · [组合规则](04-planning-gaps-composition.md) · [库与检索验收](03-library-authoring-retrieval.md)
