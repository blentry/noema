# 组件作者指南

先用一句话说明：在什么条件下，交付什么，凭什么判断交付合格？三者决定组件的边界。方法、模型生成过程、成品实现、工具连接和独立验证手段都可以如此表达。同一份工作可以是这次的全部路线，也可以是下次调用的一步。

## 什么时候拆分

只有出现**独立使用、替换、验证或组合**的实际需要才拆分。先指出具体使用者和会变的部分。例如，汽车从行驶工况反求轮周力，铁路从牵引力求加速度。可以共同调用一个过程，按实际质量与旋转等效质量生成纵向受力模型。模型交付变量、单位、关系、已绑定的参数、适用假设和来源。求解方向由下游决定；行程控制、轮周正功与电池能量的区别要保留。换用求解语言不改变受力关系，换成质量随时间变化的对象则要重审假设。

用 `discover` 按输出概念、上游所需的中间结果或关键词检索。核对 `ports`、`claims`、`relations`、`entries`、`implementations`、`checks`、`assessments` 与 `gaps`。名称只提供线索。查到某个固定案例的判断时，还要核对结论、对象、范围和实现是否符合本次问题。当前评估记录用于发现，发布审查只比较知识修订和草稿。

`assessments` 中的 `positive` 表示该判断是否为正向证据。预期拒绝的案例也可得到 `verdict` 为 `pass`，此时 `expectedOutcome` 为 `reject`，`positive` 为假。用 `condition`、`stage`、`code` 追查原因。`no_claim_assessment` 表示没有主张评估，`no_positive_assessment` 表示有评估但没有正向证据。有正向证据也不意味着它覆盖全部主张或本次工况。

已有修订满足需求时，在候选调用中引用它。若交付承诺相同而实现不同，可为该组件修订发布独立实现。交付承诺或适用范围改变时，记录修订、细化、组合、替代、互补或新建的理由。

分离输入的标准是哪些事实会独立变化。停用储能的基线只消费负荷与馈线，不能把整份电池控制请求一并送给它，再凭某次恰好没读电价宣称与电价无关。独立可用的输出或投影需要具名、声明契约并接受检查。给判定方法写 `assertions` 时，要区分命题实参和用于证明的额外材料。两者都是运行依赖，后者不改变问题本身。[声明示例](inquiry.md)

优先沿用已有的对象、信息、来源和量值词汇。确有领域差异时，在本地模型或本体里明确关系和约束，待多个使用者需要同一语义时再提炼共享词汇。[本体与互操作](ontology-and-interoperability.md)

能确定的计算、接线、检查和恢复交给内核或固定实现。需要创作、调查或判断的整项工作可以设为 `External`，事先声明允许的答者、给出的上下文、交付端口、验收依据和无法完成时的处理。答复是带来源的材料，仍须经过检查。不要让 AI 扮演另一个身份为自己的输出作证。[交接与条件传播](execution-and-recovery.md)

## 先在工程中试用

组件用稳定 IRI 标识一项贡献。每次发布用独立的命名图和 `n:version`，用 `n:scope` 限定适用范围，至少用一个具名 `n:claim` 指向可以单独核验的主张。每条主张写明自身的 `n:scope`、陈述 `n:statement` 和核验方法 `n:verificationMethod`。方法说明让读者知道怎样检查。取得的证据另有自己的来源与身份。

一份安装规程可以先只写步骤适用的夹具、主张和核对方法，供人检索。需要机器调用时，再声明相应的输入输出、入口和必过检查。涉及量值时，把单位、量种、点值或差值、对象、坐标系、字段与必要的数值边界放在对应端口。对于要消耗的样品、须独占的设备和可反复读取的文件，分别声明资源条件。程序、参考文件和检查器按原始字节的 SHA-256 固定，来源和许可证随材料记录。

`draft-component` 接受 `spec`。以下例子还没有实现，可以发现并检查两个位置各自缺什么，但不能运行。`inputs` 中的 `name` 只在这个组件内命名；`role`、单位和对象约束要有独立依据。

```json
{"spec": {
  "component": "urn:bench:comparison", "version": "1",
  "scope": "同一计费点、时间窗与买卖价，期末电量相同",
  "promise": "比较两种策略的净购电费用",
  "verification": "复核时钟和电量边界，再由送端功率独立积分",
  "inputs": [
    {"name": "baseline", "concept": "urn:bench:Bill", "role": "disabled"},
    {"name": "experiment", "concept": "urn:bench:Bill", "role": "enabled"}
  ],
  "outputs": [{"name": "difference", "concept": "urn:bench:Difference"}]
}}
```

普通对象端口默认 JSON 对象和信息使用。其它类型可写 `valueType`、`encoding`、`resource`。`outputs` 中增加 `projectFrom: "report", pointer: "/value/model"` 可把已有报告中的模型作为独立交付，需声明该端口的概念和边界。字段名相似不是自动投影依据。`execution` 可写 `mode: "bound"`、`source`、`function` 和可选 `parameters`。`blob(file=绝对路径)` 返回的 `ref` 已是完整 `urn:noema:blob:sha256:…`，直接用作 `source` 或 `blob(ref=...)` 的实参。内嵌 `checker` 同样指定源码和函数，检查器接收具名输入和输出。其他流程用原生图。两种入口均通过相同的组件图与端口核查。

自动推进依赖 `effect` 声明。纯计算用 `pure`，外部读取用 `read`，外部写入用 `external`。`bound` 实现的执行步骤默认沿用组件声明，检查器要单独声明。通用运行器可声明 `delegated`，调用方在 `Invoke` 上声明本次任务的影响，并用 `delegatedSource` 固定入口材料。核查会沿可达流程展开子调用和检查器。声明缺失或未知时暂停自动执行。实物状态变化及外部写入需要显式活动要求。声明的真实性仍由作者负责。

## 让使用者能填写输入

在端口 `schema` 中写自包含的 JSON Schema 2020-12 对象。用 `description` 交代填写方法，用 `required`、`properties`、`items` 等限定实际结构。一个端口可用本地 `#/$defs/...` 指针引用共用的子结构，禁止运行时从网络或文件系统查找未固定的引用。批量作者工具可将已验证摘要的共享结构内联。发布图的 `n:schema` 保存 `rdf:JSON`，随图固定版本。

```json
{
  "name": "window", "concept": "urn:bench:Window",
  "schema": {
    "type": "object", "description": "从零时刻起，按相同采样间隔填写每拍有功，购电为正。",
    "properties": {
      "period_s": {"type": "number", "minimum": 1},
      "power_kw": {"type": "array", "minItems": 1, "items": {"type": "number"}}
    },
    "required": ["period_s", "power_kw"], "additionalProperties": false
  },
  "fields": [{"pointer": "/period_s", "unitCode": "s"}]
}
```

`fields` 指定参与接线的语义位置。编译器把对应位置的单一类型和闭区间上下界投影为 `valueType`、`min`、`max`，重复声明不一致会拒绝草稿。只有在每个合法值中都存在的字段才适合写入 `fields`。协议、对象、单位和方向由 RDF 契约约束。跨序列的时钟是否一致、是否满足守恒等由声明的领域程序核验。结构合格本身不能支持这些结论。

`discover` 的每个候选给出 `effect` 和 `usage`。在 `usage.inputs`、`usage.outputs` 中按本地名查看结构和位置规则，在 `ports` 中核对语义约束。`usage.examples` 按固定案例列出 `case`、`basis` 和 `inputs`。将 `inputs` 中某个完整引用交给 `blob`，解码 `data_base64` 后即可看原件。案例和结构里的 `default` 都不会自动填入目标。实际采用的缺省规则应由明确声明的供应或固定实现给出，如允许显式结算价优先的 `preferGiven`。`no_input_schema` 表示有输入尚缺机器可核对的结构。

应用中可用 `usage.check_inputs(facts, component, values)` 逐个检查本地名对应的具体输入。`usage.issues(port)` 列出缺项，传入 `value` 则核对该值，显式 `null` 与未提供分别处理。探索和运行均通过 `material_values.point_port` 检查结构。错误里 `pointer` 定位实际值，`keyword` 指明约束，`schema_pointer` 在可用时定位声明。`/power_kw/2` 表示第三拍。示例和反例见[使用契约测试](../../tests/knowledge/test_usage.py)。

也可从 `from_plan` 或 `from_receipt` 提炼组件，明确开放的事实、方法或实现位置，查看固定依据与复核责任。原计划和原判断保持不变，无法随新情境沿用的证明须重新核对。

## 正式收录

| 环节 | 要留下什么 |
| --- | --- |
| 工程登记 | `publish` 提交 `kind: "knowledge"` 和 `document` 或 `file`，固定不可变图及材料身份。未收录也能在当前工程查找和验证。 |
| 预览 | `admit` 提交 `graph` 和 `preview: true`。阅读 `reuse_candidates` 的具体修订、命中项和输入输出及范围比较；`review` 固定修订及这次比较结果。 |
| 决定 | `decision.author` 填作者的绝对 IRI，`choice` 取 `create`、`revise`、`refine`、`compose`、`replace` 或 `complement`。`reason` 写为什么选它，`boundary` 写什么条件下可用及常见误用，`evidence_limits` 写还需补什么证据。 |
| 正式收录 | 再向 `admit` 提交同一 `graph`、原样返回的 `review` 和完整 `decision`。收到 `review_changed` 时先核对新差异。决定独立保存在清单中，收录不改变知识图的摘要。 |
| 后续演化 | 在新版本中更新主张、适用范围、端口或实现，保留所依据的材料和先前修订的身份。可用 `n:refines`、`n:replaces`、`n:complements` 或 `n:member` 说明与已有组件的关系。需停用某修订时，用 `disposition` 记录原因，`impact` 查受影响的计划与执行。 |

收录通过 `library_files` 列出文件库中的相对路径。交付修订时，将清单和对应文件一起交给接收者。[文件库规范](file-library.md) · [作者决定](../../src/noema/file_library.py) · [候选比较](../../src/noema/library_graph.py)

## 组合和融合怎样署名

组合可以引用已有组件，流程用 `Invoke` 明确调用。融合实现可以通过一次实际调用兑现多项贡献。在选中的实现（自带入口时为组件）上，用 `n:coverage` 指向映射节点。用 `n:component`、`n:componentGraph` 和 `n:claim` 逐项指定被覆盖的组件、修订图和主张。

每项映射至少列出成员修订已声明的一条主张。一个联合求解器可以直接交付总结果。若中间读数仅供下一项使用，用下列关系声明内部连接，无须落盘一份中间报告：

```turtle
:solver n:coverage :measure, :summarize ; n:internalBinding [
    n:fromCoverage :measure ; n:sourcePort :reading ;
    n:toCoverage :summarize ; n:targetPort :sample ] .
```

两端口分别在各自映射的修订里解析。内核检查类型、单位、对象和数值边界。内部传递只适用于信息；需消耗或独占的资源、未连接的接口、仍要对外交付的量及其约束必须保留。核查同时纳入成员要求的副作用与必过检查。若同一检查承担多项责任，用 `n:coverage` 逐项指定。只有实际发生的调用才有执行记录。[联合实现测试](../../tests/planning/test_joint_implementation.py) · [证据与评估](evidence-and-assessment.md)

## 如何判断复用有效

选一个未参与制作的新任务，在相同交付条件和独立判据下比较。分别记录已有知识的查找与调用、新组件制作、组件外建模与实现、接线、验证、返工及无法归类的成本。区分读过、改写、直接执行和只用了通用运行器。先核对交付质量，再列出扣除制件后仍然手写的重复工作、新问题特有的工作和未测项。调用次数或单次计时不能替代这份对照。

## 移交离线知识包

把要交付的评估图、执行图或计划图的 IRI 放进 `export-bundle.roots`，选择尚不存在的目标目录。目录里的 `manifest.json` 列出根图、依赖图、图摘要、固定本体模块及原始材料的摘要；`graphs/` 和 `objects/` 分别保存图和材料。将整个目录复制给装有同一固定本体模块的工作区，用 `import-bundle` 校验依赖闭包、模块、图身份、登记信息和材料字节。成功后可用 `inspect` 复查判断、用 `blob` 取回原件。重复导入相同内容保持幂等。导入回执说明交付内容通过完整性校验，原判断的适用范围随包保留。[离线包实现](../../src/noema/bundle.py) · [离线移交测试](../../tests/knowledge/test_knowledge_bundle.py)
