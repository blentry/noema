# 阶段八规划设计：一手理论与成熟实践证据

核查日期：2026-11-18（Asia/Shanghai）。范围是阶段八的规划语义和技术取舍，不是实现规格或验收报告。本文对照 Noema 已确认的义务驱动 AND/OR 依赖图、局部假设、实际结果消费者、逐步执行后重规划及纯本地有界搜索，考察 HTN/HDDL、AND/OR 搜索、partial-order/causal-link planning、SMT/QF-LIA、冲突诊断、执行恢复与 PROV。每一节分别标出**来源事实**和**项目推论**；引用不把领域规划的正确性提升为科学结论的正确性。

## 结论摘要

**建议阶段八采用 HTN 与部分序规划的结构性概念，试验一个以未决义务为入口、可回溯且受预算限制的本地规划器；不应直接把 Noema 改造成经典规划问题，也不应此时引进通用 HTN 引擎、CP-SAT 或完整 PROV 存储。** 当前主要缺口不是缺少通用搜索库，而是任务候选如何说明其前提、消费的实际结果、结果作用域，以及一次方法执行如何影响其后的计划。

这是对现有架构的窄调整：Core 继续是研究状态唯一写入者，方法提出任务和结果，策略只从仍未满足的义务选择机会，MMT 和领域方法继续承担各自语义检查，根目标仍由独立检查器判断。HTN 可帮助表示“某项义务的几种研究分解”；partial-order/causal-link 思想帮助表达“谁产生了哪个结果、哪个消费者在何前提下使用它”；QF-LIA 适合共同求解线性整数参数，但不承担任务图搜索；PROV 是未来交换和归档的可选映射，不是阶段八的调度器或科学判定器。

**最强反方：**领域规划已有成熟、可基准测试的完整求解器；自行实现有限搜索可能重造轮子，也可能漏解。这个反方成立于 Noema 可以忠实、封闭地编码状态、动作、目标及失败语义的场景。HDDL 为初始状态采用闭世界假设，并要求分解所得的原子任务网有可执行的线性化。若另给状态目标，执行后的状态还须满足该目标。[R1] Noema 的未决科学义务、证据范围和根目标接受并不等于这些状态谓词。因此先实现并测量最小契约驱动搜索，再以失败案例证明需要完整规划器，比直接替换架构更有根据。

## 证据矩阵

| 理论／成熟做法 | 原始机制及其直接相关性 | 对 Noema 的适用部分 | 不应照搬的语义／反方 | 设计影响 |
|---|---|---|---|---|
| HTN/HDDL | HDDL 将任务网表示为有身份的任务实例、严格部分序、名称映射及变量约束；分解方法以子任务网替代复合任务并传递先后约束；解要求分解所得的原子任务网有可执行线性化，并满足给定的状态目标（若有）。[R1] | 任务实例身份、AND 子任务、OR 分解方法、共享变量绑定、局部前提和有界方法搜索，均直接对应阶段八目标。GTPyhop 的实际代码按注册方法尝试分解，后续失败时回溯到其他方法。[R2] | HDDL 的 planning problem 把初始状态写成 ground 正文字并采用 closed-world assumption；其 primitive action 有状态转移，solution 是到达编码 goal 的可执行计划。Noema 的“证据未建立”不是“谓词为假”，方法结束也不等于根目标满足。[R1] 完整 HTN 求解器还要求预先建模任务/动作/分解知识，可能将 Noema 未知的研究结构固化成作者流程。[R1][R2] | 借用任务身份、AND/OR、绑定与分解的语义；暂不采用 HDDL/PDDL 全语言或通用外部规划器。用 Noema 自己的义务和判断状态作为领域语义。 |
| AND/OR 搜索与目标细化 | KAOS 形式化目标细化区分共同满足的 AND 细化与任选一个的 OR 细化，并对操作化提出完整、一致、最小的正确性义务。[R3] Aesop 的证明搜索把规则应用和所生子目标组织为 AND/OR 搜索树；同一 metavariable 的绑定可跨子目标共享。[R4] | 能清楚区分“完成所有必要子义务”和“尝试一个可行方法分解”；共享未知量须在同一候选上下文中约束，不能由每个子任务各自挑一个互不兼容的值。 | KAOS/Aesop 的性质是在软件目标模型或形式证明目标中定义的。Noema 的科学支持、经验材料和目标解释并非都能化为逻辑蕴涵。Aesop 的概率启发排序是证明搜索策略，不是候选科学可信度或跨目标效用分数。[R3][R4] | AND/OR 是计划结构，不是结果可信度结构。每个分解须关联原义务；若不同候选没有已授权比较准则，保留备选，不将搜索先后当作优劣。 |
| Partial-order 与 causal links | McAllester/Rosenblitt 将 causal link 定义为 producer step、命题及 consumer step 的三元组；对会威胁该命题的步骤增加安全排序约束，并指出 causal links 本身未必包含所有必要顺序。[R5] HDDL 任务网同样使用任务实例间严格部分序。[R1] PROV-DM 的 Usage 给出发生过的使用，Generation 给出新实体产出完成的事件。[R11] | 规划依赖应记录消费者实际需要哪个结果及其角色/前提，而不只记“任务 A 早于任务 B”。互不依赖的就绪工作可延后决定顺序；共享结果可被多个子义务消费。 | 传统 causal link 是动作改变世界状态中的命题，威胁由 add/delete effects 定义；Noema 的方法判断具有对象、假设、证据和支持范围，不是可任意覆写的状态谓词。PROV-DM 允许 Usage 省略实体标识。要按版本找到受影响的消费者，Noema 的实际使用记录须指向具体结果。[R5][R11] | 在 Noema 中区分计划顺序、数据/结果消费和论证支持三种边。新结果被反例或范围限制时，只重开依赖该结果/假设的消费者和派生分支；不全局清除历史。 |
| SMT／QF-LIA | SMT-LIB 2.7 的 `QF_LIA` 限于无量词线性整数公式，允许自由整数常量和具体整数系数，如 `(* 3 p)`，排除两个未知量的乘积。cvc5 1.4.2 可查询当前模型中的参数值，并用三值结果报告可满足性。[R6][R7] OR-Tools CP-SAT 将 `UNKNOWN`、`FEASIBLE`、`INFEASIBLE`、`OPTIMAL` 分开，其中搜索受限且尚未判明时返回 `UNKNOWN`，纯可行性问题找到解也可返回 `OPTIMAL`。[R8] | Noema 可用现有 cvc5/QF-LIA 联合约束多个共享整数参数，并以另一个查询检查解唯一性；求解结果只约束该查询内绑定。 | QF-LIA 不是任务规划语言，不能表达任意研究依赖、开放世界证据语义、目标解释、外部材料用途或领域方法的科学前提。`unsat` 只对精确编码的查询、符号解释和假设成立；不蕴含现实目标不可能。`unknown`/超时不等于无解。[R6][R7][R8] | 继续使用现有 cvc5 适配器处理线性整数约束，不新增求解器依赖。若多解，保留欠定候选；若需唯一参数，显式做反例查询排除另一解。任何冲突诊断必须保存查询和假设范围。 |
| 冲突诊断 | OR-Tools 官方文档示例用 assumptions 激活约束，在不可行时返回 sufficient assumptions；文档明确其不保证 minimal，而且假设机制要求单 worker。搜索限额可导致 `UNKNOWN`。[R8] cvc5 1.4.2 的 `getUnsatCore()` 要求启用 `produce-unsat-cores`。核可包含未命名断言，以及本次检查的部分假设。只取失败假设有单独的接口和选项。[R7] | 可将不相容解释成“在当前编码的这些局部条件下，本分支不可行”，并把诊断引用回相应假设，帮助生成后续研究任务。阶段八可在现有 cvc5 依赖上实现诊断。[R7] | 一个充分冲突子集不等于唯一/最小根因，更不能诊断真实设备故障；冲突核只说明本次编码查询内哪些断言共同不相容。搜索限额或 `unknown` 不能生成不可行结论。[R7][R8] | 阶段八可以在局部诊断需要时保存 cvc5 query/core 与假设引用；不承诺最小冲突解释，不让冲突核自行关闭科学主张，也不新增 OR-Tools 依赖。 |
| 执行后重规划与恢复 | GTPyhop 1.1 参考实现中，`_refine_task_and_continue` 在一种方法分解的后续搜索失败时尝试下一方法；`run_lazy_lookahead` 先计划、逐个执行 command，失败后回到外层重规划，并限制 `max_tries`。[R2] AiiDA 的 `WorkChain` 则在步骤间保存上下文，支持 daemon 重启后恢复长流程；这是具持久化执行语义的成熟科研工作流实现。[R9] | 让 Core 每次只执行一个已就绪的本地方法、完整提交结果，再根据新事实/反例生成下一代计划，直接复用 Noema 当前 `advance`/`run` 和 SQLite 研究状态责任。失败、反例、未知和预算停止均要成为不同记录，而非一个布尔值。 | GTPyhop 的函数返回状态不是持久化事务或研究依据档案；它的 lazy lookahead 在多步计划中执行命令，外部副作用发生后的精确恢复是另一个问题。[R2] AiiDA 解决长作业、daemon 和可恢复工作流，带来额外服务/存储/部署复杂度；阶段八纯本地有界方法还没有此需求。[R9][R10] | 保留一步一提交；计划代不可变，结果纳入后新代重规划。阶段八不执行外部设备/远程作业，不接 AiiDA daemon；失败后在相同研究记录中从已提交状态恢复。 |
| PROV 与研究依据追溯 | W3C PROV-DM 以 Entity、Activity、Usage、Generation、Derivation 及 Revision 表示内容与活动之间的来源关系；PROV-O 为这些概念提供 OWL ontology 映射。[R11][R12] AiiDA 展示了成熟计算工作流如何同时维护 logical provenance 与 data provenance，并以 process/link 类型支撑过程恢复和查询。[R9] | 阶段八必须持久保存任务为何被提出、实际消费了哪些确切结果、方法/规则版本、局部假设、输出及其消费者；这是目标的研究依据可追溯要求。现有研究状态和贡献记录可继续作为权威数据。 | PROV 说明“由什么活动使用/生成/派生”，不规定义务覆盖、方法可适用、根目标已满足、数据独立或科学结论为真。PROV-DM/PROV-O 也不提供调度、搜索、SQLite 事务或跨文件恢复策略。[R11][R12] AiiDA 全栈对阶段八不是低成本通用依赖。[R9][R10] | 阶段八需要 Noema 内部的强类型结果依赖/消费者关系，不需要全面实现 PROV。未来需第三方交换时，再从现有研究记录单向导出 PROV/RO-Crate。 |

## 对 Noema 现状的判断

**来源事实。** 现有架构将 Core 定为共同状态唯一写入者，策略选择研究机会，方法负责候选构造与判断，MMT 负责公共符号结构；方法结果经过 Core 校验后才发布。[本地架构第 5 章](../architecture/05-building-block-view.md) `advance` 执行一次推进，`run` 在总预算内重复推进；阶段七已有各自任务选择和领域方法协调，Core 独立做根接受检查。[`orchestration.py`](../../src/kernal/orchestration.py) · [`routes.py`](../../src/kernal/routes.py) · [`research_tasks.py`](../../src/kernal/research_tasks.py) 当前阶段七契约区分任务结果与根目标接受，并要求材料用途和实际输入可回读。[阶段七契约](../architecture/interfaces/stage7-contract.md)

**项目推论。** 阶段八不是要把现有协调器全换成规划库，而要改变“候选任务从哪里来”的共同机制：从开放义务逆向查询可处理能力和必需输入，形成若干带作用域的分解候选；前置结果到齐后才将任务标为就绪。每项方法结果要区分“计划预计消费”与“本次实际消费”，后者以具体版本引用记录。没有证据的义务继续开放；局部假设留在分支上下文，不能变成全局事实。结果发生变化后生成新计划代，旧代和失败记录仍可解释。

这个结论同时受两个理论边界约束：KAOS 的完整性/一致性/最小性是形式操作化的正确性标准，不应声称对全部科学判断已证明；HDDL 的可执行解是相对已定义任务域和状态目标的，不自动证明 Noema 的目标解释、支持范围或证据类别。因此，搜索器只负责提出“在声明的有限方法/分解空间里下一步怎么做”，根检查器才判断结果是否按原目标被支持。

## 关键决策与最强反方

| 决策 | 理论／标准依据 | 最强反方与代价 | 当前决策及其可推翻条件 |
|---|---|---|---|
| 采用义务驱动 AND/OR 分解 | HDDL 定义 1、5 赋予重复出现的任务不同身份，分解时保留外部先后约束。Aesop 的一条规则须解完全部子目标，一个目标可任选一条成功规则。KAOS 定义 3 另给出目标操作化的正确性条件。[R1][R3][R4] | 为何不直接使用成熟 HTN planner？自研搜索会有性能和完备性风险。 | 先实现 Noema 受限契约语义，不迁入完整 PDDL/HDDL。若冻结方法集合下，合法组合因任务结构表达能力不足而持续漏失，或有限实例无法在既定预算内处理，重新比较 PANDA/SHOP2 等成熟 HTN 引擎及其语义映射成本。 |
| 使用“结果消费者”边而不只用任务先后 | AAAI 论文的三元组以命题连接提供步骤与需要该命题的步骤。PROV-DM §5.1.4 记录活动对实体的一次实际使用，§5.7.2.3 可标注该实体在使用中承担的角色。[R5][R11] | 多种边会使图和状态迁移更复杂，任何方法错误声明消费者也会污染影响分析。 | 分离计划序、实际使用和论证支持三种关系；以实际输入核对消费者声明。若代表用例没有共享结果或局部反例，则阶段八先保存可审计的引用而不实现复杂的通用威胁分析。 |
| 同一候选保留局部假设与备选路线 | GTPyhop 在后续分解失败时回到当前任务的下一种方法。Aesop 的共享变量示例中，第一子目标选用不同证明会给第二子目标留下不同约束。[R2][R4] | 局部状态会出现组合爆炸、重复任务和相互矛盾假设；全局一致性引擎可能更简洁。 | 只维护有限候选分支；错误/反例只影响依赖该条件的分支。暂不做全局 truth-maintenance。若同一条新证据不能局部定位影响，或分支规模超过真实预算，再设计增量 SAT/依赖追踪。 |
| 让 cvc5 解决联合 QF-LIA 参数，不让它做 planner | SMT-LIB 限定可提交的线性整数公式。cvc5 的 `checkSat()` 检查当前断言，`getValue()` 读当前模型。对同组约束另加“至少一个参数不同”再查，第二次为 `unsat` 才排除了另一组参数值。[R6][R7] | 一个统一 SMT 编码可能同时求解分解选择、约束与参数，减少规划器实现。 | 仅用 SMT 处理明确属于 QF-LIA 的约束；布尔选择变量可在小问题中探索，但不把整个研究/证据状态压成 Boolean。若真实阶段八实例显示纯任务搜索被共享线性约束大量剪枝且可忠实编码，才做测量型集成原型。 |
| 将冲突诊断限定在一次不可满足的查询内 | cvc5 的核可含断言和假设。CP-SAT 用激活约束的假设文字给出足以导致不可行的子集，文档明确该集合可能还能缩小。[R7][R8] | 充分冲突集可能有多个，单凭其中一个就撤销某个前提会误伤其他分支。 | 保存原断言、当次假设和返回的核，让消费者能复查冲突。若必须判断某一前提是否必要，再对删去该前提的查询单独求解。 |
| 采用纯本地、有界、逐步重规划 | GTPyhop 的失败后重规划与显式次数界；OR-Tools 对预算未知和被证明不可行的区分；AiiDA 展示了长流程恢复所需的更重基础设施。[R2][R8][R9] | 全局规划可在执行前避免耗费资源的坏分支；逐步重规划可能贪心并重复工作。 | 阶段八仅调用已注册本地方法，每步提交后重规划，沿用 run 预算并保留计划代。若方法含不可逆副作用或长时间外部等待，先建动作授权、幂等键和执行检查点，再引入专门执行器；这不属于当前阶段。 |
| PROV 不作为阶段八内部格式 | PROV-DM 定义使用和派生，PROV-O 给出同一模型的 OWL 表示。独立的 AiiDA 实现用 input/create 链追溯计算数据，用 call/return 等链解释工作流的调用和返回。[R11][R12][R9][R10] | 早采用标准可提升互操作、避免自定义字段和未来迁移。 | 内部先精确表达 Noema 的义务、假设、判断和目标关系，后续可导出 PROV/RO-Crate。[R11][R13] 若阶段八立刻需要与独立科研平台互换研究包，或出现第三方审计要求，再将导出/校验作为明确定义的交付项，而不是把 PROV 当成根判断规则。 |

## 应进入阶段八验收的反例

以下是从上述边界推出的研究建议，不是已运行的测试结果；参数实例可复用既有规划研究案例，但本文独立归纳验收性质。

1. **联合参数与欠定性：**同时输入 `p+q=7` 和 `p−q=1`，两个必要子任务共用同一参数结果；确认联合解可被消费者引用。撤掉第二式后必须保留多解/欠定，不得把求解器返回的第一个模型称为唯一解。
2. **AND 与 OR 分辨：**至少一个分解要求全部子义务成立；另有两个可以替代的分解。一个路线的局部反例不能把另一个路线或根目标判为全局不可能。
3. **依赖与作用域：**两条路线在不同假设下产生同名变量/同类型结果；系统不得仅按名称跨对象、来源或分支复用。给消费者输入实际不同的来源版本，必须触发重新评价。
4. **失败状态：**分别制造方法反例、方法不适用、求解器 `unknown`/timeout、预算耗尽、没有候选和有限搜索空间中证明不可行。`unknown`、没有找到方法与“在声明的有限编码空间已证明无解”不可合并。
5. **逐步恢复：**在一个本地方法提交后中断，再打开研究继续；不得重复已提交贡献或丢失实际消费者引用。保存失败时不能留下已显示成功但结果引用不全的计划代。
6. **独立根接受：**使所有子任务都“完成”，但缺少根要求的指定证据类别或目标解释对应；根必须仍开放。反向也测一个已满足存在性根的合格见证，即使其他备选分支尚未展开。
7. **新增方法扩展：**只注册符合通用契约的新本地方法，应能被义务查询提出并验证，不需在 Core 中加方法身份专用分支；不兼容的前提/输入应被拒绝或保留为缺口。

报告中所有“成功”都应指可观察的研究计划行为，不是搜索完整性保证。验收需分别记录：规划理由、绑定的实际输入、已消费的结果、分支假设、局部失败影响和剩余预算；并另行记录根状态、原目标复核和接受引用。

## 一手来源与本轮核读记录

2026-11-18（Asia/Shanghai）以 `curl --fail -sSL` 请求原文。arXiv v1 摘要及完整 PDF、AAAI causal-link 论文 PDF、SMT-LIB 逻辑总表及站内定义文件、cvc5 1.4.2 Solver 与 Result 页面、W3C 两份固定版 Recommendation 均取得 HTTP 200 并核对正文。下列定位对应实际读取的版本。同一论文的两个发布入口、同一规范的不同表示各计为一组来源。

- **[R1] Daniel Höller 等，HDDL。** arXiv v1 于 2019-11-13 提交，题为 *HDDL – A Language to Describe Hierarchical Planning Problems*。§2 定义 1 用实例 ID 区分同名任务，定义 3 规定初态的闭世界解释，定义 4–6 给出可执行线性化、复合任务替换和解的条件。§3 图 1 给出运输任务的多种分解。v1 PDF 为 351,114 字节，SHA-256 `afb689aa130f57c241b243bf5ca4566a3769da195ca85c607c74ea89c78da5a4`。AAAI 2020 正式版题为 *HDDL: An Extension to PDDL for Expressing Hierarchical Planning Problems*，页码 9883–9891。[arXiv 摘要](https://arxiv.org/abs/1911.05499v1) · [v1 PDF](https://arxiv.org/pdf/1911.05499v1) · [AAAI 出版记录](https://ojs.aaai.org/index.php/AAAI/article/view/6542)
- **[R2] Dana Nau，GTPyhop 1.1。** `_refine_task_and_continue` 对每种适用方法递归搜索其子任务与剩余任务，失败后继续尝试。执行层 `run_lazy_lookahead` 在 command 失败时退出内层循环，下次从当前状态调用 `find_plan`。`max_tries` 限制外层循环次数。实取的 `main` 文件与固定提交中的文件逐字节相同，SHA-256 `13f68999e07bd6dc3d327e44c1fa317ff480e0f9d522acf3a5c21aa03a7401ff`。[固定提交源码](https://github.com/dananau/GTPyhop/blob/1ca7773963443476d0e83d03f10efab325327565/gtpyhop.py)
- **[R3] Emmanuel Letier、Axel van Lamsweerde，*Deriving Operational Software Specifications from System Goals*，FSE 2002。** 引言说明 AND/OR 目标细化。§3 定义 3 给出操作化的三个条件，其中 completeness 要求操作条件蕴涵目标，minimality 要求反向蕴涵。这些条件针对论文的形式目标和操作模型。[作者 PDF](https://www.info.ucl.ac.be/~avl/files/FSE02.pdf)
- **[R4] Leanprover Community，Aesop。** 固定提交 README 的 “Search Tree” 定义规则应用的 AND 和目标的 OR。“Handling Metavariables” 用 `n < ?m` 与 `?m < k` 展示第一子目标的绑定如何改变第二个，以及复制关联目标的搜索代价。[Search Tree](https://github.com/leanprover-community/aesop/blob/7d11bfa88558f8d3d90afdf6bd877ed70001498d/README.md#search-tree) · [Handling Metavariables](https://github.com/leanprover-community/aesop/blob/7d11bfa88558f8d3d90afdf6bd877ed70001498d/README.md#handling-metavariables)
- **[R5] David McAllester、David Rosenblitt，*Systematic Nonlinear Planning*，AAAI-91，pp. 634–639。** p. 636 定义三元组 ⟨s, P, w⟩，其中 s 添加命题 P，w 需要 P。文中将另一添加或删除 P 的步骤 v 都视为威胁。安全排序要求 v 在 s 之前或 w 之后。图 1 说明仅取 causal links 会漏掉必要的顺序。PDF 为 1,094,448 字节，SHA-256 `b452fa7f62ec73a81a79077b23c33c8117bba34b64276f129a75244e02ade5b7`。[AAAI 论文 PDF](https://cdn.aaai.org/AAAI/1991/AAAI91-099.pdf)
- **[R6] SMT-LIB，`QF_LIA`。** 官网逻辑总表的 `:theories`、`:language` 和 `:extensions` 及其链接的原始文件均标明 2.7（2024-07-21）。无量词闭公式可用自由常量扩展 Ints 签名，乘法扩展允许具体整数系数乘自由常量。官方 GitHub 仓库本轮返回的同名 `main` 文件自标 2.6（2017-11-24）。本文的 2.7 结论取自官网。[逻辑总表的 QF_LIA 条目](https://smt-lib.org/logics-all.shtml#QF_LIA) · [官网原始定义](https://smt-lib.org/Logics/QF_LIA.smt2) · [官方仓库同名文件](https://raw.githubusercontent.com/SMT-LIB/SMT-LIB-2/main/Logics/QF_LIA.smt2)
- **[R7] cvc5 1.4.2，Python 基础 API。** `checkSatAssuming` 为本次检查加入假设。`getValue` 给出当前模型的项值。`Result` 区分 sat、unsat、unknown，并提供 `getUnknownExplanation`。取得不可满足核需启用 `produce-unsat-cores`，API 对具名和未具名断言一并处理，核也可含本次检查的部分假设。只取失败假设的 `getUnsatAssumptions` 要求 `produce-unsat-assumptions`。项目固定依赖为 `cvc5==1.4.2`。[Solver](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html#cvc5.Solver.checkSatAssuming) · [getUnsatCore](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html#cvc5.Solver.getUnsatCore) · [getUnsatAssumptions](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html#cvc5.Solver.getUnsatAssumptions) · [Result](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/result.html) · [项目依赖](../../pyproject.toml)
- **[R8] Google OR-Tools，CP-SAT Troubleshooting。** “Solve status” 区分受限停止、可行与已证不可行。“Using assumptions to explain infeasibility” 及其内嵌 Python 示例通过 enforcement literals 标识约束，示例在不可行时读取充分假设集。文档要求单 worker，并指出返回集未必极小。实取的 `stable` 文件与固定提交中的文件逐字节相同，SHA-256 `0bc290506494cbbb7f14968b861e0e7c7190de368d39836f0b70b7cc47da1a5d`。[固定提交文档及示例](https://github.com/google/or-tools/blob/100f66e6242ab8bf8d32feb8f3bf086db66ae2b5/ortools/sat/docs/troubleshooting.md)
- **[R9] Sebastiaan P. Huber 等，*AiiDA 1.0, a scalable computational infrastructure for automated reproducible workflows and data provenance*，Scientific Data 7, 300 (2020)。** “Interruptible workflows: work chains” 说明引擎在步骤间将状态存入数据库，重启后从最后持久化步骤继续。“Link types” 与 “Logical and data provenance” 分别给出带类型的输入、创建、返回和调用关系，以及它们能回答的追溯问题。[论文全文](https://www.nature.com/articles/s41597-020-00638-4)
- **[R10] AiiDA 官方文档。** WorkChain 示例将计算交给 calculation 节点，Context 存储步骤间的状态。溯源文档以 input/create 表示计算数据的来源，以 input/return/call 表示工作流逻辑。此处与 [R9] 属于同一实现。[Work chains](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/workflows/concepts.html#work-chains) · [Context](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/workflows/usage.html#context) · [Data provenance and logical provenance](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/provenance/concepts.html#data-provenance-and-logical-provenance)
- **[R11] W3C PROV-DM，2013-04-30 Recommendation。** §5.1.3–4 定义产出完成和开始使用。Usage 的活动标识必填，实体标识可省略。Noema 若要定位应重开的消费者，就需要在自己的记录中要求具体结果版本。§5.2.1 的派生可显式关联活动、产出与使用事件。§5.7.2.3 的角色说明实体在该次使用中承担的功能。[Usage](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-Usage) · [Derivation](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-Derivation) · [prov:role](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-attribute-role)
- **[R12] W3C PROV-O，2013-04-30 Recommendation。** `prov:used` 从活动指向所用实体。`prov:qualifiedUsage` 从活动指向一次 Usage，可在这次使用上附加时间和角色。这是 [R11] 的 OWL 表示。关于工作流怎样实际保存关系的独立对照见 [R9]。[used](https://www.w3.org/TR/2013/REC-prov-o-20130430/#used) · [qualifiedUsage](https://www.w3.org/TR/2013/REC-prov-o-20130430/#qualifiedUsage)
- **[R13] RO-Crate Metadata Specification 1.1，2023-04-26。** “Detailing provenance of entities” 用 `CreateAction` 记录软件、输入文件与生成文件，分别使用 `instrument`、`object` 和 `result`。该例为将来导出研究包提供字段对照。[1.1 规范](https://www.researchobject.org/ro-crate/specification/1.1/index.html) · [Provenance of entities](https://www.researchobject.org/ro-crate/specification/1.1/provenance.html)
- **Noema 本地对照资料。** [阶段二语义证据](stage2-semantic-foundation-evidence.md)、[阶段五方向复核](stage5-directional-reassessment.md)、[阶段七契约](../architecture/interfaces/stage7-contract.md)、[第 5 章 building block](../architecture/05-building-block-view.md)。这些用于确认项目已有约束，不代替上述论文、标准或官方实现。

## 阶段八首批实现的回接

2026-11-18 后续实现采用上表的窄结论：以 Noema 本地计划对象表达任务、AND/OR 组及共同根目标，以现有 cvc5 QF-LIA 处理显式参数事实；不接入外部 HTN/PDDL 服务、CP-SAT 或 PROV 数据库。关键实现位置是 [planning.py](../../src/kernal/planning.py)、[方法契约](../../src/kernal/methods.py)、[自治输入](../../src/kernal/autonomous_input.py)、[联合参数操作化](../../src/kernal/autonomous_semantics.py)、[研究选择](../../src/kernal/routes.py) 和[根接受](../../src/kernal/autonomous_method.py)。每代计划连同输入状态、注册表摘要和父代引用写进 Core 的现有不可变对象发布。

阶段八测试使用冻结的 MMT 事实 p+q=7、p−q=1。cvc5 返回模型 (4,3)，阻断该模型后的查询为 unsat。移除第二条约束后，默认唯一性要求使根保持开放。显式请求存在性见证允许采用经过回代检查的参数。

结构化解释新增一个稳定 ID 列表和可选的调用方选择。未选时逐分支保存目标解释；根接受检查每个有效解释，必须均有经最终源码检查的候选。该语义的直接依据是目标细化中的 AND/OR 区别（[R3][R4]），但将“多个未消歧解释均须满足”用作根接受规则，是 Noema 的项目定义，不是 KAOS、Aesop 或 HDDL 的既定通则。

共享结果消费、局部配方修复、准则取舍与留出反馈的实际研究记录见[阶段八验收](stage8-acceptance-2026-11-18.md)。
