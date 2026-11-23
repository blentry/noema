# 04 规划、缺口与组合

规划入口可以只有 Goal、附候选子图，或引用一个 Derivation 作为可复用部分。Method 与已发布 Template 可以建议分解和搜索路线；它们都需经过同一组目标、端口、材料、资源与证据检查。[目标与推导](02-domain-model.md) · [候选发现](03-library-authoring-retrieval.md)

## 层次与范围

| level | 问题 | 所需见证 |
|---|---|---|
| realizable | 当前范围是否存在结构路线？ | 每个节点输入都有材料、边界输入或上游生产者。 |
| bindable | 对象、端口、参数、材料、资源能否一致绑定？ | 边界、对象身份、转换及约束在同一个候选图中一致。 |
| assured | 当前用途的必要主张是否有合适证据？ | 每项必要主张的证据类型、等级和范围满足 Goal 的验收条件。 |
| executable | 指定软件步骤在冻结环境是否就绪？ | 工具、输入、权限和资源预检通过。 |

每份报告带 registry_key、depth_bound、fragment、预算、可见范围、材料、端口约束、资源策略、转换和未展开分支的引用。search_state 为 complete 或 incomplete。展示列表的长度与搜索是否完整独立记录。

planned 表示所问层次有满足条件的候选。partial 表示存在可复用子图但有未完成 gap。blocked 是当前完整范围内的阻塞见证。unknown 是范围内仍有预算耗尽或无法判定项。refuted 仅表示 Goal 本身的指定约束在声明片段中矛盾。报告状态不等于 Judgment verdict。

## 有限规划

1. 根据硬目标、端口输出、验收、Method 规则和用户已确认条件建立根 Goal。外部 AI 提交的分类只是候选排序。
2. 从需要的输出查生产能力、可行转换及边界兼容的已检查 Derivation；分别追查各自输入。Template 实例化后和 Method 分解后都产生待检查候选并保留来源。
3. 组合互相依赖的端口、参数与资源后检查。不能将各路线独立最优项拼接为一个未经验证的计划。
4. 对候选执行值、资源、效果和整体条件检查。cvc5 用于声明的线性整数/有理数和有限枚举片段。片段外保留 unknown。
5. 取得一个可行见证即可回答存在性查询。负结论只覆盖报告固定的快照、权限、材料、规则、深度与片段。

深度以展开后的调用图计算。材料为零层，每个调用取其最深输入路径加一。嵌入已检查推导时使用已记录的内部最长路径计入深度，内部无需重新搜索。

如果具体需求提供推导 D 作为子图，按下列嵌入条件逐项核验：

    need.inputs ⊑ D.boundary.inputs
    D.boundary.outputs ⊑ need.outputs
    D 的全部假设在当前快照下可消解
    D 的全部判断在当前快照下有效

规划搜索可以跳过仍有效的推导内部节点，但必须检查嵌入边界和该项目的根验收。任一边界不合返回 interface_mismatch；证据、用途或假设无效返回 guarantee_shortfall。执行期间发生的版本变化不会追溯修改报告，须使用新快照重新检查。

## 有限完备性与否定见证

在限定签名与预算下建立当前 Goal 的相关生产者闭包。检查记录包含候选集合、可嵌入 Derivation、转换、深度和停止原因。只有当该范围内相关候选及可判定约束均完成检查，且没有未解决分支时，search_state=complete、stop_reason=scope_exhausted。仅此时可报告范围相对的 missing_capability。超时、候选窗口截断、求解器 unknown、权限不明或缺少映射均为 incomplete。

前十条失败而第十一条可通过两步完成时，前十条只支持对这些具体候选的否定。排名、分类和向量都不构成完备性证明。完整结构索引与范围闭包应能找到第十一条；预算不足时报告实际进度与可续查引用。[七动词协议用例](examples/action_cases.json)

## 缺口和下一步

Gap 由未绑定端口或未消解的验收义务派生，不是计划图节点。fulfillment 只取 auto、material、handoff、subgoal。Gap 包含 kind、fulfillment、owner、局部节点、见证引用及 next_action。

| kind | fulfillment | 成立条件与见证 |
|---|---|---|
| missing_capability | auto 或 subgoal | 当前完整范围中无生产者、无可嵌入的 Derivation 边界且无可行 Adapter 链。 |
| missing_material | material 或 handoff | 已有生产者但所需材料缺来源。handoff 必须声明负责者、输入格式与验收条件。 |
| interface_mismatch | auto 或 subgoal | 指定来源和消费端口在对象、角色、单位、范围、协议或格式上冲突。 |
| guarantee_shortfall | subgoal | 可组合路线缺少满足验收所需主张、证据类别、等级或覆盖范围的判断。 |
| budget_shortfall | auto | 搜索或执行预算耗尽；保留未遍历工作。 |
| ambiguity | subgoal | 多个可行绑定存在，但现有事实无法区分。 |
| authority | handoff | 策展或执行所需授权记录缺失。 |
| environment | handoff | 已验证的软件工具或运行环境不可用。 |
| spec_conflict | subgoal | 指定检查片段证明 Goal 的约束冲突，并附冲突子集或反例。 |

如果具体绑定失败但仍有其他候选，这只能报告 candidate-level interface_mismatch。一个端口若找不到生产者，但仍有未搜索分支，则是 unknown，而不是能力缺口。handoff 是材料完成方式，不是新 gap kind。

## 计划图和重规划

计划图只有 Capability invocation 和 subgoal 节点，边表示产物数据依赖。未绑定输入生成 gap。数据依赖图必须是 DAG。物理反馈在仿真 Capability 内声明。设计返工用有终止谓词和迭代上限的控制结构，逐轮记录；不得把一般数据边构成环。

外部 AI 提交 candidate 子图替换一个具体节点。系统校验子图边界、能力与材料，重算连接并验收根 Goal。失效传播沿产物消费者边推进。未受影响节点只有在输入摘要、适用域、工具版本、权限和 Judgment 仍有效时才复用。[图 Schema](schemas/derivation.schema.json) · [运行与恢复](05-runtime-roles-tools.md)
