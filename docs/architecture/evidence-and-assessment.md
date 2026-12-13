# 一次执行究竟证明了什么

先看 `claim_results` 中的具体主张，再看目标的 `accepted`。例如，AI 建议把设置调到 2，独立的实验记录也写着 2。这能支持“设置与记录相符”，并不能证明“仪器已经校准”。原答复仍来自 AI，后续使用原值时仍能看见这个来源。

从 `inspect` 导出的执行图可以沿以下关系查清一次判断的前提、执行步骤和检查结果。

| 从哪里开始 | 沿哪条关系找 | 会看到什么 |
| --- | --- | --- |
| 本次 `WorkflowRun` | `n:executesPlan`、`n:usesGraph` | 计划及固定的依赖图。 |
| 本次执行 | `n:event` → `n:state` | 这一步执行哪个状态，事件的序号和动作键。 |
| 动作事件 | `prov:used`、`prov:generated` | 它使用的输入或源文件，以及生成的制品。通过 `n:artifactBinding` 的 `portName` 与 `artifact` 可追到具名端口及字节摘要。 |
| 执行 | `n:judgment` → `n:evidence` | 判断引用的 `CheckEvidence`。其中有检查状态、`outcome`，也可能有主张、检查器和参考来源。 |
| 总判断 | `n:claimJudgment` → `n:claimInstance` | 本次调用、组件与实现的图修订、覆盖映射、适用范围、实际键、制品摘要及 `n:origin`。 |
| 逐项判断 | `n:proof` → `n:evidence`、`n:premise` | 每条证明所用的检查事件和前提实例。判断直接引用的 `n:evidence` 是本次结论选用的证据。 |
| 判断 | `n:accepted`、`n:missingCheck`、`n:unverified` | 实际是否通过、哪一项必须做却没有通过记录、哪些主张或语义依据仍未核实。 |
| 输出绑定、检查证据和判断 | `n:condition` | 哪些结果依赖尚未证实的前提。 |

交接答复可以提出创造性方案，也可以指出无法完成。`basis` 记录答者依据；AI 的答复以请求 IRI 标记为待核实。条件按实际数据和控制依赖传播。可按 `output_conditions` 与 `claim_conditions` 分别查看受影响的结果和主张。带条件完成的结果可供下一阶段探索，检查通过本身不会使其变成无条件的证据。

`Check` 可以核对键值，或调用检查器。检查器返回 `True`、`False`、`None` 分别落为 `pass`、`fail`、`unknown`。`fail` 和 `unknown` 使本次运行终止为 `rejected`。必过检查即使因分支没有执行，也会影响最终判断。缺少资格证据或语义依据的计划可以执行探索，但判断会保留 `unverified`，不会生成肯定的 `accepted`。无检查且无未核实缺口的流程可以到达终点，协议返回 `accepted: null`。独立调用的子组件也要在该次调用中满足自身检查。流程完成状态、当前产物的检查结果和另一实验的适用结论，各有对应依据。[执行与判断](../../src/noema/workflow.py) · [跳检和重放测试](../../tests/execution/test_graph_workflow.py)

## 逐项判断与验收

目标或手写计划可用 `n:acceptance` 指向一条或多条具名主张。每个要求的当前实例都要通过；缺失的实例记 `unknown`。只与其他主张有关的条件不阻止这些要求通过。执行错误、跳过必过检查、缺少计划要求的证据等仍会影响总判断。不写 `acceptance` 时，按实际检查、未核实项及交付条件汇总，不把组件的文字承诺自动算成检查。

一项 `claim_results` 包含 `claim`、`judgment`、`verdict`、`conditions`、`evidence` 和 `proofs`。实际检查还给出 `invocation` 及 `bindings`；同名主张可有多个实例，不宜按主张名覆盖保存。`pass` 表示有无条件的支持；`conditional` 表示仍有前提；`unknown` 表示没有足够依据；`fail` 表示有反例；同一实例既有支持又有反例时为 `conflict`，两边的证据都保留。返回前替换了受测值，即使内容一样，新来源仍需新证明；旧实例沿 `n:supersededBy` 指向新实例。

例如，以下片段中 `sample` 是要核对的值，`reference` 由另一步 `Data` 从固定材料读出。`n:checker` 可在主张上给出默认检查器，或在某个 `Check` 上指定这次核对使用的检查器。

```turtle
:goal n:acceptance :matchesLog .
:matchesLog n:scope :bench ; n:portName "sample" ; n:checker :compare .
:verify a n:Check ; n:claim :matchesLog ; n:independent true ; n:next :done ;
    n:input [ n:portName "sample" ; n:dataKey "setting" ],
            [ n:portName "reference" ; n:dataKey "labLog" ] .
```

普通检查没有指定受测端口时，以全部实际输入为对象。独立核对必须指定受测端口；仅写 `independent` 不足以解除条件。还需要实际传入另一份固定参考，来源不得与受测值重合，核对代码不得复用受测计算。通过后可增加一条不依赖原猜测的证明，仍保留控制路径、参考和其他输入的条件。原答复、数据绑定、原始检查和其他主张不改写。内核检查可追踪的来源关系，检查器是否真正检验了科学陈述仍需审查其代码与材料。

主张或检查可用 `n:premise` 声明前提主张。前提必须在同一调用、映射、范围和实际绑定上有依据；它的条件和证据会随证明传递。推导从已取得的证据开始，互相引用本身不能证明任何一项。带条件结果经投影、换算或 `stageInput` 改名后仍保留其条件；`fromExecution` 与 `fromKey` 成对指定各自的历史来源。[逐项证明](../../src/noema/claim_proofs.py) · [反例测试](../../tests/evidence/test_claim_proofs.py)

## 如何追查融合实现的证据

`n:internalBinding` 描述实现内部的信息传递。执行图中的 `n:coverageResult` 区分每项映射的检查、条件和缺口。同名主张出现在不同成员中时，按映射核对责任；共同检查要明确覆盖哪些映射。

先在计划中找到被选中的融合实现及其 `n:coverage` 映射，再在执行图定位实际进入该 `Invoke` 的事件。计划中的每个映射节点用 `n:component`、`n:componentGraph` 和 `n:claim` 指明承担的主张。实际调用事件用 `n:coverage` 引用计划中的映射。沿最终判断的 `n:evidence` 找到检查证据，再看其 `n:claim`、`n:coverage` 和 `n:outcome`，可核对哪次检查对哪项承诺给出了什么结果。返回融合调用时，未获本次成功检查支持的映射主张记入 `unverified`。比如一次导入同时交付质量值和时间戳，核对了质量值的证据只支持对应主张；时间戳和两者配对正确仍需要各自适用的检查。分支里跳过的子步骤不能凭组件组成关系算作已经执行。[覆盖映射写法](knowledge-and-reuse.md) · [执行与恢复](execution-and-recovery.md)

## 资格用例如何使用独立参考

`assess` 接受固定的 `QualificationCase`。工作区查找唯一的用例定义图、组件修订以及声明的资料与依赖，从本地取回输入、参考材料和检查器。检查涵盖用例声明的端口条件、对象、单位、输入边界及参考来源。符合接口后，用同一运行器执行组件和用例检查，保存评估图、判断和实际执行引用。[资格评估](../../src/noema/assessment.py) · [评估用例](../../tests/evidence/test_assessment.py)

用例的 `acceptance` 编入实际计划，核对返回值的步骤用 `n:assessesInvocation` 标明被测调用。`projectFrom` 输出由连接步骤从实际输出提取并核查端口契约。资格判断通过 `n:executionJudgment` 引用具体运行判断；回执中的 `execution_judgment` 可据此回查。多项合取失败不代表每项都被反驳，未取得依据的项不能复用。资格图用 `n:executionDigest` 固定执行图；复用时检查图摘要、具体证明及适用范围。存在相反的适用判断时，`entails` 返回 `conflict` 及双方 `judgments`，不选择其中一方冒充通过。

资格检查器可以固定 `n:module`、`n:resource`、Python distribution 与可执行文件。Noema 会把这些依赖传入评估工作流，并按声明的相对路径重建资源。资源字节仍由 SHA-256 固定，检查器的使用记录保留在执行图中。检查器通过自身 __file__ 所在目录读取包内文件。独立性检查将检查器的入口、模块及 .py 资源与可达计算步骤的入口、模块、资源和嵌套参数中的材料摘要交叉核对。发现重用检查器代码时返回 same_source。相同原始观测值可供两套算法分别使用，数据采集独立性由用例来源另行核查。

用例可以期望成功，也可以期望在指定阶段以指定原因拒绝错误输入。读取报告时应把 `status`、`positive`、`stage`、`code` 和 `scope` 放在一起。负例按预期被拒绝时，该用例可标为 `passed`，其 `positive` 为假。独立参考与被测代码同源、输入与参考共享采集来源、测量依据不足等情况会影响证据资格。发布图上的历史检查也有自己的适用范围。[评估语义](../../src/noema/assessment.py)

对实物准确度的主张，要追溯具体测量对象、单位、采集、仪器、校准及不确定度，并在同一坐标中比较输出。设差值绝对值为 d，参考绝对误差界为 u，允许偏差为 t。当 d + u ≤ t 时，整个误差区间位于容差内。当 d − u > t 时，整个区间位于容差外。区间与边界交叠时，结论为未知。[测量判据](../../src/noema/assessment.py) · [测量证据测试](../../tests/evidence/test_measurement_evidence.py)

目标可以用 `n:requiresEvidence` 声明复用证据的前提，包括组件修订、实现、主张、证据种类、评估维度和适用范围。规划器寻找覆盖该范围的实际判断，并把证据缺口和原因记录在证据判断中。有范围证书时，仿射区间按已验证边界使用。有限总体抽样保留抽样前提和原始结果，条件性结论需要目标显式接受。

## 固定验证器和采用的证据

资格用例固定被测组件图、实际实现图、样例、独立参考、检查方法、主张和范围。组件自带入口和独立实现都使用同一套端口、效果与必过检查。只声明为组件领域子类的组件也可以参加评估，其类型依据来自本次的语义范围。

整数仿射区间、有限总体抽样及测量判据是可选的验证方法。选择它们时，用例同时给出 verifier 的 IRI、verifierVersion 和 verifierDigest。摘要是实际验证器代码的 SHA-256。评估把选用的验证器及前提写入回执，核查后续复用时仍要与所需版本及范围一致。缺少匹配验证器或适用条件时，范围扩展保留未知。可用本地 descriptor 查询标识、版本和摘要。[验证器注册与固定](../../src/noema/verifiers/__init__.py)

计划能沿依赖查到采用的评估图、判断、验证器和来源。撤回被采用的评估图后，impact 能找出受影响的计划，开始新执行时需要复核。未被选用的备选材料留在提案记录中。已完成执行的回执保留当时观察到的事实。
