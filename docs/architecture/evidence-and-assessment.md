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

## 命题及其依据

组件的 `assertions[].arguments` 将每个具名实参映射到局部端口。使用 `"candidate"` 时取整个值，使用 `{"port":"candidate","pointer":"/point"}` 时只取候选点。`decisions[].identity` 包括关系、范围、各实参的语义契约和所取值的摘要。对象身份随端口契约保留。`proposition` 由该结构的摘要确定。方法修订、证明材料和实际事件分别保存在 `evidence`。同一点补入另一个解作为反例时，`materials` 可以改变，最优性命题的身份保持不变。旧证明能否继续使用，要另核对完整输入依赖。

断言可用 `premises` 指定一组需要共同满足的前提，每项有 `relation`、`scope`、映射到本方法局部输入名的 `arguments`，以及可选的 `expect`。缺省要求 `pass`，可指定 `fail`。前提的实际命题、判断方向和检查来源见 `evidence[].requirements`。条件会传给依赖它的证明。前提缺证或方向不符时，其他独立证明仍可成立。相反的无条件证据会产生冲突。计划固定的证据未完成核查时，不能只凭其中一条无条件背书。为证明结论追加的判断随 `premises` 单列，目标验收只对原本提出的问题逐项核对。

`inspect` 指定执行图并传 `current: true`，会在 `recheck.then` 中保留当时的验收、判定与问题，在 `recheck.now` 中按原题采用的方法重核现有交付及证明。指定工作回执时，按其中的执行分别复核。`now.changes` 按命题列出当时与当前的判断、失效依据、新证明和反例。撤回一个方法可以使冲突消失，也可能让结论失去全部依据。这项读取不重新调用组件，不修改旧执行。

同一候选点收到新证书时，检查器可以使用整份证书。复核按原声明的指针和实参契约核实候选点，再比对其余依赖、来源和科学假设。每条证明的 `materials` 都指向该次检查实际使用的材料。新证书中的其他字段不会改写原计算结果。输入结构在实际使用时校验，命题身份只包含对应的语义属性和实参摘要。[命题与撤回反例](../../tests/evidence/test_proposition_support.py)

### 求证较小的条件

专业方法可以在 `unknown` 的 `questions` 中给出一个足以判断原命题的条件。`condition` 与判定要求同形，`given` 给出其中已确定的参数。`branches` 只列检查器验证过的推导方向，每一项都要给出 `verdict` 和 `basis`。只核实其中一个方向时，另一个方向仍然未知。`concept` 保留直接取得实值的途径。

两日配水样例中，次日单价在 2 到 5 之间。价格为 2 的更优方案已经反驳了全称命题。实际价格下是否最优还可以单独求证。换水证书和独立检查表明，只需知道单价是否至少为 3。等于 3 时允许并列。若已按回执执行首日外购，首日选择已经固定，样例中的临界价变为 1。需要精确费用时，仍须取得足以确定账目的信息。

条件回答必须对应同一关系、范围、具名实参和已固定的值。已核查的专业回答保留原检查事件。外部回答保留问题、来源、答者、角色、依据和条件。AI 建议自动带上问题标识作为待核实条件。派生证明在 `evidence[].condition_answer` 保存所用回答和分支依据，原始证明继续保留。相反的无条件证明产生 `conflict`。[条件测试](../../tests/evidence/test_decision_conditions.py)

## 如何追查融合实现的证据

`n:internalBinding` 描述实现内部的信息传递。执行图中的 `n:coverageResult` 区分每项映射的检查、条件和缺口。同名主张出现在不同成员中时，按映射核对责任；共同检查要明确覆盖哪些映射。

先在计划中找到被选中的融合实现及其 `n:coverage` 映射，再在执行图定位实际进入该 `Invoke` 的事件。计划中的每个映射节点用 `n:component`、`n:componentGraph` 和 `n:claim` 指明承担的主张。实际调用事件用 `n:coverage` 引用计划中的映射。沿最终判断的 `n:evidence` 找到检查证据，再看其 `n:claim`、`n:coverage` 和 `n:outcome`，可核对哪次检查对哪项承诺给出了什么结果。返回融合调用时，未获本次成功检查支持的映射主张记入 `unverified`。比如一次导入同时交付质量值和时间戳，核对了质量值的证据只支持对应主张；时间戳和两者配对正确仍需要各自适用的检查。分支里跳过的子步骤不能凭组件组成关系算作已经执行。[覆盖映射写法](knowledge-and-reuse.md) · [执行与恢复](execution-and-recovery.md)

## 资格用例如何使用独立参考

`assess` 接受固定的 `QualificationCase`。工作区查找唯一的用例定义图、组件修订以及声明的资料与依赖，从本地取回输入、参考材料和检查器。检查涵盖用例声明的端口条件、对象、单位、输入边界及参考来源。符合接口后，用同一运行器执行组件和用例检查，保存评估图、判断和实际执行引用。[资格评估](../../src/noema/assessment.py) · [评估用例](../../tests/evidence/test_assessment.py)

用例的 `acceptance` 编入实际计划，核对返回值的步骤用 `n:assessesInvocation` 标明被测调用。`projectFrom` 输出由连接步骤从实际输出提取并核查端口契约。资格判断通过 `n:executionJudgment` 引用具体运行判断；回执中的 `execution_judgment` 可据此回查。多项合取失败不代表每项都被反驳，未取得依据的项不能复用。资格图用 `n:executionDigest` 固定执行图；复用时检查图摘要、具体证明及适用范围。存在相反的适用判断时，`entails` 返回 `conflict` 及双方 `judgments`，不选择其中一方冒充通过。

资格检查器可以固定 `n:module`、`n:resource`、Python distribution 与可执行文件。Noema 会把这些依赖传入评估工作流，并按声明的相对路径重建资源。资源字节仍由 SHA-256 固定，检查器的使用记录保留在执行图中。检查器通过自身 __file__ 所在目录读取包内文件。独立性检查将检查器的入口、模块及 .py 资源与可达计算步骤的入口、模块、资源和嵌套参数中的材料摘要交叉核对。发现重用检查器代码时返回 same_source。相同原始观测值可供两套算法分别使用，数据采集独立性由用例来源另行核查。

用例可以期望成功，也可以期望在指定阶段以指定原因拒绝错误输入。读取报告时应把 `status`、`positive`、`stage`、`code` 和 `scope` 放在一起。负例按预期被拒绝时，该用例可标为 `passed`，其 `positive` 为假。独立参考与被测代码同源、输入与参考共享采集来源、测量依据不足等情况会影响证据资格。发布图上的历史检查也有自己的适用范围。[评估语义](../../src/noema/assessment.py)

对实物准确度的主张，要追溯具体测量对象、单位、采集、仪器、校准及不确定度，并在同一坐标中比较输出。设差值绝对值为 d，参考绝对误差界为 u，允许偏差为 t。当 d + u ≤ t 时，整个误差区间位于容差内。当 d − u > t 时，整个区间位于容差外。区间与边界交叠时，结论为未知。[测量判据](../../src/noema/verifiers/measurement.py) · [测量证据测试](../../tests/evidence/test_measurement_evidence.py)

目标可以用 `n:requiresEvidence` 声明复用证据的前提，包括组件修订、实现、主张、证据种类、评估维度和适用范围。规划器寻找覆盖该范围的实际判断，并把证据缺口和原因记录在证据判断中。有范围证书时，仿射区间按已验证边界使用。有限总体抽样保留抽样前提和原始结果，条件性结论需要目标显式接受。

## 将专业核查作为普通组件使用

资格用例固定被测组件图、实际实现图、样例、独立参考、检查方法、主张和范围。组件自带入口和独立实现都使用同一套端口、效果与必过检查。只声明为组件领域子类的组件也可以参加评估，其类型依据来自本次的语义范围。

空工程默认没有安装方法。`open-project` 传 `foundations: true` 会把[随核心分发的声明](../../src/noema/datasets/semantic/verifiers.json)、实现和[输出检查器](../../src/noema/verifiers/checks.py)登记到本工程，重复调用返回相同修订，无需共享库。登记只表示可用。以测量为例，`discover` 传 `relation: "urn:noema:check:measurement.within_tolerance"` 能找到方法、端口、修订图和 `assertions`。用 `draft-goal` 提交如下参数，发布目标，再走 `propose`、`check-plan`、`run`：

```json
{
  "goal": "urn:bench:guard-band",
  "adopt": ["urn:noema:verifier:measurement:2"],
  "available": [
    {"concept": "urn:noema:verification:AbsoluteErrorObservation",
     "value": {"observed": "5.7", "bound": "0.2", "tolerance": "0.5"}},
    {"concept": "urn:noema:verification:Prediction", "valueType": "number", "value": 6}
  ],
  "decide": [{
    "relation": "urn:noema:check:measurement.within_tolerance",
    "scope": "urn:noema:scope:absolute-error-bound",
    "arguments": {"observation": "urn:noema:verification:AbsoluteErrorObservation",
                  "prediction": "urn:noema:verification:Prediction"}
  }]
}
```

这个问题只核查数值：`0.3 + 0.2 = 0.5`，恰好满足容差。它没有证明仪器经过校准。物理验证用例还要固定并核对上述测量来源。类似地，整数仿射方法检查单一直接表达式，在输入、输出端口和见证值均匹配时才扩展到闭区间；范围包含与交叠由同一方法判断。有限总体方法核对总体摘要、有序样本和逐个二值观测，精确计算超几何尾概率。达到阈值时仍有两项 `conditions`：观测前等概率不放回抽样；每个抽中单元恰有一个分类正确的结果且无遗漏。目标必须显式接受条件才能复用，原条件仍保留。

### 新增工程方法

无需修改核心清单。用 `blob` 固定实现和检查器，在 `draft-component` 的普通 `execution` 中给出入口和 `checker`，用 `assertions` 声明判断的位置。例如，增益核查的两个输入概念相同，必须区分激励和响应：

```json
{
  "assertions": [{
    "relation": "urn:test:gain-within-limit", "scope": "urn:test:positive-gain",
    "arguments": {"x": "stimulus", "y": "response"},
    "output": "report", "pointer": "/gain"
  }]
}
```

`report.gain` 返回含 `verdict` 的对象，可以附 `conditions` 和 `questions`。发布知识图后，目标用 `adopt` 选择确切图修订，`decide.arguments` 指向本次输入位置。只问“是否满足”时，经过核查的 `fail` 也能回答问题；明确要求 `expect: "pass"` 时则不能验收。仅声明 `assertions`、未实际核查返回值或检查器本身失败，都不能证明输出。

### 固定资格与复用

额外核查一个固定资格主张时，在 `QualificationCase` 上用 `n:adopt` 和 `n:usesGraph` 指向同一方法修订，`n:verifier` 指向组件，`n:verifierVersion` 和 `n:verifierDigest` 分别固定版本与入口代码的 `sha256:` 摘要。基础方法的这些字段可从 `noema.verifiers.descriptor` 获取。需要证书时，用例给出 `n:certificate`，独立参考检查器必须同时确认范围及该证书。基础方法的资格输入从已核对的固定材料、坐标与实际输出构造。

工程方法在用例上另声明一项 `n:decide`（`rdf:JSON` 数组），关系与主张 `n:predicate` 一致，范围与方法断言一致。上例中 `arguments.x` 和 `arguments.y` 分别填写被测组件的输入与输出端口 IRI，绑定所有核查输入且至少测试一个实际输出。此处只支持已有固定范围，不授予扩大范围的能力。复用时，目标也须采用此工程方法修订。错版、未采用或撤回的核查不能支持该目标的正面或反面结论。

资格计划在独立参考检查之后执行普通 `Invoke`，经[同一断言求值](../../src/noema/inquiry.py)生成 `decisionRecord`。核查器自身错误使资格未知，不构成被测组件的反例。`assess` 回执中的 `verifier` 和 `decisions` 可追溯到采用图、实际事件、结果制品与检查证据。评估图同时固定版本、图摘要和执行摘要。`rulesDigest` 按 [assessment.py](../../src/noema/assessment.py) 中 `_RULE_FILES` 的顺序拼接各文件原始字节再做 SHA-256，离线审查直接读取此清单和 `_ORACLE` 字面量。[完整工程用例与反例](../../tests/evidence/test_verification_methods.py) · [范围与证书](../../tests/evidence/test_qualification_scope.py)

计划能沿依赖查到采用的评估图、判断、验证器和来源。撤回被采用的评估图后，impact 能找出受影响的计划，开始新执行时需要复核。未被选用的备选材料留在提案记录中。已完成执行的回执保留当时观察到的事实。
