# 规划器怎样选一条路线

如果目标要一份参考记录，规划器先问“谁能提供它”；如果提供者需要上游材料，再从该输入反向寻找生产者。已有材料和已选步骤可以复用。一个可用输入可以支撑多个输出，共用的上游步骤在一条路线中只计一次。[路线搜索](../../src/kernal/route.py) · [组合测试](../../tests/test_graph_route.py)

一次 `plan` 请求提供已发布的**目标图 IRI**。内核先把目标图与所选本体放在一起做一致性检查；若返回 `unknown` 或 `inconsistent`，就交回 `semantic_check`。一致时，把知识、模型、扩展本体、固定模块和本次推导图提供给路线搜索。检索候选时看到相似标签可以帮助人找资料，进入路线则需要可追踪的类型关系和约束依据。[请求入口](../../src/kernal/api.py) · [发现实现](../../src/kernal/library_graph.py)

## 哪些依据会改变路线

| 目标写了什么 | 规划怎样判断 |
| --- | --- |
| `requires`、`available` | 对比概念 IRI，或从实际概念沿类型及子类边走到所需类型。每一步见证都记录来源图。已知“是读数”不足以满足更具体的“是质量读数”。 |
| `scope`、`componentType` | 每个参与组件的适用域需覆盖目标范围；组件类型要求约束最终输出的提供者。 |
| 具名 `hardConstraint` | 路线上每个组件都需明确声明 `satisfies` 该条件，上游也要检查。声明是选路依据，运行时可另设独立检查。 |
| 数值 `hardConstraint` | `metric` 指定指标谓词，`min`、`max` 是包含边界的有限数值。多步路线要声明指标用 `sum`、`min` 或 `max` 合并；数值须使用该指标约定的单位。 |
| `requiresCheck`、`usesGraph` | 路线需要包含可达的检查状态和声明的依赖图。真正通过检查发生在执行时。 |

目标可以用 `availablePort`、`requiredPort` 描述材料和交付物，组件则用 `inputPort`、`outputPort`。消费端声明的单位、量种、角色、参考系等条件须有来源支持；嵌套字段按 JSON Pointer 对应。供方范围要落在需方容许范围内，同一调用中的同一个 `subjectVariable` 要绑定同一对象。两个来源都能满足要求而无法区分时，会留下歧义。例如两个探头都提供温度，仅凭“温度”无法指定是水箱 A 的探头。[端口匹配与见证](../../src/kernal/route.py)

举例说，规定路线总耗时至多 10 秒时，两个串行环节各耗 6 秒且指标按和累计，就会超过上限。即使两个环节都能提供正确的类型，也应在 `near_matches` 中看到拒绝依据。缺少汇总规则时也无法给出整条路线的数值承诺。[评分与拒绝理由](../../src/kernal/route.py)

## 读返回结果

- `ready` 带 `selected`、`entry` 和 `plan_graph`。候选步骤记录组件与修订图、每个输入的来源、检查依据和局部键。计划以 `Invoke` 调用组件，把局部端口名映射为共享的概念 IRI 键；末尾的 `Final` 结束计划。
- `selection_required` 带候选 IRI。声明 `minimize` 或 `maximize` 后，先剔除被别的候选全面压过的路线。即使只剩一个 Pareto 候选，也需再次 `plan`，在 `choice` 传入其 IRI，或在目标中给出 `n:select`。没有指标偏好时，优先步骤少的路线，同长并列仍需选择。
- `blocked` 时查看 `near_matches` 的 `reason` 和来源，例如输入缺失、承诺无依据、必要检查不可达。改变材料、目标或组件修订后可重新规划。

返回的计划图保存 `n:goalGraph`、候选、评分和拒绝原因。选中路线后有 `n:entry`、`n:usesGraph`、`n:requiresCheck`。直接使用 Python 时，`route.plan(dataset, goal_graph_iri, knowledge_graph_iris, *, choice=None)` 返回四元组集合和结果字典，协议入口负责保存图。[计划生成](../../src/kernal/route.py) · [运行条件](05-runtime-roles-tools.md)

同一领域的本体有多个修订时，可以在规划请求中用 `ontology_graphs` 指定参与本次判断的扩展图，固定基础模块始终随同载入。用 `knowledge_graphs` 指定候选组件、模型及其依赖的图。省略时使用库中已发布的范围。计划的 `semanticBasis` 指向可独立检查的 OWL 判断；更换推理依据会产生新的计划身份。
