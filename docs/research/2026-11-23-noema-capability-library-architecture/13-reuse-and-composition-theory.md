# 13 复用与组合：从边界检查推导

## 原始构造

一个目标由期望输出、验收义务、约束、已有资料和作用域定义。一个 Capability 描述受契约约束的叶操作。Content 提供可引用资料，Adapter 提供带一致性条件的方向转换。它们是目录中的三种 Entry kind。Goal、Derivation、Template、Method、Package 分别占用目标、账本、泛化视图、方法目录和分发位置。

系统规划一个目标时，可以从输出要求向上追溯生产者，也可以按 Method 建议将目标分成子目标。最终候选图由已绑定 capability 节点及其数据依赖构成。仍未绑定的端口派生 Gap。外部 AI 提交的未检查图只是候选，不能成为库条目或判断。

## Derivation 作为复用单位

Derivation 记录经检查的调用图，其边界表示已满足的输入条件及产物。内部节点固定具体能力版本、材料摘要、参数、假设、判断和快照。Derivation 不等同于工具运行日志：执行事实保存在 Execution record，Derivation 汇总该次检查并声明可以主张的边界与结果。

复用函数满足：

```
embed(D, need) ⇔
  need.inputs ⊑ D.boundary.inputs
  ∧ D.boundary.outputs ⊑ need.outputs
  ∧ assumptions(D) 全部能在目标快照下消解
  ∧ judgments(D) 在目标快照及用途下仍有效
```

若输入边界不兼容，返回 interface_mismatch 并附差异。若判断过期、证据范围不足或用途保证不够，返回 guarantee_shortfall 并列明未满足的义务。若假设仍未消解，嵌入返回 guarantee_shortfall，并附上待解决的条件。不得只因图的结构相似就嵌入。

复用不改变历史判断。当前 Goal 仍为所有重绑定端口、变更材料及其下游验收产生新判断。不能复用的 Derivation 仍可作为检索线索，也可从其能力节点选择局部子图重新检查。

## Template 是泛化视图

一条推导的边界与判断都满足时，相当于证明论中的 cut：用已经检查的子推导替换当前的子目标，无需重新搜索内部节点。

作者可以采用反统一（anti-unification）从多份已检查的图中保留共同结构，将不同的端口、常数或能力引用提取为参数。Template 记录来源实例、边界、可变参数、候选子图、反例、证据和来源。它不是 Capability 的另一个 kind，也不等于实例在所有参数下都成立。

发布前需有至少一条实例推导；side conditions 要么有检查器证明，要么由至少三条不同实例支撑；记录已知反例并由作者签署。存在已知未处置的反例时不得发布。检索投影标记 derived，并低于原生能力排序。实例化 Template 永远生成 Candidate；目标快照下的新端口、假设和验收必须重新检查。

## Method 是搜索规则

Method 将某类 Goal 模式转为子目标或选择启发式。它可以改变检查次序和提出待证子目标，不能替规划器假定目标成立，也不能作为已检查调用子图使用。Method 单独存放，只通过 discover(mode=methods) 查找，不进入能力和资料目录。

## Gap 从未绑定端口直接产生

| 可检查情况 | Gap 及履行方式 |
|---|---|
| 所需端口没有生产 Capability、可嵌入的 Derivation 或适用 Adapter | missing_capability；fulfillment=subgoal |
| 已知生产者需要的本项目输入不可得 | missing_material；fulfillment=material |
| 外部参与者必须提交声明的产物 | missing_material；fulfillment=handoff |
| 可行生产者各有条件，现有事实不足以区分 | ambiguity；等待区分条件 |
| 路线存在但所需用途判断不满足 | guarantee_shortfall；补检查或明确修订 Goal |

这些情况作用于端口而非特殊虚拟节点。规划器可以将 Gap 提交外部 AI，也可以保留它并继续不依赖该输入的分支。

## 与目标驱动规划器的关系

Derivation 能复用有实际边界与判断的既有工作。Template 能帮助快速提议结构相近的候选。Method 能给出可追踪的目标细化。它们都不取代当前 Goal、材料约束及证据验收。没有可嵌入边界、适用模板或可展开方法时，规划器只返回已声明的 Scope 下的缺口或 unknown，不因检索未命中而推断原理上无法完成。
