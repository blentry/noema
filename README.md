# 自主研发系统

系统围绕持续研究目标组织知识、构造候选、获取并解释证据，交付产物及依据，并积累能够服务后续研究的理论、模型和组合关系。外部调用方提交结构化目标；本工程负责科研核心。

## 当前进度

- **目标架构：**采用 MMT 实现作为公共语义结构与多基础知识内核；研究核心完整保存结果，研究方法开展构造、映射发现与评价，策略选择问题和路线。
- **单人约束已固化（2026-11-10）：**创作者、维护者和使用者为同一人，本地知识可直接编辑；当前不建设复杂版本管理、资源发布、多角色管理或全库自动更新。保留明确语义身份、实际研究依据、修改后不误用判断和一次完整保存，权威约定见[第2章](docs/architecture/02-constraints.md)。
- **创作与使用：**创作时可以投入专业定义和规则准备；使用时由系统承担查询、匹配、组合和评价，使用者只补充目标、偏好及不可推断的现实事实。首批能力与缺项处理见[阶段二规格](docs/architecture/interfaces/stage2-contract.md)。
- **设计能力：**公共语义资源共享绑定、替换、参数化和关系组合，语义视图明确原件解释；部分形式化知识可有条件参与；形式证明、方法支持与经验支持保留各自范围；资源发现与新用途评价形成完整链路。
- **选型依据：**现行公共语义架构依据一手资料、理论分析、手工推导和反例；2026-11-18 对整数证明后端做了局部 Lean 对照，不是对全栈作原型排名。对照支持保留 MMT 公共结构、按证明交付要求评估可重检后端。综合判断及重开条件见[架构路线复核](docs/research/2026-11-18-architecture-route-review.md)和[四份专题附记](docs/architecture/README.md#2026-11-18-路线复核)。
- **现有实现（2026-11-11）：**Python/SQLite v3 研究核心、原生 MMT-LF/Int/Bool Archive、逐次 JVM Worker、显式 setup、受限 QF-LIA/SyGuS/SymPy 方法、四步研究组织与同候选分批复评。CLI 数学输入以 MMT 原生正文为权威；旧 JSON 数学 DSL 不再作为 CLI 输入。
- **实现证据：**2026-11-12 最终完整回归227项通过，包含原有201项及阶段五专项26项；阶段四采用专项26项继续通过。wheel/sdist 构建、包数据与新模块静态检查通过。阶段五真实 CLI 及证据边界见[阶段五验收](docs/research/stage5-acceptance-2026-11-12.md)。固定 MMT v27.0.0 JAR 的 SHA-256 已核验；Java 17 下 Worker 编译、canonical LF closure 加载、类型/等式判断、大整数、受限翻译及真实研究流程已运行。见[阶段三验收](docs/research/stage3-acceptance-2026-11-11.md)。测试与运行记录支持声明范围内的实现行为，不是独立证明器验证。
- **阶段一、二设计已完成：**问题世界、覆盖/一致/不加码、局部假设、MMT-LF、首批方法及 Worker 契约继续作为依据。详见[阶段二规格](docs/architecture/interfaces/stage2-contract.md)。
- **阶段三实现：**公共结构运行时与首批研究链路已接通。显式 MMT query 使用实际源文件闭包；未提供的依赖报告为缺项。目标义务只在显式形式目标与输入域的已支持范围内建立，其他解释和额外要求保持开放。
- **实现边界：**支持同工作区整数函数的自动跨研究采用；不具备通用自然语言操作化、任意映射搜索或跨基础组合。QMT 发现与契约判断分离，共享对象不继承来源研究完成状态。
- **阶段四实现（2026-11-11）：**作者 MMT Archive 以原生 tag/link 和 QMT 发现，SQLite 研究成果由 Core 只读适配器纳入；检索命中不等于新用途成立。对存在性目标，一个经目标接受的已验证结果足以回答，多个有效结果保留为备选，不默认主张唯一或最优。详见[阶段四方向复核](docs/research/stage4-directional-reassessment.md)与[阶段四验收](docs/research/stage4-acceptance-2026-11-11.md)。最终 CLI 报告为 .kernal/stage4-acceptance-2026-11-11-release/report.json。
- **阶段五实现（2026-11-12）：**受限性质组合入口、原生细化规则检查、目标与义务记录、仿射组件综合、条件互补、方程求参、配方重绑定及单组件局部修复已接通；新增有总预算的 run，保留单步 advance、旧 CLI 和 SQLite v3。见[阶段五契约](docs/architecture/interfaces/stage5-contract.md)、[方向复核](docs/research/stage5-directional-reassessment.md)及[验收记录](docs/research/stage5-acceptance-2026-11-12.md)。
- **阶段六首批实现（2026-11-12）：**原生量种/单位/角色及仿射模型、精确坐标适配、全域模型偏差、协方差传播、有限CSV观测评价和跨研究再次采用已接通。最终完整回归281项通过（原有227项及阶段六54项，无跳过），五个真实CLI场景及wheel/sdist构建通过。科学范围与联网依据见[阶段六契约](docs/architecture/interfaces/stage6-contract.md)，运行证据见[阶段六验收](docs/research/stage6-acceptance-2026-11-12.md)。
- **阶段七首批闭环实现（2026-11-13）：**义务与诊断驱动的跨方法任务、精确OLS/WLS、有限残差可行性、原生模型独立检查、开发／留出用途隔离、同根材料补充、多轮旧要求复核及再次采用已接通。拟合来源和未评价参数不确定度保留到旧量入口；根接受与任务完成分开。完整回归315项通过（原有281项及阶段七34项，无跳过），12个公开CLI场景及wheel/sdist构建通过。见[方向与一手依据](docs/research/stage7-directional-reassessment.md)、[阶段七契约](docs/architecture/interfaces/stage7-contract.md)及[执行验收](docs/research/stage7-acceptance-2026-11-13.md)。
- **后续路线（2026-11-18调整）：**保留阶段八至十一的能力递进，按最新架构复核收紧每阶段的目标、前置条件和可证伪验收；不改变现行核心架构或把待建能力写成实现事实。详见[调整后的路线](#后续路线)和[综合评估](docs/research/2026-11-18-architecture-route-review.md)。
- **阶段八闭环验收（2026-11-18）**　有界规划根据方法声明追查输入依赖，从就绪路线中选择任务。已验收共享整数求参、换参后的局部配方修复、仿射拟合准则取舍与留出评价。完整回归 368 项通过，包括阶段八新增的 53 项。三个公开 CLI 场景通过跨进程恢复和只读查看验收。[阶段八契约](docs/architecture/interfaces/stage8-contract.md) · [理论依据](docs/research/stage8-planning-evidence.md) · [验收记录](docs/research/stage8-acceptance-2026-11-18.md)
- **阶段九闭环验收（2026-11-19）**　NIST Misra1a 两参数指数饱和模型贯通 MMT 类型化候选、SciPy 非线性最小二乘、渐近参数协方差、目标指定的仿射候选替换、固定分区残差诊断和子域再次采用。全量 14 行对 NIST 参数、标准差、RSS 及残差标准差的最大相对差小于 `5e-11`。公开 CLI 验收在跨进程恢复后以 10 次方法调用完成五项研究任务；完整回归 376 项通过。证据只限已发布数据与行分区，不声称计量溯源、预测覆盖或总体泛化。[阶段九契约](docs/architecture/interfaces/stage9-contract.md) · [理论与标准依据](docs/research/stage9-model-evidence.md) · [CLI 验收脚本](scripts/run_stage9_acceptance.py)
- **下一步**　进入阶段十，设计由未决证据义务触发的仿真与设备取证闭环，并明确执行状态、原始材料与恢复语义。
- **工作空间：**新工作区默认 .kernal/current；作者知识位于 .kernal/knowledge；旧 SQLite v2 和原报告保留归档。

项目进度及后续路线只在本文件维护。设计正文说明目标契约，执行记录保存其日期及范围内的实际事实。

## 阶段安排

前两阶段已完成设计，阶段三至阶段九已验收各自声明范围内的研究能力。阶段十至十一的具体科学契约和实施仍待推进。

| 阶段 | 主要工作 | 阶段产物 |
|---|---|---|
| 1．问题范围内的目标细化与知识组合（已完成设计） | 确立目标保真、query 驱动组合、局部假设与依据责任 | [阶段一理论依据](docs/research/problem-scoped-composition-evidence.md)及架构正文 |
| 2．首批语义与 Interface 设计（已完成设计） | 确定 foundation、理论组织、研究对象、方法、MMT 调用及轻量研究记录 | [阶段二可实施规格](docs/architecture/interfaces/stage2-contract.md) |
| 3．公共内核与研究流程实现（首批实现） | 接入 MMT、共享结构及判断能力，衔接科学方法与完整保存 | 使用公共语义资源完成研究的本地核心 |
| 4．自动跨研究采用（整数函数闭环已实现） | 资源发现、语义匹配、适用性检查、已有成果采用及回接 | 新研究利用已有成果，无需用户手工提供全部资源引用和步骤 |
| 5．自主研究能力扩展（受限整数范围已实现） | 目标义务、仿射映射、无环组合、条件分支、路线选择与配方修复 | 有预算的自主推进、原目标接受及可继续的研究依据 |
| 6．知识与证据范围扩展（首批闭环实现） | 原生量模型、单位适配、确定性近似、仿射协方差与有限经验评价 | 科学范围扩展与再次采用，各类条件和依据保持原义 |
| 7．跨方法的模型修订闭环（首批闭环实现） | 从评价不足形成求参或修订问题，衔接模型构造、独立评价与新用途检查 | 受限正向仿射范围内，无需人工编排的修订、同根继续和再次采用 |
| 8．由义务驱动的研究规划（已验收） | 有界 AND/OR 规划、共享参数、局部修复、方法准则取舍与材料用途检查 | 可恢复的研究记录，含每个必要分支、结果消费者及原目标接受依据 |
| 9．任务牵引的科学模型与证据（Misra1a 首批闭环已验收） | 选择一个确有需求、超出现有仿射范围的模型任务；先处理适用域、测量误差、参数不确定度和材料用途，不预建所有模型族 | 至少一个模型从形成到评价、修订和再次采用闭环；主张及支持范围可解释 |
| 10．由信息需求触发的仿真与实验（待设计） | 判断哪种观测能区分候选，再安排仿真或设备采集；记录执行条件、原始材料、恢复状态及处理过程 | 至少一个仿真和一个实际设备场景由缺证触发，材料回接判断并导致有依据的接受、修订或停止 |
| 11．连续跨领域研究验收（待设计） | 用多个连续的新目标检验早期成果在相关领域的发现、重新评价和复用；明确实际建立的语义桥及仍缺的能力 | 后续研究利用前序成果但不继承其完成状态，形成新的、有范围的新用途判断；不宣称普遍跨领域智能 |

复杂管理功能不列为这些阶段的前置任务。源码当前具备的版本化保存是实现事实，不要求使用者维护版本或执行发布。

## 后续路线

路线于2026-11-18根据外部理论、标准及 Noema 实际实现的交叉审视调整。递进仍是：能够组织研究 → 能够回答更广的科学主张 → 能够因缺证而主动取证 → 能够跨领域持续复用。每阶段交付一条边界明确、可恢复、可复用的研究链；阶段数量和测试数量不换算为整体愿景完成率。综合理由和原始来源见[路线复核](docs/research/2026-11-18-architecture-route-review.md)及其专题附记。

路线确定目标、完成判据和优先关系；具体研究对象、方法选择、科学前提、支持片段及 Interface 需在实施前依据一手资料和理论推导细化为阶段契约。运行验收核对实现是否符合契约。研究报告提供依据和建议；根 README 是阶段状态与路线的权威入口。

### 阶段七：跨方法的模型修订闭环

**目标与范围：**优先完成受限测量模型的自主求参／修订—独立评价—再次采用。给定对象、环境、量端口、工作域、建模材料及独立评价材料，系统发现并评价已有模型；发现不足时形成求参或修订问题，在允许的模型族内生成新模型，再评价并保存。复用现有量语义、材料记录、评价和采用能力，增加有明确前提的参数估计／修订方法。

**架构工作：**由这条实际研究链提取任务、义务、方法输入、结果回接、接受与停止的共同协作接口；各方法保留自己的科学判断规则。同步完善原始目标到结构化要求的解释交接，区分专业能力缺口、材料缺失和只能由使用者确认的现实事实。

**完成判据：**

1. 使用者提交目标与材料后，无需指定提供方、映射或求参／适配／评价顺序。
2. 至少一个已有模型评价不合格的场景，由系统形成并执行后续研究，得到经重新评价接受的新模型；不能继续的场景保留义务并说明停止原因。
3. 全程保持原目标的域、容差及证据要求；建模与评价材料的用途、已知重用关系及参考量不确定度前提可追溯。
4. 新模型能被后续研究自动发现并建立新用途判断；中断、预算不足和保存失败后能够按完整记录继续，旧记录保持原义。

估计方法按数据误差、模型方向及用途确定；模型形成与验证支持分别评价。若任务需要反向标定或参数不确定度，须另行明确其可定义性、域及依赖条件。

### 阶段八：问题驱动的知识组合与研究规划

**目标与范围：**把阶段七已验证的跨方法协作从课题专用流程提升为有界、按义务驱动的规划能力。方法说明自己需要什么输入、能处理哪些未决要求、可能给出何种结果及其前提。系统据此组成共同必要的子任务与备选路线，维护共享参数和结果依赖，并依据反例、缺项和局部假设调整计划。具体领域配方仍可作为快捷方案，但不应成为新组合的唯一入口。

**完成判据：**

1. 对作者没有预先编排的新目标，系统只依赖已有知识、方法能力和结构化目标，就能提出有界计划；不要求使用者挑选专业方法或步骤。
2. 验收至少覆盖共享未知量的共同子目标、两个互为备选的路线、局部反例以及信息不足的欠定分支。局部路线失败不能被提升为全局无解；互不支配的有效结果不被强行排成唯一赢家。
3. 每个任务的选择理由、实际输入、结果消费者、前提和失败影响范围均可追溯。重启后能够从已保存研究继续，不重复或丢失已确认的材料用途。
4. 新方法若符合既有能力契约，可参与新组合；不得仅为某一种新路线向通用 Core 添加专用分支。新增基本科学概念仍由创作阶段给出有依据的定义。
5. 最终候选由独立根检查对照原目标、目标解释及可接受证据；子任务完成、搜索停止或产物可执行都不单独构成根目标满足。

搜索边界由代表任务和运行预算明确。初期不承诺通用规划、全局最优或穷尽所有组合。

**验收结果（2026-11-18）**　整数研究可恢复联合求参结果，按解释分支绑定实际输入，并对最终源码作独立检查。换参和组件失效后可依据反例修复配方。有限仿射研究保留平方损失与最大残差之间的取舍，以新的留出材料核对冻结候选。详见[执行记录](docs/research/stage8-acceptance-2026-11-18.md)。

### 阶段九：科学模型与证据能力扩展

**目标与范围：**从阶段八或现实研究中选一个需要超出现有仿射范围的代表问题，按其主张确定所需模型、数值方法和证据能力。优先把一条科学链做扎实，而不是同时实现多变量、非线性、动态模型及所有不确定度方法。

| 子方向 | 需建立的能力与责任 |
|---|---|
| 模型扩展 | 至少一种实际需要的非仿射模型族；明确量、对象、输入域、环境及求解前提 |
| 误差与不确定度 | 依任务区分已知误差界、估计参数不确定度、相关性、概率模型及覆盖解释；不把固定点估计的传播说成总不确定度 |
| 材料评价 | 分别说明用于构造、模型选择、独立评价或预测的材料，以及模型检查与现实适用性之间还缺什么依据 |
| 数值实现 | 仅在交付程序确有要求时，核对舍入、稳定性、时间步长和实现误差 |

**完成判据：**至少一个超出现有仿射范围的任务贯通构造、评价、修订和再次采用；对该任务所需的数值误差、不确定度和经验判断分别说明前提、主张及证据范围。对候选主张设计反例或诊断，证明验收能在条件不满足时保持开放。以已核查参考值测试计算方法，不把参考数据测试冒充现实设备验证。未进入代表任务的模型族继续标为未支持。

**验收结果（2026-11-19）**　阶段九以 NIST/ITL StRD Misra1a 为代表任务，固定 SciPy 1.18.1 和解析 Jacobian，参数协方差按声明的独立同分布正态响应误差模型计算。MMT 保存 `estimated` 有理数名义参数及有类型指数模型；独立数值任务复现全量 NIST 认证参考。阶段九验收脚本通过 7/7 分区、目标指定的仿射候选替换、分区残差诊断、固定子域再次采用、跨进程恢复和只读检查。未提供的单位、参考量不确定度、现实校准链、预测覆盖及总体泛化保持为未建立主张。见[阶段九契约](docs/architecture/interfaces/stage9-contract.md)、[来源和推导](docs/research/stage9-model-evidence.md)。

### 阶段十：主动获取证据的研究闭环

**目标与范围：**根据未决义务确定什么新证据能区分候选，再选择仿真或实际设备。默认先用仿真检查可验证的模型推论和执行安排；若仿真假设无法区分候选而设备观测可以，允许该问题优先实验。研究链为：证据缺口 → 候选差异 → 可辨识的执行条件 → 执行 → 保存原始材料 → 评价 → 修订或有依据地停止。每次实验须在调用方授权的设备与操作边界内运行。

**完成判据：**

1. 一个仿真场景和一个设备场景都从明确的未决问题触发，记录为何选择该执行、预期区分哪些候选，以及哪些条件会让结果无效或不具辨别力。
2. 保存可重读的原始输出、实际输入、运行／采集条件和逐步数据处理关系。仿真数据不能被标成现实观测；同一采集的切片或重复分析不能伪装成独立新样本。
3. 中断后能辨别尚未执行、已执行待取回、已取回待评价等状态，避免把一次物理动作或一份材料错误重复计数。
4. 新证据能支持、反驳或限制一个具体候选，并触发模型修订、路线改变或有依据的停止。仅调用设备、读出文件或生成图表不算闭环。

本阶段只需满足所选场景依赖的模型和证据方法，不等待阶段九所有模型方向完成。进入不可再取得的设备数据前，须先通过数据库与材料共同备份、异地恢复和摘要核对演练。

### 阶段十一：跨领域持续研究与知识演化

**目标与范围：**用至少两个有明确联系的领域和多个连续新目标，检验前面阶段形成的能力是否能组合使用。领域组合由真实研究任务选取。跨领域使用时说明概念如何对应、成立条件及证据能传递到什么范围；只有实际采用不同逻辑基础时，才增加相应翻译和性质保持义务。

**完成判据：**

1. 至少三个连续的新目标中，后续目标自动发现并考虑前序研究的产物、条件或失败原因；每次都针对新用途建立独立判断，不继承旧研究的完成状态。
2. 至少一次跨领域知识组合和一次此前未预编排的多步骤研究；保存必要映射、目标对应、证据来源与局部假设。
3. 内容修改后旧记录不改义；新内容需新判断。新材料使判断变化时，保留先前结论及其当时范围。
4. 报告只声称实际通过验收的领域联系和能力，列明仍由作者补充定义、由使用者澄清或尚未支持的事项。

### 推进依赖与贯穿要求

阶段九可以直接使用已验收的阶段八规划接口。阶段十按所选任务需要的模型和证据能力推进，阶段十一通过连续任务检验跨领域复用。

以下要求贯穿各阶段，并进入相应验收：

- **低人工使用：**持续完善目标解释交接、材料补充、业务澄清和结果说明；使用者提供目标、偏好及不可推断的现实事实，系统承担专业匹配与方法安排。
- **科学正确性：**检查覆盖、一致、不加码，保留条件传递、证据类型与支持范围；新用途重新评价，执行结束不自动表示目标满足。
- **人工介入可见：**记录每次人工补充属于业务事实／偏好、材料提供还是专业知识创作；不以少问问题为目标，避免把系统不知道的现实事实伪装成已知。
- **工程可持续性：**沿用 MMT 公共语义、Core 统一保存及本地持久化职责。先验证一次完整备份恢复；仅由真实研究链和可重复测得的规模负担驱动存储、执行或索引调整。单人本地及轻量管理约束继续成立。
- **技术替换门槛：**证明后端只在形式证明是实际验收要求时接入；HTN／约束规划只在代表用例显示简单协调会漏掉合法解时评估；外部工作流服务只在长作业或跨机恢复成为现实需求时评估。新工具不改变各领域证据含义和根目标接受责任。

## 本地实现使用

环境：Linux/WSL、Python 3.12、Java 17；cvc5 1.4.2 和 SymPy 1.14.0 由 uv.lock 固定。setup 从官方来源获取并校验 MMT/sbt，编译 Worker，并做实际加载自检；运行命令不联网。

    uv sync
    uv run kernal setup
    uv run kernal submit --input examples/native_clamp.json

将返回的 study_ref 用于 advance；budget 含 max_method_calls 和 method_timeout_ms，每次推进执行至多一个方法步骤。组织示例需要四次推进。inspect 接收精确对象/状态 ref，使用只读数据库，不运行方法。

新输入示例：

- [函数构造](examples/native_clamp.json)
- [单变量方程](examples/native_equation.json)
- [函数与方程组织](examples/native_organized_clamp.json)
- [条件候选](examples/native_identity.json)：后续 advance 用 condition_checks 列出原候选所声明的条件 URI，分批补证保持候选身份。

作者使用标准 MMT Archive 的 META-INF/MANIFEST.MF 和 source/ 文件。JSON query 引用 theory、命名定义和实际源列表；完整规格由 MMT 解析。源码和 Archive manifest 随研究冻结，因此作者修改文件后，已有研究仍按已保存内容解释。新研究或重新提交 query 采用新字节。

    uv run kernal setup --offline
    uv run python -m unittest discover -s tests -q
    uv run python scripts/run_stage3_acceptance.py --data-dir .kernal/stage3-new-run

验收脚本要求全新目录，以保留已有报告。2026-11-11 的最终记录见 .kernal/stage3-acceptance-2026-11-11-complete/report.json。历史 examples 中未带 native_ 前缀的 JSON 仅供旧原型内部回归；新 CLI 会拒绝其数学 AST。

## 自动采用已有函数

    uv run kernal setup --offline
    uv run kernal --knowledge-dir examples/knowledge submit --input examples/native_adopt_clamp.json

对返回的 study_ref 继续 advance，并保持相同 --knowledge-dir；目标无需提供来源 URI 或参数映射。示例目标独立表达 [3,7] 截断性质。默认作者 Archive 为 .kernal/knowledge；当前数据库中的原生函数成果也自动参与发现。取得一个满足全部必要义务的结果即可回答，条件不明或搜索未完分别报告。派生结果保留实际来源与条件，并能再次被研究采用。

    uv run python scripts/run_stage4_acceptance.py --data-dir .kernal/stage4-new-run

接口与边界见[阶段四契约](docs/architecture/interfaces/stage4-contract.md)，实际运行见[阶段四验收](docs/research/stage4-acceptance-2026-11-11.md)。不支持的作者契约、缺失依赖或内容冲突保留诊断；不从名称、搜索结果或来源完成状态推断适用性。

## 架构与理论依据

- [架构导航](docs/architecture/README.md)
- [愿景与目标](docs/architecture/01-introduction-and-goals.md)
- [总体策略](docs/architecture/04-solution-strategy.md)
- [Module 与 Interface](docs/architecture/05-building-block-view.md)
- [研究过程](docs/architecture/06-runtime-view.md)
- [公共语义与知识操作](docs/architecture/08-crosscutting-concepts.md)
- [当前架构决策](docs/architecture/09-architectural-decisions.md)
- [理论推导与选择](docs/research/semantic-interoperability-reassessment.md)
- [2026-11-18 架构与技术路线复核](docs/research/2026-11-18-architecture-route-review.md)
- [MMT、DOL 与公共表示的一手证据](docs/research/semantic-foundations-evidence.md)
- [契约、依据与科学角色的一手证据](docs/research/contracts-and-evidence-semantics.md)
- [目标细化与问题驱动组合的一手理论依据](docs/research/problem-scoped-composition-evidence.md)
- [阶段四跨研究采用的方向性复核](docs/research/stage4-directional-reassessment.md)
- [阶段二语义与 Interface 契约](docs/architecture/interfaces/stage2-contract.md)

## 执行记录

- [整数函数与方程](docs/research/real-acceptance-2026-11-06.md)
- [参数化研究组织](docs/research/organization-acceptance-2026-11-06.md)
- [条件补证与同成果评价](docs/research/reassessment-acceptance-2026-11-06.md)

相关运行材料保存在本地 .kernal 目录。旧报告保持其原日期和范围；本轮新增源码、原生示例、测试与阶段三报告。

- [MMT 原生研究执行记录](docs/research/stage3-acceptance-2026-11-11.md)
- [阶段三实现依据](docs/research/stage3-implementation-evidence.md)

- [自动跨研究函数采用执行记录](docs/research/stage4-acceptance-2026-11-11.md)

## 自主目标与预算运行

使用者通过性质引用及参数表达目标，不需要选择构造、采用或组合步骤。数学性质与规则由作者 MMT 定义。新示例：

- [性质组合的截断函数](examples/autonomous_clamp.json)
- [方程确定参数](examples/autonomous_equation_clamp.json)
- [条件与互补分支的绝对值](examples/autonomous_absolute.json)

    uv run kernal setup --offline
    uv run kernal --knowledge-dir examples/knowledge submit --input examples/autonomous_clamp.json

将返回的 study_ref 写入请求，例如：

    {"study_ref": {"id": "返回的研究ID", "revision": 1}}

然后执行 run；仍可用 advance 单步推进和 inspect 只读查看。

    uv run kernal --knowledge-dir examples/knowledge run --input run.json

run 默认总时长5分钟、最多128步、单步20秒，可通过 budget 覆盖。
root_status 表示根目标是否得到接受；其他备选路线仍可保持开放。搜索范围耗尽、预算/unknown、条件结果和目标满足分别表达，不能由开放问题数量推断自主研究的根目标完成状态。

    uv run python scripts/run_stage5_acceptance.py --data-dir .kernal/stage5-new-run

验收要求新目录；实际报告见 .kernal/stage5-acceptance-2026-11-12-final/report.json。

## 量、近似与有限观测评价

使用[量研究示例](examples/quantity.json)提交目标端口、对象、环境、域及评价要求；系统发现作者MMT模型、检查适用性并自动适配。示例CSV为合成材料，不能满足真实观测要求。

    uv run kernal setup --offline
    uv run kernal --knowledge-dir examples/quantity/author submit --input examples/quantity.json

将返回的study_ref写入run请求文件，再执行 `uv run kernal run --input request.json`。advance仍为一步，inspect只读。作者来源和CSV在submit时冻结；编辑后重新提交采用新内容。

[近似示例](examples/quantity_approximation.json)独立引用参考模型；[历史采用示例](examples/quantity_reuse.json)可在同一工作区、缺少作者目录时发现已保存模型并建立新判断。数学正文为MMT，输入不接受公式AST或提供方提示。

    uv run python scripts/run_stage6_acceptance.py --data-dir .kernal/stage6-new-run

首批支持精确有理系数仿射模型、有限闭区间、完整协方差传播和有限观测残差。现实预测、全域经验误差界、指定概率覆盖、一般非线性和机器浮点保证保留未决。来源与推导见[量语义](docs/research/stage6-quantities-evidence.md)、[近似与不确定度](docs/research/stage6-approximation-evidence.md)、[经验评价](docs/research/stage6-empirical-evidence.md)。

## 模型修订、同根继续与再次采用

[阶段七示例](examples/model_revision.json)提交目标、开发材料和独立角色的最终材料。
系统检查已有模型，不足时形成求参或残差可行性任务；候选固定后进行留出评价和根接受。
例子均为合成材料，不声称真实仪器验证。

    uv run kernal --data-dir .kernal/stage7-demo --knowledge-dir examples/quantity/author submit --input examples/model_revision.json
    uv run kernal --data-dir .kernal/stage7-demo run --input request.json

request.json包含返回的study_ref，与已有run用法一致。缺材料时研究保持开放；使用submit提交
`{"study_ref": {...}, "supplement": {"development": [...], "final_validation": [...]}}`
可向同一根追加批次。相同批次重复提交不产生新内容，不能借补充改写目标或替换旧字节。
具体批次字段、精度说明、作用域与停止含义见[阶段七契约](docs/architecture/interfaces/stage7-contract.md)。

[再次采用示例](examples/model_revision_reuse.json)可在同一数据工作区发现已形成的模型，
明确固定点估计后作模型内矩传播。未评价的参数不确定度不会被默认为零；总测量不确定度要求保持开放。

    uv run python scripts/run_stage7_acceptance.py --data-dir .kernal/stage7-new-run

验收要求新目录。2026-11-13实际报告为 `.kernal/stage7-acceptance-2026-11-13-final/report.json`，
其范围、测试记录和限制见[阶段七验收](docs/research/stage7-acceptance-2026-11-13.md)。
