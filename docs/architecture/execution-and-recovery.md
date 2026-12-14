# 执行与恢复

执行器只接受已由 `check-plan` 核查为 `ready` 的计划。每次运行有独立的执行 IRI，并固定计划摘要、起始输入、依赖图、状态、动作、检查点和输出。恢复时沿用同一执行 IRI，继续原来的流程。[实现](../../src/noema/workflow.py)

## 流程状态

| 状态 | 作用 |
| --- | --- |
| `Data` | 从固定的文件摘要读取内容，按媒体类型解码 JSON 或传递文件引用。 |
| `Bound` | 执行固定入口及参数。它可以是纯本地调用，也可以是外部动作或 CWL 工作流。 |
| `Invoke` | 进入另一个组件定义的流程，使用调用端口传入数据，完成时按返回端口检查输出。 |
| `Check` | 检查本次数据，记录通过、失败或未知以及检查所用的依据。 |
| `External` | 按事先声明的问题和局部输入发出请求。核对答者角色、依据与答复端口，记录尚待核实的条件。 |
| `Guard`、`Loop` | 按数据选择分支，或在非负迭代上限内重复一个有界子流程。 |
| `Fork`、`Join` | 并行推进多个分支，在汇合点检查并合并输出。同一数据键的冲突写入会被拒绝。 |
| `Step`、`Final` | 顺序前进，或结束当前流程。最终结束时仍要满足计划要求的检查和输出端口。 |

开始前，执行器会验证控制图、入口、数据绑定、交接声明、循环界限和必过检查的可达性。每次状态推进都会写入检查点和事件。流程到达最外层的 `Final` 表示执行结束。能算完和有足够证据接受结果，是两个问题。

## 请求和答复

例如，流程已知仪器编号，需要有人查表给出校准档位。组件在发布的流程里声明：

```turtle
:ask a n:External ; n:question "这台仪器用了哪个校准档位？" ;
    n:input [ n:portName "serial" ; n:dataKey "instrumentId" ] ;
    n:answerPort :profile ; n:resultKey "setting" ; n:next :check ;
    n:respondentRole "author", "ai" ; n:acceptanceBasis "按仪器编号核对校准记录" ;
    n:onUnable "retry" .
:profile a n:Port ; n:concept :Profile ; n:portName "profile" ;
    n:valueType "integer" ; n:min 0 ; n:max 2 .
```

等待响应中的 `handoffs` 每项包含请求 IRI、状态、结果键、问题、`context`、继承的 `conditions`、概念、`answer_port`（含图、端口名和字段约束）、`respondent_roles`、`acceptance_basis` 与 `on_unable`。只按 `n:input` 取值并改为局部名；例中上下文是 `{"serial":"S17"}`。没有映射就是空对象。请求和上下文一起固定在执行图里。

用原 `plan` 和 `execution` 恢复，`resume.answer` 例如：

```json
{
  "request": "urn:noema:workflow:example",
  "respondent": "urn:lab:operator-2",
  "role": "author",
  "basis": "S17 校准记录第 4 行",
  "conditions": ["待复核记录的有效期"],
  "value": 2
}
```

`request` 照填本次请求 IRI，`respondent` 是答者的绝对 IRI。答者按事实填写角色 `author` 或 `ai`，且必须在声明允许的角色中。`basis` 是非空的实际依据，`conditions` 是不重复的非空条件文本数组，无附加条件填 `[]`。不能完成时，用非空原因 `"unable": "未找到校准记录"` 替代 `value`。`reject` 结束并拒绝执行；`retry` 保留本次回执，按原动作预算和截止时间重新发出带新 IRI 的请求。两者都不会制造一个结果值。

答复不合角色、缺字段或值不合端口时，请求仍可答复。答复、动作回执和检查点一起提交。重放同一份答复不会重复写入或消费预算；条件按集合比较。更改答者、角色、依据、条件、值或无法完成的原因会报冲突。答复只提供材料，不能提交验收结论。AI 的答复即使声明没有条件，内核也把请求 IRI 作为待核实条件；普通检查通过不能消除它。

## 条件的去向

`output_conditions` 按实际交付键列出条件，`claim_conditions` 按主张 IRI 列出条件，只列受影响的项。`conditions` 汇总本次判断仍依赖的条件；`unverified` 列出未核实要求、语义依据或映射主张的 IRI。执行图在数据绑定、检查证据和判断上记录 `n:condition`。

- `Bound` 与检查器按实际传入的键合并条件。无法区分内部依赖时，所有返回值都带上这组条件。键值检查只依赖比较的键。`External` 还合并上下文条件；`Invoke` 按输入、输出映射转交条件。
- `Guard` 与 `Loop` 的选择会影响受控区域内的写入，也包括因跳过更新而保留的旧值。路径重新汇合后，独立的新计算不再受该选择影响。`Fork` 的分支分别计算；`Join` 只合并实际写入，同值写入合并条件，冲突值仍报错。
- 计划里的证据缺口按组件、修订和主张定位；定位不了时覆盖整个计划。融合调用按 `n:internalBinding` 从 `n:fromCoverage` 向 `n:toCoverage` 传递条件。未能区分的成员输出按可能受影响处理。

例如，未确认的档位用于计算读数，另一条分支独立读取基准值。即使两个数都是 2，也只有读数及依赖它的主张带上档位条件。后续阶段改名使用这个读数，条件仍在。[依赖与交接测试](../../tests/execution/test_conditions.py)

融合实现的 `Check` 用 `n:claim` 指明核验对象。若同一主张出现在多条映射里，检查可用 `n:coverage :mappingA, :mappingB` 明确列出实际覆盖的原映射。执行器按组件、修订图和主张集合对准本次调用的计划映射。没有显式指向时，只有唯一匹配的映射能得到该证据。`n:coverageResult` 逐项记录归属、条件和缺口；上次调用的检查不能替本次作证。

## 运行和恢复状态

| 返回状态 | 含义和继续方式 |
| --- | --- |
| `waiting` | 流程正在等 `External` 答复，或有一个外部动作的实际结果尚未核实。普通交接使用 `resume.answer`。待观察动作附带 `reason: outcome_unknown` 和 `action_key`，用 `resume.observed_action` 提交该动作的已观察结果。 |
| `limit` | 累计状态推进次数到达 `max_steps`，或动作预算、截止时间限制了下一次外部动作。步数不足时可提高 `max_steps` 并恢复；外部动作次数和截止时间在首次运行时固定。 |
| `recheck_required` | 计划所依赖的发布修订已不可用。恢复依赖可用状态后，执行会重新核对，再继续尚未完成的工作。 |
| `completed` | 流程到达终点且输出满足计划端口。`accepted` 还取决于检查、历史证据、目标要求的判定及活动。证据不足或条件未决时为 `null`，明确不满足验收要求时为 `false`。 |
| `rejected` | 检查失败、结果未知、端口不符或必过检查没有执行。执行图保留失败证据或缺失检查记录。 |

`max_steps` 是跨恢复累计的状态推进上限。`max_actions` 和绝对 `deadline` 约束外部动作与交接。动作启动前会先记录意图及稳定动作键。若外部动作可能已发生但回执尚未保存，只有不涉及真实实物、明确声明幂等且能接收动作键的入口才允许自动重试。`outcome_unknown` 用 `observed_action` 提交该动作键的实测输出，不能用交接答复替代。一次恢复只提交一种回执。[执行恢复测试](../../tests/execution/test_graph_workflow.py)

首次运行以计划固定的目标事实补齐输入。固定事实不可覆盖，可变参数须满足原端口约束。重报输入时也先补齐，再与该次执行的初值核对。目标要求的 `decisions`、`questions` 和 `activities` 随判断保存，重放不重做判定。若目标只要求判明命题，证伪也能完成判定；若指定预期结论，则还要符合预期。判定通过不能抵消必过检查失败。

具名活动的 `name` 与目标位置的 `derivedFromActivity` 对应。运行时根据 `stepPosition` 定位本次返回的 `Invoke`，再从交付的 `origin` 追溯到该调用范围内实际生成返回材料的事件。`derivations[].verified` 记录核对结果。第一次测量与旧值相同、两次使用同一段代码或先测量再取旧数据，都不能单独证明交付来自这次测量。来源只能说明数据经过哪些调用，具体计算是否正确仍需检查器核查。

执行器按本次 `Invoke` 解释 `delegated`。调用声明 `pure` 或 `read`、`delegatedSource` 固定委托程序且实际输入带有该材料时，内部委托的 `Bound` 才能按相应效果执行。直接调用代理、缺少固定来源、存在更外层的外部效果时，外部动作预算仍然生效。

## 从历史取回交付

只要求账单，也可以取回生成账单前的读数。用 `discover(output=读数概念)` 查看 `history`，将选中项的 `concept`、`execution`、`key` 作为 `draft-goal.available` 的一项，可用 `name` 改名。`key` 是当次绑定的键，不一定等于概念。内部调用的键由调用事件和局部端口生成，不猜测子流程中的变量名。

调用事件的 `n:returnedBy` 指向返回事件，`n:returnedOutput` 记录真正写出的声明端口、材料摘要、来源和条件。检查必须在这次调用中针对同一材料及其来源通过。同值改写也需要重新检查。公开投影还要有实际执行的连接，并沿 `n:projectFrom` 回到受检原件。`source_event` 标识生产调用，所以同次调用的两个投影可以同源，而相同组件的两次调用仍然不同。未终结的执行、临时键、没有返回的调用和未经核查的返回值都不供发现。执行已终结但总目标未达标时，独立返回且有完整证据的分项仍可使用。通过 `previous_execution` 交接整个阶段仍要求该阶段成功或有明确条件。

核查计划用 `n:stageInput` 固定来源。运行时只读这些绑定，核对执行、计划摘要、端口和材料，不因后来的运行而改选。执行图的 `n:inherited` 保留原调用、检查、判断和条件；不会新增一次生产活动。没有新检查的纯交付计划，只有每个最终位置都继承了原样、无条件且有证据的结果，才可凭历史验收。普通输入即使值与已核查材料相同，也不能借用其证据。撤回原依赖会阻止新的复用，不抹去原执行记录。[交付与重放反例](../../tests/execution/test_historical_deliveries.py)

### 分支自动复用

同一工程内可跨研究查找合格返回。`revises` 配合 `inherit: true` 时优先沿父目标查找。候选默认依赖一次调用实际接收的所有位置，并沿中间交付和连接追溯到原始事实。`dependencies` 按位置保存含契约、来源和值的事实摘要。纯计算可以忽略缺省来源中的目标 IRI 差异。显式来源需要一致，读取或外部操作依赖缺省来源时不能跨独立研究自动沿用。内部调用保守沿用外层整组依赖。缺少可核查事实、依赖开放参数或带未决条件的结果，不作自动供应。`n:stageInput` 和 `n:proofSource` 的 `n:usesGraph` 记录该项依赖的修订，撤回时据此核对实际受影响的项目。[跨研究与活动反例](../../tests/execution/test_research_history.py)

显式供应优先，旧的同键或同概念交付不再自动加入。输入端口 `n:preferGiven true` 采用缺省来源时，`default_for` 还记录缺省成立所需的供应空缺，并传给下游。例如后来显式给出结算价时，旧账单失效，产生默认价格的同一次运行仍可提供独立轨迹。同一位置取最近一代的唯一合格来源。并列时不代选。

执行和继承绑定都记录 `n:simulation`。取用时核对计划、执行和来源的标记。现实目标不能引用模拟实物或模拟读数，即使显式指定执行和键也一样。事实来源直接指向模拟执行或其中的事件时，同样核对原始标记。模拟目标可以引用有完整证据的模拟记录。缺失或不一致的执行标记不能提供现场观察依据。对普通文本来源，系统保留声明及其归属，不能据此证明发生了测量。[依赖与排除反例](../../tests/execution/test_historical_branches.py) · [历史筛选](../../src/noema/history.py)

### 历史检索

终态检查点与历史检索信息一起提交。发现交付时按 `n:actualConcept` 和子类反查。改题时用每条交付的首个固定事实摘要 `n:historyAnchor` 缩小范围，再核对 `n:inputDependencies` 的每个位置。无输入的结果使用独立的空键。核对原判断时还会按 `n:proposition` 找到证书不同但命题相同的新证据。

这些 RDF 索引项随执行图一同转移。`history.index_rows(store, execution)` 可以从检查点、调用和计划只读重算。`catalog.metrics()` 返回命中的候选执行数 `history_candidates` 和取回原交付的次数 `history_reviews`。同一执行在规划、运行等环节分别核查，会产生多次读取。

检索命中后还要核查原始返回、调用来源、检查事件、材料摘要、固定事实、适用假设、规则版本和撤回状态。输入合约及实值在使用时重新校验。执行的 `n:revision` 固定计划和程序图，`n:rulesDigest` 与资格审查使用同一组验证规则，规则变化后原执行不能继续提供当前认可的证明。

## 实物状态与占用

一张 100 mm 宽的纸修到 98 mm，还是同一张纸，但原来的 100 mm 状态不能再用。对象用 `n:subjectInstance` 或 `n:subjectResource` 标识，状态用 `n:resourceState` 标识。状态 IRI 标记一次具体状态；尺寸和单位另由端口约束及实际检查核实。例如：

```turtle
:stock n:concept :Sheet ; n:portName "stock" ; n:subjectInstance :P17 ;
    n:resourceState :untrimmed .
:trim n:inputPort [ n:concept :Sheet ; n:portName "raw" ; n:subjectVariable :s ;
    n:resource "consumable" ; n:resourceState :untrimmed ] ;
    n:outputPort [ n:concept :Result ; n:portName "width" ; n:subjectVariable :s ;
    n:resourceState :trimmed ; n:unitCode "mm" ; n:min 98 ; n:max 98 ] .
```

`n:resource` 描述这次使用。查看记录用 `information`，不占用纸；测量用 `exclusive`，调用结束后原样归还；`consumable` 结束旧状态，可以有新状态，也可以没有后继。独占时若声明了同一对象的新状态，旧状态也随之结束。接收端没指定用途时沿用来源声明；只声明状态时默认独占。只写独占或消耗而省略状态时，使用该对象唯一的初始状态。跨工程指认同一实物要使用同一对象 IRI。

核查计划不会占用实物。进入 `Invoke` 时重新核对并占用，直到调用结束；即使仅交付已有实物，交付前也要再核对。实际执行在同一工作区各工程的执行图中查找占用和已结束状态。`n:resourceUse` 连接调用事件，`n:reservation` 记录对象和计划状态；`n:consumedState`、`n:establishedState` 和 `n:releasedBy` 随检查点提交。冲突会报告 `resource_occupied`、`resource_consumed` 或 `resource_state_conflict`。

若实测为 97 mm，检查失败后不会恢复 100 mm，也不会把目标 98 mm 当成实测结果。若动作回执丢失，保留占用，必须在原执行上用原动作键补交观察结果。换目标、工程或执行号不能绕过占用。目标声明 `n:simulation true` 时，各次执行的模拟状态彼此独立，不改变真实记录；模拟应选择模拟实现，该标记不会把设备驱动变成模拟器。内核只核对已记录的变化。[实物状态实现](../../src/noema/resources.py) · [P17 反例](../../tests/execution/test_resource_states.py)

## 原生 Python 与 CWL

原生实现可以调用子组件。一个 `Bound` 状态也可以固定 CWL 1.2 工作流与资源文件，由本机 `cwltool` 执行。Noema 记录引擎版本、文件摘要、输入输出、动作回执和执行结果。[CWL 适配器](../../src/noema/cwl.py)

Python `Bound` 和源代码检查器都可以声明包模块与相对路径资源。执行器先校验源和资源的内容摘要，再在临时树中还原相对目录，让实现以包内路径读取固定材料。入口保留 __entry__.py，模块保留对应的 .py 路径。资源名须为相对文件路径，归一化后各文件路径必须互不覆盖。输入或参数中的单字段对象 {"@id":"urn:noema:blob:sha256:…"} 按层递归解析为字节，使用事件记录对应摘要。CWL 资源按 CWL 文件或目录对象的固定规则处理。

CWL 负责一项实现内部的工作流。Noema 负责外层已核查路线、阶段、动作预算、状态恢复和验收。恢复同一阶段使用原执行 IRI。新阶段通过 `previous_execution` 引用前一执行，可继续使用已接受的结果或已完成的条件探索结果。只继承计划绑定的交付物，按原键读取实际值和条件，核对概念、端口及修订，不允许调用方覆盖。未完成、被拒绝或既无肯定判断又无条件依据的执行不能提供交付物。[阶段测试](../../tests/planning/test_route_stages.py)
