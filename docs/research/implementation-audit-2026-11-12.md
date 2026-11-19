# 实现与后续方向核查：2026-11-12

这是对当前源码、测试及已有真实 CLI 报告的日期化核查与建议。项目进度的权威入口仍为[根 README](../../README.md)，本记录不另立阶段状态。核查没有修改研究实现、示例或已有研究数据库。源码位置均指本次检查时的文件。

## 总体判断

工程已经形成一个能够持续保存、恢复、复用研究成果的本地核心，并在明确的 MMT-LF / Int / Bool / QF-LIA 片段内接通了自主研究闭环：输入性质与参数，自动操作化，探索候选路线，建立局部义务，评价最终产物，按原始形式性质接受结果，再供后续研究使用。阶段五增加的是实际的研究选择、组合与评价能力，不能沿用前一天“仍必须指定 operation、没有自主路线”的判断。

这个闭环的自主性有明确范围：候选路线类型由代码给定；性质、规则和组件由作者用 MMT 提供；算术与综合限定在已实现片段；外部自然语言及现实指称没有自动获得解释正确性的保证。长期愿景中的量与物理角色、近似关系、经验依据和仿真实验仍需独立方法契约，无法由现有整数闭环自然推出。

建议主线是阶段六的第一个窄切片（建议称为6A）：先让系统在明确量种、单位、物理角色和适用域下建立新的使用关系，再扩展近似及经验模型。保留阶段五的正确性边界，并以真实跨语义用例驱动必要接口抽取；没有证据要求重写存储或更换公共语义内核。阶段五更宽搜索与复杂修复按实际场景继续，不作为进入阶段六之前必须无限补齐的前置任务。阶段数量和测试数量不能换算为整体愿景完成百分比。

## 愿景、四模块与当前实现

[愿景](../architecture/01-introduction-and-goals.md)要求系统围绕持续目标组织知识、提出和评价候选、交付产物及依据、积累可再次使用的内容；专业准备集中于创作阶段，使用阶段由系统承担查询、匹配、组合和评价。单人本地约束意味着知识可直接编辑，但旧研究必须保持原义，新内容不继承旧支持。

| 目标架构责任 | 当前实现位置与事实 | 仍需扩展的责任 |
|---|---|---|
| 研究核心：目标、问题、共同状态与完整保存 | [state.py](../../src/kernal/state.py) 的 `ResearchCore`（85行起）、`_transaction`（177行）、`_publish`（578行）；[orchestration.py](../../src/kernal/orchestration.py) 的 `_incorporate`（266行）统一校验并纳入方法结果。SQLite v3、材料目录和只读查看已工作。 | 新语义对象和新依据仍须保持确切引用、条件及一次完整保存；无需新增独立写入者。 |
| 公共知识内核：语义结构、知识操作、判断请求 | [semantic_session.py](../../src/kernal/semantic_session.py)（38行起）恢复冻结内容并调用实际 MMT；Scala Worker 提供解析、LF 类型/等式判断、QMT 发现、实例化及受限翻译；Python 的 [composition.py](../../src/kernal/composition.py) 与 [autonomous_semantics.py](../../src/kernal/autonomous_semantics.py) 履行专业组合/评价责任。 | 当前可执行语义适配主要是整数 QF-LIA；“使用 MMT”本身不代表任意 foundation、量模型或经验规则已接入。 |
| 研究策略：选择相关问题和路线 | [orchestration.py](../../src/kernal/orchestration.py)（173行）将自主根问题交给 [routes.py](../../src/kernal/routes.py)（157行）；先处理新候选的根接受，再按最近执行顺序及固定优先级轮转路线。 | 能力声明尚未形成通用路线生成语言；新方法族需要明确进入选择与接受的方式。 |
| 研究方法：构造、映射、组合、补证与评价 | CLI 显式装配 `AutonomousResearchMethod`、`AdoptionMethod`、`NativeResearchMethod`（[cli.py](../../src/kernal/cli.py)，62行）。方法只返回声明、依据和贡献，由 Core 保存。[methods.py](../../src/kernal/methods.py) 已有前提、片段、操作、结果及依据类型字段。 | 新依据不能一律折成 `method_support` 的同一接受逻辑；近似与经验方法必须说明自身范围与未完成语义。 |

四项是软件职责，不是一一对应的四个进程。目前运行部署为 Python 本地核心、SQLite/材料文件、按语义会话启动的 JVM Worker，以及 cvc5/SymPy 方法。

## 已实现闭环的直接依据

| 能力 | 实现证据 | 测试及证据边界 |
|---|---|---|
| 无需调用方指定 operation、来源函数或组合顺序 | [autonomous_input.py](../../src/kernal/autonomous_input.py)，26行起：只接受性质应用、参数、域、事实和 Archive；拒绝 provider/route 提示。 | [test_autonomous_research.py](../../tests/test_autonomous_research.py)，64行的目标构造测试、553行的输入拒绝测试。仍须提供明确性质 URI 和参数角色。 |
| 原生性质和细化规则 | [GoalOperations.scala](../../src/kernal/worker/src/main/scala/noema/GoalOperations.scala)，18行检查定义 LF 类型并实例化，37行通过 QMT 发现规则；[autonomous_semantics.py](../../src/kernal/autonomous_semantics.py)，160行起检查覆盖和不加码方向。 | 同一研究测试354行新增作者性质与规则而不修改 Core；386行拒绝错误细化/冲突性质。限相同有序参数接口及当前逻辑片段。 |
| 参数求解 | [autonomous_semantics.py](../../src/kernal/autonomous_semantics.py)，97行起逐个求解未定参数，只接受唯一解并重查事实；[native_math.py](../../src/kernal/native_math.py)，331行回代检查。 | 研究测试83行确认由方程求得参数7；不支持任意方程系统，不能从多解任取一个。 |
| 自动路线与独立根接受 | [autonomous_method.py](../../src/kernal/autonomous_method.py)，580行生成 replay/compose/construct/conditions 四类路线；201行起独立重查最终产物、根义务、依据要求和开放条件。 | 研究测试299行注入组合 unknown 后仍由其他路线完成；311行保证 formal_proof-only 不接受 method_support。不是任意方法规划。 |
| 仿射组件组合 | [composition.py](../../src/kernal/composition.py)，94行检查 DAG；138行逐节点前提、契约桥接和最终结果；238行综合有限节点及仿射槽位；[autonomous_method.py](../../src/kernal/autonomous_method.py)，710行保存搜索层、反例、排除模型及待检查候选。 | 研究测试100行在关闭其他成功路线的装配中确认实际两组件组合；[test_autonomous_semantics.py](../../tests/test_autonomous_semantics.py)，47行直接调用求解器综合三段，79行验证预给共享 DAG。这些证据不等于公共 CLI 已自动发现任意共享图。 |
| 条件分支不缩小根域 | [composition.py](../../src/kernal/composition.py)，143行起分开检查根域、条件非空和覆盖；[autonomous_method.py](../../src/kernal/autonomous_method.py)，839行起合并条件分支或综合互补域。 | 研究测试196行确认最终根域仍为 true；语义测试113、132、194行分别覆盖错误中间域、条件候选及空域。 |
| 配方重绑定与局部修复 | [recipes.py](../../src/kernal/recipes.py)，14行保存网络、参数槽提议及义务，65行按目标签名重绑定；[autonomous_method.py](../../src/kernal/autonomous_method.py)，916行重查配方并枚举单节点替换。 | 研究测试159行在真实研究中将 [3,7] 改为 [4,9] 并形成新判断；416行局部修复使用确切夹具和真实 cvc5，验证其他节点保持。不是任意拓扑修复或通用类比。 |
| 再次采用 | [autonomous_semantics.py](../../src/kernal/autonomous_semantics.py)，401行起生成带原生 Archive 和 adoption_contract 的函数；[knowledge_query.py](../../src/kernal/knowledge_query.py)，36行读取同工作区历史成果；来源契约由新研究重新检查。 | 研究测试159行还验证旧阶段四入口采用自主研究成果；来源研究完成状态不作为新用途的支持。 |

## 持续研究、预算与可信保存

- **共同状态单一写入边界。** Core 使用工作区写锁和 SQLite 事务（`state.py:118、177`）；方法返回的贡献、候选、依据、判断和尝试索引一起纳入（`orchestration.py:354、402`）。失败不会提交新游标；研究测试266行覆盖事务回滚后的继续。
- **输入与依据确切。** `SemanticSession` 验证源文件摘要、恢复原字节并核对 Worker 实际加载闭包（`semantic_session.py:50`）；同一 Archive/path 的冲突字节不能覆盖混用（20行）。StudyRecord 保存实际方法源码、Worker 请求响应、查询和前一记录引用（`autonomous_method.py:77`）。
- **预算是真实机制。** `run` 限总时间、调用次数及单步预算（`routes.py:267`）；语义请求共享剩余时间（`semantic_session.py:44、79`）；SyGuS 综合另用可终止子进程（`native_math.py:489`）。目录读取、状态装配、进程收尾和保存存在额外开销，不能把这些机制表述成严格实时调度保证。
- **未决保留与恢复。** 相同语料和预算不无限重试；增加预算或语料变化使对应路线重新可选（`routes.py:149`）。执行异常回退到上一完整进度并保存失败记录（`autonomous_method.py:497`）。研究测试239行覆盖故障后增加预算和重启；部分故障及 unknown 来自注入。
- **只读查看。** CLI 的 inspect 用只读数据库连接（`cli.py:63`、`state.py:105`），不启动新研究；研究测试281行对 Worker 和作者扫描设失败哨兵。查看不能把当前作者编辑内容替换为旧研究依据。

## 必须准确表达的能力边界

### 目标保真只覆盖当前形式输入

自主入口只检查 `goal.question` 是非空文本（`autonomous_input.py:45`），保存 `problem_world`，并自动建立 `operational_definition` 关系（138行）。Core 验证该关系正确连接目标与规格（`state.py:505`），没有对自然语言含义或现实指称做独立解释判断。

实际原目标契约来自 `autonomous.properties` 的合取及显式 domain（`autonomous_semantics.py:151`）；覆盖和不加码默认针对这些明确性质建立，额外 constraints/preferences/restrictions 会使覆盖保持 unknown（284行）。最终产物检查使用 `root_post`（369行），没有比较 `goal.question` 与性质定义。

现有 [autonomous_absolute.json](../../examples/autonomous_absolute.json) 的问题文本仍是“截断到区间”，而性质 URI 为 absolute；既有 CLI 报告的该场景仍为 answered。它直观说明当前“原目标接受”是对提交的结构化性质负责，不能声称系统已确认自然语言意图。建议校准示例文案并明确外部调用方到形式目标的交接责任；这不要求立即建设通用自然语言理解。

### 多基础设计尚未成为多领域执行能力

`SemanticSession.translate` 明确请求 `QF_LIA`（`semantic_session.py:89`），实例化上下文固定 Int（93行）；组合输入、产物参数与最终理论也固定整数（`composition.py:48`、`autonomous_semantics.py:373`）。Worker 只识别列出的 Int/Bool 运算，并拒绝非常数乘积（[SemanticOperations.scala](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala)，210、230行）。

当前方法能力、研究判断、配方和根接受均使用 `method_support`；自主输入只接受 method_support/formal_proof 两类要求（`autonomous_input.py:125`），没有经验支持的操作契约。当前源码中没有量种、单位、测量角色、误差传播、统计评价或实验方法实现。存储可容纳一般内容，不等于已解释这些内容。

### 通用自主性的剩余距离

`MethodCapability` 字段已经比前一阶段丰富，但调度主要检查 family 和 ready，四条路线由方法代码固定（`routes.py:252`、`autonomous_method.py:580`）。因此新性质可在当前片段内只增作者定义，新方法族/新依据则不能承诺只添一份 Archive 即自动进入自主规划。复杂细化、任意映射、高阶关系、跨 foundation 组合和一般假设发现仍是后续研究。

## 架构债务及应有处理尺度

1. **语义与接受逻辑仍贴近整数方法。** 输入校验、目标操作化、固定路线、最终产物和依据要求分布于自主模块中。阶段六引入第一个新方法时，应区分通用“目标/义务/路线/保存”和具体“数值语义/领域适用/依据接受”。以一个具体新用例证明需要的接口，再做小范围抽取；不预先建设万能插件框架。
2. **来源扫描与保存的成本随知识增长。** 每次策略装配扫描历史函数/配方并读取作者知识（`routes.py:81`、`knowledge_query.py:25、39`）；每份自主记录重复保存所有 Python/Scala 实现源码（`autonomous_method.py:89`）。这保证可追溯，但尚无大知识库性能证据。可在实际出现瓶颈后采用确切内容索引或去重，同时保持旧证据可恢复。
3. **Worker 生命周期文档需要校准。** 架构第5章5.9写一次 advance 一个 JVM；实际每个 `SemanticSession` 都启动 Worker。阶段五扫描多个来源、检查组件及根接受会建立多个会话（`autonomous_method.py:119、210、657、690`）。更准确的现状是按会话隔离；是否合并会话应由实际成本与隔离要求决定。
4. **上一日记录不能当当前差距表。** [2026-11-11审计](implementation-audit-2026-11-11.md)对当时缺少 run、操作化、仿射组合与配方的判断已有新实现覆盖。历史记录应保留原日期，本次结论按当前源码更新，不据旧表重复建设阶段五。

## 建议按优先级推进的任务

| 优先级 | 建议任务与交付物 | 可验收的完成条件 |
|---|---|---|
| P0，边界校准 | 校准示例问题文本；明确结构化性质为当前数学目标权威、外部调用方承担意图映射的交接契约；同步 Worker 生命周期说明。 | 使用者和后续开发者不会把形式性质验证读成自然语言/现实解释已证；描述符合实际实现。 |
| P1，阶段六首批契约 | 选一个窄场景定义 QuantityKind、Unit、Role、Domain 以及精确数值、转换、前提与证据契约。候选场景为温度点值/温差与单位阈值适配，具体选例和数值表示仍待设计。 | 契约明确哪些转换成立、哪些角色不同、域如何映射、哪些事实是作者定义/现实断言；不以量纲相同推断可替代。 |
| P1，首个量语义闭环 | 用作者知识发现候选转换，建立新用途适用关系、检查阈值和输入域、保留未建立物理事实，再保存为可再次采用的成果。只抽取该闭环所需的语义/接受接口。 | 一个合法转换可被发现和评价；点值偏移误用于温差、同量纲不同量种、域未覆盖、缺现实指称时不能误答；结果可继续和复用。 |
| P2，近似关系 | 独立定义误差度量、误差界、适用域与稳定性/组合规则，先完成一个有明确条件的组合。 | 误差和中间域义务随关系保留；不默认所有误差简单相加，不把近似升级为精确等价。 |
| P2，经验依据 | 定义观察数据、测量角色、模型适用范围、评价方法和统计/采样假设；接入一个受限的经验评价方法。 | 形式推导和经验前提分别可追溯，混合支持保留各自范围，经验支持不升级为形式证明。 |
| 按真实用例推进 | 更宽搜索、复杂细化、多节点配方修复、仿真与实验 Adapter，以及性能索引/内容去重。 | 需求来自明确研究问题，并有相应语义与证据契约；继续维持单人本地、低管理负担。 |

量与角色的设计依据可复用[契约与证据研究第3节](contracts-and-evidence-semantics.md)，近似组合复用其第4节的有限推导。温度点值与温差、能量与转矩是用于暴露错误推论的候选验收例，不表示本次核查已经决定单位系统、数值表示或完整阶段六设计。

## 检查范围

本次源码核查读取了 Python 研究核心、方法/策略、Scala Worker、原生核心 MMT、阶段五及相关采用/状态测试与验收脚本；未将测试名或文档声称直接当作已执行结果。本轮主审查实际执行：

```text
uv run python -m unittest discover -s tests -q
----------------------------------------------------------------------
Ran 227 tests in 293.759s

OK
```

退出码0，无跳过项；执行日志为 `/tmp/kernal-architecture-review-2026-11-12-tests.log`。环境实读为 Python 3.12.3、cvc5 1.4.2、SymPy 1.14.0、Java 17.0.21.0.3、MMT v27.0.0，Worker SHA-256 为 `7f7d33236e3f9992bf7c7535b61df2f4c57481b75b23c851587e3433755d34a9`，与已有阶段五验收一致。完整回归包含旧行为与新增自主能力；故障注入仍只支持相应恢复契约，不宣称全部故障由真实求解器自然产生。本次未重新执行 setup、构建或完整 CLI 验收脚本。

已有 `.kernal/stage5-acceptance-2026-11-12-final/report.json` 已直接读取：记录时间为 `2026-11-11T16:46:22.034991+00:00`，在 Asia/Shanghai 为11月12日；三个自主目标均五个方法步骤后 answered，阶段四兼容采用两个步骤后 answered，`archive_bytes_unchanged=true`。根目标已回答时仍有四个开放路线，这是存在性目标取得合格结果后保留备选路线的设计行为，不意味着根目标必须继续等待所有路线完成。这是既有运行事实，不能写成本轮新执行。三段综合、共享 DAG、局部修复的证据范围以对应测试装配为准。
