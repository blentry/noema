# 架构导航与工作约定

[返回项目入口](../../README.md)

本目录采用 arc42 组织目标架构。架构通过一手资料核查、理论分析和逻辑推导定稿；章节内容是目标契约，实现进度只在根 README 维护。

阶段八至十一的目标、完成判据和依赖关系由根 README 维护。各阶段的正式契约见下表。[后续路线](../../README.md#后续路线) · [阶段安排](../../README.md#阶段安排)

## 章节导航

| 章节 | 权威内容 |
|---|---|
| [01 愿景与目标](01-introduction-and-goals.md) | 研究目的、能力目标与目标满足 |
| [02 约束与设计方法](02-constraints.md) | 范围、纯思辨选型及已确认取舍 |
| [03 上下文与范围](03-context-and-scope.md) | 调用方、科研核心与知识进入方式 |
| [04 总体策略](04-solution-strategy.md) | MMT 公共结构与问题范围内的目标操作化、知识组合 |
| [05 Module 与 Interface](05-building-block-view.md) | 四个一级 Module、目标细化和知识组合 Interface |
| [06 研究过程](06-runtime-view.md) | 从问题操作化到组合、评价、修订与回接 |
| [07 本地工作空间](07-deployment-view.md) | 研究核心、MMT JVM 运行时与完整保存 |
| [08 公共语义](08-crosscutting-concepts.md) | 身份、视图、关系规则、条件、判断及目录 |
| [09 架构决策](09-architectural-decisions.md) | 当前决策索引 |
| [10 质量要求](10-quality-requirements.md) | 语义、目标保真、知识组合、依据与论证判据 |
| [11 未决问题](11-risks-and-technical-debt.md) | 目标操作化、问题相关组合的科学责任与工程未知 |
| [12 核心术语](12-glossary.md) | 科研概念的权威定义 |
| [阶段二 Interface 契约](interfaces/stage2-contract.md) | 首批形式片段、方法能力、MMT Worker 协议与研究记录 |
| [阶段四采用契约](interfaces/stage4-contract.md) | 原生发现、有限绑定、新用途评价与恢复 |
| [阶段五自主研究契约](interfaces/stage5-contract.md) | 性质操作化、义务、组合、条件、配方与预算恢复 |
| [阶段六量与证据契约](interfaces/stage6-contract.md) | 原生量模型、精确适配、近似、不确定度和有限观测评价 |
| [阶段七模型修订契约](interfaces/stage7-contract.md) | 义务驱动的方法协作、精确求参、有限残差可行性、同根补充与留出评价 |
| [阶段八研究规划契约](interfaces/stage8-contract.md) | 方法能力驱动的不可变 AND/OR 计划代、结构化解释分支、共享整数约束与独立根接受 |
| [阶段九科学模型与证据契约](interfaces/stage9-contract.md) | NIST Misra1a 非线性模型、参数协方差、有限数据评价、目标约束修订与再次采用 |

## 维护约定

- 根 README 维护设计状态、实现事实、后续路线及下一步；各章节维护对应职责，不另建进度或路线表。
- 同一事实只有一个权威入口，其他文档通过引用关联；第12章统一术语。
- 第5章维护 Interface，第6章核对交互，第8章定义操作含义，第4章说明总体方向。
- 阶段二契约细化首批可实现范围；具体实现状态仍只由根 README 维护。
- 研究资料区分来源事实、项目推论和工程未知；记录来源版本、定理前提与适用范围。
- 决策及设计正文直接描述目标契约；没有运行证据时不声称功能已实现或性能已验证。
- 章节、决策和引用保持完整一致。设计调整后同步更新受影响正文和导航，避免并行的目标定义。
- 理论分析允许比较候选责任、手工推导和反例；不以原型或基准排名作架构选择依据。

## 理论依据

### 2026-11-18 路线复核

- [综合判断：Noema 的主要架构和技术路线是否需要调整](../research/2026-11-18-architecture-route-review.md)
- [公共语义、MMT 与 Lean 证明后端](../research/2026-11-18-semantic-foundations-review.md)
- [阶段八研究规划与任务选择](../research/2026-11-18-research-planning-review.md)
- [科学证据、测量、仿真与设备评价](../research/2026-11-18-scientific-evidence-review.md)
- [Python、SQLite、工作流恢复与 PROV](../research/2026-11-18-engineering-stack-review.md)
- [阶段八规划理论与成熟实践证据](../research/stage8-planning-evidence.md)
- [阶段八首批规划实现验收](../research/stage8-acceptance-2026-11-18.md)

- [公共语义内核的理论推导与选择](../research/semantic-interoperability-reassessment.md)
- [MMT、DOL、OpenMath 及官方实现证据](../research/semantic-foundations-evidence.md)
- [契约、证据与科学角色的一手依据](../research/contracts-and-evidence-semantics.md)
- [目标细化和问题驱动组合的理论依据](../research/problem-scoped-composition-evidence.md)
- [阶段四跨研究采用的方向性复核](../research/stage4-directional-reassessment.md)
- [首批语义基础、方法片段及 Worker 的一手依据](../research/stage2-semantic-foundation-evidence.md)

实际执行记录经[项目入口](../../README.md)访问，不作为架构选型排名。arc42 的信息组织依据为[官方方法](https://arc42.org/method/)与[模板](https://arc42.org/overview/)。

阶段三的来源依据与实际结果分别见[实现依据](../research/stage3-implementation-evidence.md)与[执行记录](../research/stage3-acceptance-2026-11-11.md)，实现进度仍以根 README 为准。

阶段五的方向选择及来源前提见[方向复核](../research/stage5-directional-reassessment.md)。

阶段七的方向取舍、标准／论文依据、有限推导及访问限制见[阶段七方向复核](../research/stage7-directional-reassessment.md)。
