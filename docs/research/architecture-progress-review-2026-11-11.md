# 愿景与实现衔接：源码核查记录

核查日期：2026-11-11（Asia/Shanghai）。本文记录此次架构梳理所依赖的本地一手证据和推论，不维护另一份项目进度表。当前状态、阶段安排及下一步的权威入口仍为[根 README](../../README.md)，目标职责以[第5章](../architecture/05-building-block-view.md)为准。

核查方法：阅读公开 CLI、Python 研究核心与原生方法、Scala/MMT Worker、对应测试，以及已有阶段三原始报告。下文区分源码事实、既有执行事实和后续建议；静态阅读不能替代实际执行或独立证明器验证。本文撰写者未另行执行完整测试，完整回归的本次运行情况由主审查汇总。

## 1. 实际调用链与责任

公开入口为 `setup / submit / advance / inspect`。CLI 只装配 `NativeResearchMethod`，拒绝旧 `formal_input / root_input / declarations / condition_claims` 数学输入；`inspect` 使用只读核心。[cli.py](../../src/kernal/cli.py) 第36—65行。因此，旧 Python 方法模块和原生 CLI 能力必须分别解释，不能把全部测试模块提供的内部能力视为公开产品能力。

`submit` 遇到 MMT query 时先冻结源内容，再进入统一保存过程。`prepare_submission` 保存原始目标、问题世界、GoalCandidate、CompositionCandidate、HypothesisContext，原始 MMT 文件与 manifest 按完整字节的 Base64 和 SHA-256 保存。作者 archive 的源文件列表仍须显式提供；当前不会从用户的目标自动找出所有依赖。[state.py](../../src/kernal/state.py) 第560—567行；[native_input.py](../../src/kernal/native_input.py) 第16—82、85—166、168—230行。

`advance` 由 `FirstApplicableStrategy` 遍历开放问题，只对已有方法输入且能力匹配的请求选择首个可用方法；相同输入、方法版本和预算的重复尝试通过 attempt key 去重。每次调用最多执行一个方法步骤。无 query 的目标可以保存，但当前没有将它操作化的方法，会返回 `goal_operationalization` 类缺项。[orchestration.py](../../src/kernal/orchestration.py) 第14—48、164—246行；[test_native_research.py](../../tests/test_native_research.py) 第270—281行。这是一套可恢复的推进协议，尚不是通用自主规划器。

原生方法从冻结字节恢复临时 archive，为本次推进创建新 JVM Worker，并核对 Worker 实际读取的路径及摘要。Python 侧执行 cvc5/SymPy 方法，Scala 侧使用 MMT Controller 负责解析、结构/类型判断、定义展开和受限翻译。[native_method.py](../../src/kernal/native_method.py) 第118—174行；[WorkerMain.scala](../../src/kernal/worker/src/main/scala/noema/WorkerMain.scala) 第30—102、106—205行。Controller 的外部 retrieve 被明确禁用，缺失依赖不会通过用户目录或网络补载。

成果和依据最终仍由 ResearchCore 统一纳入：SQLite 事务、单写者锁、材料暂存和孤立材料清理在核心实现，MMT 不独立更新研究状态。旧 SQLite v1/v2 被拒绝，读记录不运行方法。[state.py](../../src/kernal/state.py) 第85—217、569—594、1047—1055行。现有职责划分与目标架构的四个一级 Module 相容，但实际实现尚未覆盖 I-Knowledge 的全部目标操作。

## 2. 已有闭环究竟证明了什么

**函数构造/检查闭环。** 方法检查实际输入域非空，调用合成或展开指定函数，生成 Python，反解析最终 Python AST，核对它与 MMT Lambda 的 α 等价，再以最终源码建立反例查询。得到 `unsat` 是声明片段内的方法支持，不产生 MMT 算术 proof。目标还须通过覆盖、一致、不加码义务；显式 `formal_target / formal_domain` 不匹配、附加要求或仅接受 formal proof 时，根目标继续开放。[native_method.py](../../src/kernal/native_method.py) 第202—238、357—430、477—524、567—589行；[test_native_research.py](../../tests/test_native_research.py) 第174—183、215—245行。

**四步研究组织。** 原生组织方法从调用方已经给出的函数、源前后条件、方程及参数位置，生成函数检查和方程求解两个子问题与 continuation；随后分别处理两个子问题，再回到同一根问题。回接会核对精确子结果及判断，要求方程唯一整数解，检查通用函数与原定义一致、目标域满足源前提，并重新检查最终产物。[native_organization.py](../../src/kernal/native_organization.py) 第10—145行；[native_method.py](../../src/kernal/native_method.py) 第242—356行。组织路线是当前支持的明确模式，尚不是自动发现任意研究分解或映射。

**同候选分批补证。** `condition_checks` 由调用方在后续 advance 显式指定。系统读取前次候选和条件支持，验证条件确属该候选，累计证据并保持原候选引用；未完成条件仍然开放。[orchestration.py](../../src/kernal/orchestration.py) 第131—154、207—212行；[native_method.py](../../src/kernal/native_method.py) 第105—109、432—467、550—604行；[test_native_research.py](../../tests/test_native_research.py) 第73—90行。此闭环没有实现自主选择所有补证机会。

**原始执行记录。** 本次直接读取了 `.kernal/stage3-acceptance-2026-11-11-complete/report.json`：执行时间 `2026-11-11T03:22:56.882426+00:00`；Python 3.12.3、cvc5 1.4.2、SymPy 1.14.0。函数构造、方程求解分别一次推进，组织四次推进，条件恒等函数三次推进，四条路径最后均无开放问题，原报告声明旧数据库字节未改动。测试/报告形成方式见 [run_stage3_acceptance.py](../../scripts/run_stage3_acceptance.py) 第43—115行。这里只核对已有报告，没有将报告读取描述成一次新的工具重跑。

已有[阶段三验收记录](stage3-acceptance-2026-11-11.md) 声明完整回归175项通过，并区分实际 Worker/solver 正例与 unknown、timeout、事务失败等故障注入。相关测试直接要求真实 runtime，不作静默跳过。[test_native_research.py](../../tests/test_native_research.py) 第21—24行。测试支持这些路径的实现行为，不说明自然语言目标、跨研究自动发现或任意数学片段已经可用。

## 3. 跨研究采用的已有基础与实际缺口

已有共享基础是同一工作区中可精确引用的对象、来源判断、冻结内容和新研究上下文。`initial_refs` 可以将可共享对象纳入新研究；这不复制来源研究的完成状态。[state.py](../../src/kernal/state.py) 第686—704行。[test_joint_methods.py](../../tests/test_joint_methods.py) 第342—376行专门检查显式引用复用：新研究仍开放，transfer 调用次数为零。该测试证明对象复用语义，没有证明自动采用链路。

`transfer.py` 的 `IntegerFunctionInstantiationMethod` 接受显式的旧 `int_function_instantiation_v1` 输入、参数映射、分解、子结果和判断，做参数特化。公开 CLI 未装配它。原生组织中的特化则由 `NativeResearchMethod` 内部完成。[transfer.py](../../src/kernal/transfer.py) 第15—20、58—140行；[cli.py](../../src/kernal/cli.py) 第59行。两者都不能作为“系统已经会从历史研究自动寻找并采用成果”的证据。

当前 `qmt.query` 只在显式加载的单个 theory 上检索声明、完全相同的类型项或显式依赖，返回候选与截断标记；它不评价新用途是否成立。Python 原生研究主流程尚未调用该端点。[SemanticOperations.scala](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala) 第111—135行；[test_mmt_worker.py](../../tests/test_mmt_worker.py) 第150—166行。setup 创建作者知识 archive manifest，但创建目录不等于已实现研究成果目录、自动检索或成果登记。[mmt_runtime.py](../../src/kernal/mmt_runtime.py) 第192—211、378行。

由上述源码事实推得：阶段四缺的主要是把“已保存、可引用的研究成果”变为“能针对新目标主动发现、匹配、检查并回接的候选”。最低限度需要解决：

1. 从已保存成果和作者知识建立可重建的候选目录，保留精确对象引用、MMT身份、输入闭包、适用条件及依据范围。目录只给候选，不给科学判断。
2. 从当前已支持的结构化目标产生资源查询，找到候选函数/知识片段；没有命中或超出能力时留下明确缺项。
3. 在既定整数片段内形成有限的签名匹配、参数绑定和采用关系，避免让调用方写全资源引用及步骤。
4. 对新上下文重建适用性和目标义务；来源研究成功、类型相同或名称相近均不足以支持新用途。
5. 将采用关系、原对象引用、新判断和完整依据纳入当前研究；条件未清时保留开放问题，支持后续推进。

以上是本次核查提出的实施分解，不替代阶段四正式契约。最小可检验场景是：研究 A 已保存一个参数化整数函数及其契约；研究 B 只提交支持范围内的新目标/问题世界，系统自行找到 A 的成果、形成绑定、核对源前提并检查新产物，保留 A 的身份及 B 的独立判断。至少同时覆盖不适用候选、无匹配、条件未决、同名不同 URI、作者内容修改以及重启继续，才能说明跨研究采用闭环成立。

## 4. 大局判断与文档中的时间性措辞

工程已从研究状态原型推进到“MMT 原生公共结构 + 受限专业方法 + 完整保存”的可运行骨架。距离愿景的主要差距在于系统主动承担知识选取、适用判断、组合与路线组织，而不在于再换一套公共语义框架。这个判断来自上述调用链与目标 [I-Knowledge/I-Strategy](../architecture/05-building-block-view.md) 的差距；不是性能排名，也不是重做已完成选型。

后续更宽目标操作化、多路线与多段组合、映射发现、量/单位、近似和经验模型，需要各自说明成立条件及依据语义。阶段四可以先在现有 LF/Int/Bool 片段内闭合采用链路；没有证据表明扩展新 foundation、复杂版本发布或全库自动重算是其前置条件。单人本地约束见[第2章](../architecture/02-constraints.md)。

文档阅读时需要注意两处时间性残留：[第5章](../architecture/05-building-block-view.md) 第127行仍称 Worker 与 archive 组合“尚待阶段三联调验证”；[第11章](../architecture/11-risks-and-technical-debt.md) 第10、12、13、18行仍把若干已在本次验收范围内完成的实现列为后续事项。它们不能压过 README 和11月11日实际执行记录。后续维护宜把已核验的基础实现改为引用验收，把限制聚焦到仍未支持的语义范围，避免将已经完成的接通工作误列为下一主线。
