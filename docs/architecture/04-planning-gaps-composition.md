# 04 Component 组合、规划与 Gap

`check(mode=plan)` 接收 Goal，可同时提供材料引用或项目草案。规划器从所需输出向上游寻找生产者。优先尝试已经发布的组合组件；库中没有合适的整体时，把已选的调用和连线组成项目草案。针对多个目标输出可以组合不同生产者。每个实际选择的调用都固定到 ID、版本、内容摘要和实现。

Method 的 `goal_pattern` 匹配目标端口和检查项。`subgoals[].goal` 保存可提交给规划器的结构化 Goal，方法用于安排搜索顺序和给出可继续的子目标。调用方可通过 `method_refs` 指定当前快照中的规则。判断可执行性时仍要找到实际生产者并检查连线。

普通计划会逐个核对所选实现的公开承诺、目标要求和输入范围。组合中的下游输入可以来自已验收的上游运行见证。缺少适用证据时报告会标出对应调用。调用方可用 `exploratory=true` 试跑这条路线。[组件库治理](10-library-governance.md)

## 规划层次

| level | 问题 | 见证 |
|---|---|---|
| realizable | 当前范围是否存在 Component 组合路线 | 每个输入有材料、边界输入或上游生产者 |
| bindable | 对象、端口、参数、材料和资源是否一致 | typed edges、范围和资源检查 |
| assured | 当前用途的 Claim 是否有足够 Judgment | 证据种类、等级和 scope 满足 Goal |
| executable | 运行环境和材料是否就绪 | 工具、输入和资源预检 |

## Component 组合

1. 检查每个 Component interface 和 contract。
2. 按方向连接 typed edges，在固定语义快照下检查产物表示、对象实例、性质、量种、单位、角色、参考系、范围、协议、几何和环境。标签相似只负责候选召回。
3. 枚举端口连接后，按拓扑顺序验证每个子调用的前置条件。当前规则支持相同检查器及参数的原子断言，命名端口参数随连线重绑定。下游只能使用其输入来源作出的承诺；父组件可以导出实际暴露到父输出上的子契约。组合的 `constraints` 逐项消解，无法推出的断言返回 `guarantee_shortfall`。
4. 数据依赖必须是 DAG。控制反馈放在有明确步数或终止条件的直接执行实现内部。消耗型和独占型输出各自只能绑定一个使用者。
5. 直接连线无法满足端口时，在规划预算内搜索显式转换 Component。每个转换固定版本、摘要及契约，插入计划后成为普通 DAG 节点。缺材料或转换保证不足时保留具体义务；多条含义不同的路线无法区分时报告 ambiguity。
6. 发布和执行都固定 children 及语义依赖的版本与摘要。子引用或词汇上下文变化会使新计划重新检查，历史 Execution 仍固定原解释。

## Gap

Gap 不是图节点，而是未满足的端口或 Claim。

| kind | fulfillment | 条件 |
|---|---|---|
| missing_capability | auto / subgoal | 完整范围内没有生产 Component、适配转换或可用复合 Component |
| missing_material | material / handoff | 有生产者，但缺少项目数据或外部交付物 |
| interface_mismatch | auto / subgoal | 对象、角色、单位、范围、协议或格式冲突 |
| guarantee_shortfall | subgoal | 路线存在，但 Judgment 不满足当前 Goal |
| budget_shortfall | auto | 搜索或执行预算耗尽 |
| ambiguity | subgoal | 多个可行 Component 无法由当前事实区分 |
| environment | handoff | 工具或运行环境不可用 |
| spec_conflict | subgoal | Goal 约束在声明片段内冲突 |

完整范围耗尽后才能报告 missing_capability。搜索预算先耗尽时返回 unknown 和 stop_reason。

自动搜索有时会找到一条可补料的路线，同时发现已有材料接不上某个整机的同名端口。此时报告为 `partial`；`gaps` 给出所选路线的待补材料，`alternative_rejections` 列出被拒绝整机的定义摘要、端口和具体差异。例如温差接到绝对温度端口时，调用方可以选择提供绝对温度，或者继续给另一条路线补料。首报字节预算不足时，可用 `inspect(projection=report)` 按引用查看完整诊断。

## 局部替换

外部 AI 可通过已有报告和调用路径，提交 `replace_subgraph` 更换一个 Component。系统沿该路径生成新的项目组合，保留其余分支的固定引用，并在当前 Goal 下重新检查计划。冻结和执行新计划会生成可单独查看的记录。
