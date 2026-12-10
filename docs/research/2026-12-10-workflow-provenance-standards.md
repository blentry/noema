# 工作流执行图、组合与溯源标准

截至 2026-12-10，最贴近 Noema 执行面的组合是 **CWL 1.2.1** 描述可执行工作流，**W3C PROV-O** 表达通用活动与来源关系，**Workflow Run RO-Crate 0.6.0** 打包工作流定义、运行记录和产物。**CWLProv 0.6.0** 展示如何把 CWL 运行细节编码为 PROV 与研究对象，但它仍是项目维护的非正式 profile。它们各自解决“怎么描述步骤”“怎样表示发生过什么”“怎样随结果一起交付证据”，没有一个标准单独提供 Noema 所需的完整语义核查、检查验收与可恢复执行状态。

## 版本与标准状态

| 标准 | 截至日期的版本 | 负责的部分 | 一手来源 |
| --- | --- | --- | --- |
| W3C PROV-O | W3C Recommendation，2013-04-30 | 以 Entity、Activity、Agent 及其关系表示来源，可扩展领域术语 | [PROV-O 规范首页与状态](https://www.w3.org/TR/2013/REC-prov-o-20130430/) |
| CWL | 1.2.1；文档仍写 `cwlVersion: v1.2` | 工作流及工具定义、参数类型、依赖图、执行要求 | [CWL 1.2.1 Workflow 规范](https://www.commonwl.org/v1.2/Workflow.html) · [1.2.1 发布记录](https://github.com/common-workflow-language/cwl-v1.2/releases) |
| SysML | OMG 正式规范 2.0；2.1 Beta 2 在 RTF 流程中 | 系统、部件、行为和关系的模型语义 | [SysML 2.0 规范页面](https://www.omg.org/spec/SysML/About-SysML/) · [2.1 Beta 2 发布说明](https://github.com/Systems-Modeling/SysML-v2-Release/releases) |
| RO-Crate | 1.3，2026-06-22 发布，社区 Recommendation | 以 `ro-crate-metadata.json` 描述文件包、上下文实体与关联 | [RO-Crate 1.3 规范](https://www.researchobject.org/ro-crate/specification/1.3/index.html) |
| Workflow Run RO-Crate | 0.6（0.6.0 发布，2026-09-07） | Process、Workflow 和 Provenance Run 三个 profile，分别描述工具运行、工作流运行和步骤级细节 | [Workflow Run 0.6](https://w3id.org/ro/wfrun/workflow/0.6) · [Provenance Run 0.6](https://w3id.org/ro/wfrun/provenance/0.6) · [发布记录](https://github.com/ResearchObject/workflow-run-crate/releases) |
| CWLProv | 最新已发布版本 0.6.0 | CWL 执行证据的 BagIt、Research Object 和 PROV 编码约定 | [CWLProv 0.6.0 发布说明](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0) · [0.6.0 永久标识](https://w3id.org/cwl/prov/0.6.0) |

CWL 1.3.0-dev1 是当前开发规范，尚非稳定版。它新增 Loop 及循环子工作流构造。本文以稳定的 1.2.1 描述可互操作的现行 CWL 能力。[CWL 1.3.0-dev1 规范](https://w3id.org/cwl/v1.3.0-dev1)

CWLProv 仓库把自身称为 informal profile。最新发布说明列出 0.6.0，并说该版调整日志目录和输入文件快照策略。[CWLProv 0.6.0 发布说明](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0)

## 标准覆盖的模型

### CWL 描述可执行的组合图

CWL 的 Workflow 是带有输入输出参数和步骤的流程。步骤的 `run` 指向一个 `CommandLineTool`、另一个 `Workflow` 或其他过程定义，步骤参数把上游值连到下游端口。执行依赖由这些数据连接确定。无依赖的步骤可并发执行。`SubworkflowFeatureRequirement` 明确要求运行平台支持嵌套工作流。散布功能可将数组输入拆成互相独立的步骤任务。[CWL 1.2.1 §3.1、§4、§4.3、§4.3.14](https://www.commonwl.org/v1.2/Workflow.html#Workflow)

CWL 也定义工作流级、步骤级及工具级输入输出的类型与数据结构。文件端口可以标注格式，复合记录可以有字段。它主要解决运行时数据如何传递和校验，类型本身不等于领域语义、单位或科学适用条件。[CWL 1.2.1 §4.1、§4.2、§4.3](https://www.commonwl.org/v1.2/Workflow.html#WorkflowInputParameter)

CWL 的执行模型把“过程”定义为接收输入、计算并产生输出的单位。它明确将运行平台和实际硬件、软件环境作为不同对象描述，并允许平台只实现命令行工具描述部分。故而一份合法 CWL 工作流不能自动证明所有平台支持它的每项能力。[CWL 1.2.1 §2.1、§3.1、§3.3](https://www.commonwl.org/v1.2/Workflow.html#ExecutionModel)

CWL 标准定义步骤如何连接和运行，不定义把若干实现源码融合为一个实现、跨组件机械整体优化或从效果上证明融合等价性的算法。若“实现融合”指减少边界调用或合并算子，这属于工具、引擎或具体实现的优化职责。Noema 的架构文档也将代码融合和机械整体优化归于相应实现与工具。[CWL 1.2.1 执行模型](https://www.commonwl.org/v1.2/Workflow.html#ExecutionModel) · [Noema 提案与核查](../architecture/planning-and-composition.md)

### PROV 记录执行来源

PROV-O 用 `prov:Activity` 表示一段时间内使用或生成实体的活动，用 `prov:Entity` 表示数据或其他事物，用 `prov:Agent` 表示对活动或实体负有责任的主体。`prov:used`、`prov:wasGeneratedBy`、`prov:wasAssociatedWith`、`prov:wasInformedBy` 和 `prov:wasDerivedFrom` 可以构成工作流运行、输入、步骤与输出之间的来源链。`prov:Plan` 可作为活动执行所依据的计划实体。[PROV-O §3.1–3.3、术语索引](https://www.w3.org/TR/2013/REC-prov-o-20130430/#description-starting-point-terms)

PROV 的 Plan 是一个通用实体类型。规范没有规定计划必须以什么结构表示、包含哪些步骤或如何执行。PROV 适合作为通用溯源层，工作流图的可执行语义需要由 CWL 等专门格式提供。[PROV-O `prov:Plan`](https://www.w3.org/TR/2013/REC-prov-o-20130430/#term-plan)

### RO-Crate 封装计划、运行和文件

Workflow Run Crate 0.6 将主工作流定义为 `ComputationalWorkflow`，并把一次实际运行描述为 `CreateAction`。工作流输入输出槽可用 `FormalParameter` 表示，实际运行的对象与结果关联到这些槽。Provenance Run Crate 0.6 可进一步表示步骤定义、步骤执行、工具执行和中间产物，并递归表示子工作流。规范明确区分事前的工作流定义和事后的运行记录。[Workflow Run Crate 0.6 §Overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/workflow_run_crate/) · [Provenance Run Crate 0.6 §Overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/provenance_run_crate/)

RO-Crate 是文件与元数据的交付包装，不负责执行。Workflow Run profile 将工作流引擎作为运行实体的背景，而步骤级过程细节可选用 Provenance Run profile。包内记录参数和输入输出有助于重建上下文，但 profile 本身不保证程序确定性、环境完全固定或结果正确。[RO-Crate 1.3 §结构、数据实体与来源](https://www.researchobject.org/ro-crate/specification/1.3/index.html) · [Workflow Run Crate 0.6 §Overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/workflow_run_crate/)

### CWLProv 把 CWL 步骤映射到来源链

CWLProv 的 PROV profile 用 `wfprov:WorkflowRun` 表示顶层工作流执行，以 `wfprov:ProcessRun` 表示步骤执行，并用 `prov:Plan`、`prov:used`、`prov:wasGeneratedBy` 和关联关系链接定义、工具、输入与输出。运行包可包含 CWL 源文件、主作业输入、文件数据、校验值、运行日志和 PROV 表示。其约定允许为嵌套工作流单独保存追溯文件，并从父步骤记录链接过去。[CWLProv PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [CWLProv BagIt profile](https://github.com/common-workflow-language/cwlprov/blob/main/bagit.md)

CWLProv 是衔接 CWL 与 PROV 的实现级范例，不是 W3C Recommendation。仓库当前 profile 的例子仍把永久标识写作 0.4.0，尽管发布页已将 0.6.0 标为最新版本。实现时应固定实际采用的 profile 版本和具体序列化约定。CWLProv 文件可以加强可核查性，但恢复执行、计划接受状态与检查结论仍需由更上层的运行模型定义。[CWLProv 0.6.0 发布页](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0) · [当前仓库 PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md)

### SysML v2 描述组合模型，运行记录另有一层

本体中的部件关系还要按实体类别解释。BFO 2020 将持续体部件与发生体部件分开建模，例如 `has continuant part` 描述持续体之间的结构部件关系，`has occurrent part` 描述发生体之间的组成关系。它们回答“哪些实体是某个实体的部分”，不声明这些部分构成了可执行步骤序列，也不记录某次运行。[BFO 2020 OWL 2 核心本体中的 `has continuant part` 与 `has occurrent part`](https://github.com/BFO-ontology/BFO-2020/blob/master/21838-2/owl/bfo-core.ttl)

SysML v2 的定义（definition）负责分类，使用（usage）把定义放进具体上下文。Part Definition 描述系统或组件类别，Part Usage 可嵌套成系统部件树。Composite usage 表示组成实例属于包含实例的结构，定义了结构与生命周期语义。Part 可处在逻辑或具体实现等不同抽象层级。[SysML 2.0 §7.6.1、§7.6.3、§7.11.1](https://www.omg.org/spec/SysML/2.0/Language/PDF)

Action Definition 和 Action Usage 描述随时间发生的行为，参数可表示输入与输出，嵌套 action usage 可形成子动作树。Perform Action Usage 可以声明某个 part 在其生命周期内执行某个动作，也可以表示一个 action 调用另一个 action。[SysML 2.0 §7.17.1](https://www.omg.org/spec/SysML/2.0/Language/PDF)

这些是有正式语义的系统与行为模型。某个 Part Usage 树和动作定义本身仍表达模型内容；要证明某次具体执行确已发生，还需要把模型/实现修订关联到一条实际运行记录和实际输入输出。SysML 2.0 的语言规范没有规定这种运行记录必须如何生成或映射到来源追踪格式。这里的边界判断是从 SysML 模型元素定义和 PROV 运行记录模型归纳得出。[SysML 2.0 §7.6、§7.11、§7.17](https://www.omg.org/spec/SysML/2.0/Language/PDF) · [PROV-O Activity、Plan 与 hadPlan](https://www.w3.org/TR/2013/REC-prov-o-20130430/#term-plan)

## 放到 Noema 的边界上

| Noema 关注点 | 标准可提供的部分 | 仍由 Noema 定义的部分 |
| --- | --- | --- |
| 将多个工具组成实现 | CWL 的有向依赖图、步骤输入输出、子工作流与散布执行，可成为一个固定实现内部的执行图 | Noema 计划的目标覆盖、组件修订与端口核查和领域类型见证 |
| 把实现嵌进更大流程 | CWL 可作为一个 `Bound` 所调用的工作流实现；Noema 的复合组件也可以声明自己的外层步骤并调用子组件 | 跨组件的计划序列、条件分支、验收状态与多阶段交接 |
| 识别某次执行 | PROV 的 Activity/Entity 关系和 RO-Crate 的 CreateAction 可表示一次执行及输入、输出 | Noema 执行 IRI、固定计划与依赖摘要、恢复检查点、动作幂等键、恢复策略 |
| 提交执行证据 | CWLProv 或 RO-Crate 可以打包工作流源、运行上下文、文件、校验值和步骤来源 | 结果检查的判定方法、证据适用范围、接受或拒绝结论 |
| 复现计算 | CWL 的类型化参数和运行要求、RO-Crate 的输入输出封装、PROV 的来源关系有助于重建运行上下文 | 固定引擎与实现版本、环境和依赖摘要、科学依据、可重复性测试及恢复行为 |

这些对应是对规范职责的归纳。Noema 当前文档把 `Bound` 作为外层已核查路线中的本地或 CWL 实现入口，另由 Noema 保存计划摘要、执行 IRI、检查点、动作回执和验收结果。这一边界能避免把一个 CWL 子流程误当成整个计划或验收机制。[Noema 执行与恢复](../architecture/execution-and-recovery.md) · [Noema 提案与核查](../architecture/planning-and-composition.md)

若多个子实现被融合成一个可执行产物，建议保留复合组件定义到融合实现修订的稳定关联，并记录使用该实现的实际运行。可将计划或复合定义作为 PROV `Plan`，通过 qualified association 的 `hadPlan` 链接到运行 `Activity`，把融合二进制、脚本或工作流作为带摘要的实现实体，运行再关联实际输入和输出。若融合引擎没有产生内部步骤追踪，就以这一条实际 Activity 记录运行；只有在子活动确实被观测并记录时，才展开子步骤记录。这个记录策略是根据 PROV 对 Activity、Entity、Plan 的区分，以及 CWLProv 对工作流定义和实际步骤活动的链接方式作出的工程推断。[PROV-O §3.1、`prov:hadPlan`](https://www.w3.org/TR/2013/REC-prov-o-20130430/#term-plan) · [CWLProv 工作流与步骤运行记录](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [Noema 组件组合](../architecture/planning-and-composition.md)

Noema 把上述区分落实在组件覆盖映射上。每个映射固定被覆盖的组件、修订图和主张；进入融合实现的那次 `Invoke` 记录映射，检查证据再引用对应映射。Noema 离线知识包按根图收集命名图、固定本体模块身份与原始字节，其清单格式见[组件作者指南](../architecture/knowledge-and-reuse.md)。

## 可复现性的证据边界

CWL 可以固定工具定义、参数结构和运行时要求，但规范承认运行环境包括硬件、操作系统、软件运行库、包和数据。运行平台仍负责实际调度与搭建环境。因而应保存具体引擎版本、软件与容器的不可变标识、输入内容摘要及运行参数，而不能只保存 CWL 文档。CWL 的 `WorkReuse` 也明确建立在“同代码和输入会产生相同结果”的假设上，并允许关闭复用以应对假设不成立的工具。[CWL 1.2.1 §3.1、§4.3.10–4.3.11](https://www.commonwl.org/v1.2/Workflow.html#WorkReuse)

RO-Crate 与 CWLProv 提供可移交的来源记录和文件包。它们能说明某输出来自哪个已记录的运行和输入，却不能仅凭来源图断定科学结果正确或一次外部副作用确实成功。后者需有独立检查证据和动作回执。[CWLProv PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [Noema 证据与评估](../architecture/evidence-and-assessment.md)

## 结论

最直接的互操作分工是让 CWL 承载某个实现内部的可执行子图，让 Noema 继续负责外层的目标、计划核查、恢复和验收，再把 CWLProv 或 Workflow Run RO-Crate 作为一次执行的可移交来源包。PROV 提供两层之间通用的活动和数据来源关系。关键区别在于，CWL 说明怎么运行，PROV 说明发生过什么，RO-Crate 说明如何把定义与证据一起交付，Noema 决定这次执行是否满足工程目标。
