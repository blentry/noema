# 08 外部 AI 协议

本地 CLI 与 MCP 共用同一应用接口。协议将外部 AI 的操作压到七个动词，各自用 mode 或 projection 说明具体行为。请求、报告和错误均使用结构化 JSON。响应回显 action 和适用的 mode 或 projection；freeze、run、submit 响应只回显 action。[MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [JSON Schema 2020-12](https://json-schema.org/draft/2020-12)

## 七个动词

| action | mode 或 projection | 责任 |
|---|---|---|
| discover | describe / list / search / methods | 浏览分类概览、分页读取卡片、按目标或产物寻找候选，或在 methods 模式查询分解规则。 |
| check | validate / plan / change | 校验目标；对目标与材料作规划；或基于 parent_goal_ref 创建新目标版本并返回差异。 |
| freeze | — | 固定已审计划、目标、库快照、输入、预算和执行边界。 |
| run | — | 启动或恢复冻结计划，返回 execution_ref。 |
| submit | — | 提交指定交接点产物及其来源引用，运行关联检查。 |
| inspect | report / gap / verdict / trace / artifact / status | 按引用取得摘要、单个 gap、裁决、追溯、授权产物或运行状态。 |
| register | entry / template | 登记一个合格 entry，或发布具来源和实例证据的 Template。 |

discover 的根描述、分页列表和定向查询是同一发现接口的投影。check 聚合输入校验、计划构造与目标变更。inspect 用 projection 返回报告、缺口、裁决、追溯、字节和运行状态。请求键、错误分类、授权和范围仍由同一稳定信封约束。每类职责都有正向与失败 Schema 样例，参见 [action_cases.json](examples/action_cases.json)。

## 十五项职责到七个动词的映射

原接口名仅供迁移对照；请求只接受右列的动词和选择器。调用方根据工作目的选择右列的动词和模式；它们共用七个动作的授权、幂等与错误处理。

| 原接口（对照） | 职责 | 动词 | mode / projection |
|---|---|---|---|
| `describe` | 描述系统与分类 | discover | describe |
| `capabilities.list` | 分页列出能力卡片 | discover | list |
| `catalog.search` | 搜索目录候选 | discover | search；单独查询分解规则时用 methods |
| `precheck` | 预检结构化目标及已知材料 | check | validate |
| `plan.check` | 生成、续查或局部修订候选计划 | check | plan |
| `plan.explain` | 解释计划选择或解释单个缺口 | inspect | report / gap |
| `plan.freeze` | 冻结目标、计划、快照及预算 | freeze | 无 |
| `plan.run` | 启动或恢复执行 | run | 无 |
| `plan.status` | 读取执行状态与待办 | inspect | status |
| `solution.submit` | 交回候选产物或候选子图 | submit | 无 |
| `verdict.get` | 取回裁决和验收依据 | inspect | verdict |
| `artifact.get` | 读取经授权的产物字节 | inspect | artifact |
| `trace.get` | 读取依赖和执行来源 | inspect | trace |
| `capability.register` | 发布库内容与泛化模板 | register | entry / template |
| `request_change` | 提交根目标变更并取得版本差异 | check | change |


## 信封与幂等

CLI 从 stdin 接收 JSON，请求 stdout 返回一个 JSON 对象，诊断写 stderr。MCP stdio 暴露同一套动词和参数 Schema，不把各库内容逐条投影成工具定义。

以下英文消息均有 JSON Schema 正例。首次请求携带带类型的产物与验收规则，续查只需上轮引用和一个增量操作。搜索可以先返回存在性见证，再按需读取完整依据。[首次请求](examples/protocol/start.valid.json) · [续查](examples/protocol/continue-search.valid.json) · [有可行见证的报告](examples/protocol/witness.valid.json)

所有写操作需 request_key。服务保存已提交请求的规范摘要与响应。相同键和相同内容重试返回原结果；相同键异内容返回 key_conflict。读操作固定其快照并提供可复现摘要。每个报告引用完整内部报告，包含所有检查分支与进度。完整对象按需读取，且每次展开仍检查授权。

status / level / 单项 verdict / search_state 是不同维度。planned 表示报告所问层次有候选方案；partial 表示已有实际可用子图但还有交接或 gap；blocked 表示已识别的硬阻塞；unknown 表示预算或未决条件使问题暂无结论；refuted 表示目标约束在受限检查片段内冲突。unknown 与 blocked 的 CLI 业务退出码均为 0，必须以 scope.search_state 和 stop_reason 区分“未搜索完”与“完整范围内没有可行路线”。结构错误、权限失败、环境故障和内部错误使用不同错误码。

## 分层交互

- **发现。** describe 提供当前快照和可展开的领域摘要。list 分页返回按该调用者权限计算的候选卡片。search 可用英文描述、产物或材料定位候选；分类提示只影响次序。有限返回数不代表候选全集。
- **检查。** validate 校验 Goal 和材料引用。plan 首次请求提交 Goal，可附材料、局部 candidate 子图、方法提示与预算；响应给引用、scope、简卡、已确认步骤、gap 与下一步。plan 的续查请求必须给 report_ref 和 delta，固定原 Goal、权限和快照。可增加预算、补材料或替换 candidate 子图中的一个明确边界节点；根验收条件若变化必须走 change 新目标。
- **变更。** change 请求必须带 parent_goal_ref、新 Goal 和变更理由。服务创建子目标版本并返回可核对的差异。禁止在续查报告里悄然修改 Goal。
- **冻结与运行。** freeze 只接受该 report_ref 下的计划，重新核对授权、预算、条目版本和材料摘要。run 成功响应只返回 execution_ref。后续进度走 inspect projection=status，不在执行接口混入状态查询。
- **交接。** submit 指定 execution_ref、节点 ID 和候选产物引用。未通过的候选仍保留在项目记录中，响应给反例与待办。检查通过可生成本次 Derivation；只有显式 register/template 且满足发布门槛才能成为可搜索模板。
- **登记。** register/entry 按事务写入已通过结构与许可检查的 entry。register/template 需要来源推导、实例判断、side conditions、反例记录、作者署名与发布检查。新用途依然须重新绑定和验收。

## 报告预算

部署可配置 default_report_budget 与 max_cards，调用者可在 check/plan 的 options 中覆盖本次报告预算。字节预算覆盖本地 JSON 序列化响应。MCP 限制模型可见的全部结构化数据和文本投影；超过投影预算时仅返回引用与 more_details。分页和完整内容按需读取。库的规模目标与检索融合参数在默认值表中单独配置。[默认值与依据](09-alternatives-decisions.md)

## 范围、负结论与错误

每个 plan 报告的 scope 固定 registry_key、bounds_ref、权限/可见范围、深度、Budget、逻辑片段、材料、可用转换、检索及规划配置。search_state 仅取 complete 或 incomplete。stop_reason 指明遇到预算、不可判定、范围耗尽或找到存在性见证。missing_capability 需完整搜索见证，表明当前所需产物无生产者、无适用 Adapter、在已授权的引用中也找不到可嵌入的 Derivation。报告携带 scope、stop_reason 和 witness_ref，详单由 inspect 的 gap 投影取回。单候选连接错误不能推出全库失败。

已识别的动词发生错误时，信封回显 action 和 error{code,path,message}。未知的动词在 requested_action 中保留原输入，返回 unknown_action 错误，此时 action 缺省。常用 code 包括 invalid_request、unknown_action、reference_unavailable、forbidden、key_conflict、version_conflict、environment、internal。语义缺口保留在正常业务结果里，不冒充传输层错误。

## 按操作验收

协议 Schema 和英文用例对每个动词的请求、成功响应和失败形状分别校验；服务按项目和快照核对权限并解析内容引用。候选列表上限、缺口完备性、字节预算与输入权限还需应用层在运行时检查；JSON Schema 仅决定消息结构和受约束字段。[协议 Schema](schemas/protocol.schema.json) · [英文动作案例](examples/action_cases.json)
