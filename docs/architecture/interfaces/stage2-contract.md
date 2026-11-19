# 阶段二：首批语义与 Interface 契约

本文固定首批语义片段、知识对象、方法能力、研究记录和 MMT Worker 边界，作为阶段三的实施规格。设计依据、标准条款和来源事实见[阶段二研究记录](../../research/stage2-semantic-foundation-evidence.md)；实现进度只见[项目入口](../../../README.md)。协议方法名为 Noema 自定义接口，不是 MMT 自带端点。

## 1. 语义基础与内容组织

首批 MMT 内容采用 canonical `http://cds.omdoc.org/urtheories?LF` 为 meta-theory，来源固定为 MathHub `MMT/urtheories` 的 `source/lf.mmt` commit `547cbaf1c82ebb9da19ae682c07da00857850ce5`。本地保存所需内容副本时保留 canonical URI，不重新定义另一套同名 LF。MMT v27.0.0 为目标发行版，tag commit 为 `fca5d7e12db5b4e9d6329590f9d25380017981d8`；官方发行 jar 的 SHA-256 为 `e481c037e5785f3e6da4fa3110b683a98aced3ea9a0a7499f374a7d194565c3d`。这些是来源身份；首次下载须校验。LF archive 无官方 release tag 或 v27 兼容声明，二者共同加载是阶段三首项实现核验。

项目对象理论使用 `http://noema.local/arith?QF_Syntax` 与 `http://noema.local/arith?Ints_Core`。这是本地知识身份空间，不要求 URI 可从网络解析；任一理论文件迁移位置时 URI 不变，语义身份由 URI 和 declaration path 确定。

| 内容层 | MMT 组织 | 边界 |
|---|---|---|
| 元理论 | canonical `urtheories?LF` 及 checker 所需 closure | 项目与研究元数据不作为对象逻辑公理 |
| 对象语法 | `http://noema.local/arith?QF_Syntax` | 声明 Bool、Int、变量／函数签名、项和有限公式构造 |
| 首批算术解释 | `http://noema.local/arith?Ints_Core`，导入 `QF_Syntax` | 声明首批 Int 运算及其 SMT-LIB Core/Ints 解释义务；符号名称本身不建立标准语义 |
| 可复用领域知识 | 带稳定理论路径的 theory、structure 或 view | 显式导入所需核心，分离定义、规律、假设和映射主张 |
| 单项研究文档 | 当前 query 的 MMT 文档及 Python/SQLite 项目记录 | query 文档表达形式项；项目记录保存原始目标、问题世界、解释候选、方法和依据 |

作者直接编辑 MMT 正文；不创建第二种科学 DSL。SMT-LIB Core/Ints 的 Bool 与数学整数模型是该片段的对象语义依据。更宽的 MMT 内容可以被保存或由其他方法处理，但不能因此进入首批自动求解片段。

### 1.1 Archive 与声明组织

核心语义与作者知识分别放在两个本地标准 MMT Archive：`Noema/core` 和 `Noema/knowledge`。各有 `META-INF/MANIFEST.MF`、`source/` 和显式依赖；逻辑 URI 与文件定位使用 MMT Archive/catalog 机制，研究记录只保存本次实际映射。生成的 content、关系索引与缓存可重建。固定 LF closure 作为明确依赖提供，不加载整个 MathHub，也不使用发布服务。

每项研究生成独立 query 文档，明确导入其需要的核心和领域 theory；源文件与相关 Archive manifest 随研究保存。依赖闭包包括 meta-theory、include、structure、view 两端、定义体引用及实际规则扩展。未提供的依赖作为缺项返回；不通过自定义字符串扫描代替 MMT 的解析和依赖发现。

`QF_Syntax` 声明对象分类 Int、Bool，以及有类型项、变量与函数签名；LF 的绑定类型和对象 Int/Bool 分类分开。`Ints_Core` 导入它并提供 true/false、not/and/or/implies、有类型等式与 ite，以及整数加减乘和序关系。乘法可以表达两个非常数项；首批方法只翻译常数系数乘法。Adapter 按完整声明路径和类型匹配，不能只按打印名称翻译。首批领域内容围绕整数函数及单变量方程；片段导出参数、定义、前置／后置条件和显式映射，局部假设只在采用它的研究分支生效。

## 2. 知识对象

| 对象 | 必要内容 | 解释规则 |
|---|---|---|
| `GoalInput` | 原始目标文字、所求产物／性质、偏好、限制、可接受的依据要求 | 原始目标不可被操作化候选覆盖或改写 |
| `ProblemWorld` | 对象、情景、参与者、输入环境、时间／空间范围及已知现实事实 | 用于消解词汇指称；使用者只需补充不可从知识推断的事实或实质偏好 |
| `GoalCandidate` | 根目标引用、候选对象与属性、细化目标、领域解释、来源、采用假设及覆盖／一致／不加码义务 | 候选是待评价解释，不自动视为使用者确认的意图 |
| `SemanticReference` | MMT theory URI、声明路径、所需 source closure 与本地定位 | URI 与声明路径决定语义身份；显示词汇和文件名不决定同一性 |
| `KnowledgeFragment` | 可引用的 theory／structure／view 或局部声明集合、导出符号、适用条件和研究说明 | 可发现、可引用、可结构检查和可被某一方法处理是不同状态 |
| `CompositionCandidate` | 对应 query、参与片段、接口绑定、映射、方法、假设上下文、目标覆盖关系与连接义务 | 有连通关系不等于充分或相容；互不支配的组合可并存 |
| `HypothesisContext` | 假设的精确声明或可追踪文本、局部范围、来源、状态、互斥／依赖关系 | 只作用于指定候选；互斥假设不合并，候选生成不提升为事实 |
| `MethodCapability` | 输入 theory／fragment／term 范围、操作、前置条件、结果类别、unsupported／unknown 条件、方法来源及不承担事项 | 描述能力，不表示某次输入已经成功 |
| `MethodOutcome` | 产物、方法状态、假设依赖、判断、依据、义务、诊断与目标贡献 | 方法完成、方法结论和目标满足分别表达 |
| `StudyRecord` | 实际目标及候选、组合、内容闭包、假设上下文、方法请求、原始响应、诊断、结果和依据引用 | 包含各次研究尝试；判断引用形成时实际采用的内容 |
| `Judgment` | 主张、对象、上下文、判断方法／规则、输入闭包、依据、结果和未解义务 | 形式证明、方法支持、反例、经验支持及未知保留各自含义 |

符号同名但 theory URI 或声明路径不同即为不同符号。系统按完整语义身份和 `ProblemWorld` 中的解释进行匹配；当上下文不足以确定指称时保留候选解释或提出业务问题，不要求使用者自行挑选 foundation、编写映射或选方法。

## 3. 首批方法能力

| Capability | 输入片段 | 成功与未完成结果 |
|---|---|---|
| MMT LF check | 显式 source closure、声明路径、上下文及类型／等式判断 | 返回结构诊断与具体判断；结构良构、类型判断及对象逻辑性质各自表示 |
| cvc5 QF-LIA check | 无量词 Bool 公式；参数显式声明为自由 Int 常量，含加减、常数倍、有类型等式、序关系、Bool 连接和 ite | 对反例查询，`sat` 返回反例、`unsat` 表示不存在反例；对非空域查询，`sat` 表示域非空。`unknown` 保留未判定含义 |
| cvc5 function synthesis | 全定义、纯、无循环的仿射 Int 表达式和 `ite`；整数 literal 任意精度 | 产物解析回受限 MMT 表达并作 alpha 等价检查，再检查最终源码；不支持非常数乘积等非 QF-LIA 构造 |
| SymPy integer equation | 单变量线性整数等式 | 精确求解并代入检查；仅唯一整数解支持边界实例化。无解、多解、非线性、unsupported、unknown 和 timeout 都不等于目标无解 |

函数性质按 `precondition ∧ adopted_assumptions ∧ ¬postcondition` 检查；在回答函数目标前还要单独确认 `precondition ∧ adopted_assumptions` 的整数域非空。若源规格域为空，返回适用性失败或未完成，不能用真空蕴涵支持功能。Solver 的 `sat/unsat/unknown` 是方法结果，不是 MMT proof。

使用窄 Scala UOM `SemanticType`／`RealizedType` 扩展，把任意精确十进制整数解析为 BigInt，并关联 `QF_Syntax` 的 canonical Int 声明。负数、大整数不得经过浮点数或有限宽度整数；跨 JSON 的整数值用十进制字符串承载。该扩展只实现 literal 解析和表示，不自行授予加乘等运算语义。

MMT Lambda 定义是函数知识的权威正文，Python 是交付产物。生成无副作用的单个函数后，反解析最终 Python AST 为受限 MMT term，按参数位置和绑定结构作 α 等价比较，再从最终 Python AST 生成性质查询。比较失败不形成该产物的支持判断。只允许完整定义、非递归且可完全内联到支持片段的命名函数；未解析调用、循环、状态修改、浮点、隐式类型转换和未知语法均不进入该方法。单变量方程的精确解集保留空集、唯一整数解、多个／无穷解、未完成集合和超时之别；代入成立且唯一的整数解才可用于特化。

### 3.1 方法能力请求与结果

核心只向已声明 capability 的方法发送显式输入。`MethodRequest` 含 `{problem_ref, goal_candidate_ref, problem_world_ref, composition_candidate_ref, input_refs, hypothesis_context_ref, requested_operation, execution_limits}`。每个输入引用定位到此次研究采用的具体内容；`requested_operation` 说明要求构造、求解、指定 judgment 或方法评价。方法可以返回新增局部假设候选及其依赖，但不得把它们静默加入已采用上下文或扩张问题世界。

`MethodOutcome` 返回 `{capability_ref, operation_status, method_result, outputs, hypothesis_dependencies, judgments, introduced_obligations, evidence, diagnostics, contribution}`。`operation_status` 取 `completed`、`inconclusive`、`unsupported`、`failed`；它只说明执行状态。`method_result` 保留 solver 原始结果、SymPy 解集分类或无候选原因。`contribution` 说明对具体目标／子问题的贡献，不由执行状态推导。每个 `Judgment` 自带主张、对象、上下文、方法／规则、实际输入引用、依据类型、结果与未解义务；项目评价分别表示支持、反驳和未知，条件依赖另列。执行完成不自动表示支持；`failed` 不构成反驳；unsupported 与 unknown 不表示研究目标无解。方法报告的每项输出须引用本次真实输入闭包或明确标为新候选。

### 3.2 目标操作化义务

每个 `GoalCandidate` 对其声明的细化关系分别保存三项义务：

| Obligation | 判定问题 | `assessment` |
|---|---|---|
| `coverage` | 细化及组合支撑了根目标要求的哪些性质？ | `established`、`conditional`、`partial`、`unknown`、`counterexample` |
| `consistency` | 当前局部上下文中的事实、假设、接口与规则能否共同成立？ | 同上；冲突可定位到一组声明与分支 |
| `non_augmentation` | 候选是否额外限制根目标未要求且无依据的性质？ | 同上；额外偏好需用户补充时返回业务澄清 |

每项义务还引用目标、候选解释、问题世界、所用知识片段、依据和假设上下文。`established` 只表示相应评价方法在声明范围内给出支持；形式、专业方法和经验依据保持原类型。要求无条件成果的目标只有在全部必要义务达到目标要求且不存在未满足必要条件时才回答；条件化结果保留为开放目标和显式条件。

## 4. MMT Worker 协议

每次研究 `advance` 创建一个本地 JVM Worker 和新的 MMT Controller；本次推进结束关闭它。Worker 的可见输入严格限定为 MMT v27.0.0、固定 LF closure、必要 checker/rule extension、本 query 的显式 import closure 及受限工作目录内容。加载结果或用户目录的隐式 backend lookup 不得扩张输入闭包。

传输为 JSON-RPC 2.0 over stdio：UTF-8 每行一个 JSON 消息，`id` 必填；stdout 只发协议消息，诊断日志写 stderr。每个请求有唯一 id，响应 id 与请求相同。Worker 不暴露通用 Controller、任意 JVM 对象或 unrestricted shell。

每条请求遵循 JSON-RPC 2.0 envelope，例如：

```json
{"jsonrpc":"2.0","id":1,"method":"document.parse","params":{"document_uri":"http://noema.local/query/example"}}
```

成功操作返回同 id 的 `result`；协议层失败返回标准 `error`，不同时包含 `result`。每个领域 `result` 至少含 `operation_status`、操作专属值、实际 `input_refs` 及 `diagnostics`。`Diagnostic` 至少含 `category`、`severity`、`message`，可含精确的 `{uri, declaration_path, line, column}` 来源；category 区分 `parse`、`name_resolution`、`structure`、`judgment`、`translation`、`query` 和 `worker`。诊断文字便于人读，程序只按稳定 category/status 分支。

### 4.1 操作

| 方法 | 参数 | 返回 |
|---|---|---|
| `workspace.load` | 明确的 Archive manifests、文件内容／摘要清单与 query 文档；文件位置限制在本次快照根目录 | 已加载文档／模块、实际读取内容引用、缺失依赖、诊断；不得自动补载未声明内容。核对实际读取闭包与已保存输入一致 |
| `document.parse` | `{document_uri}` 或指定 theory 上下文中的 MMT 原生对象文本 | 声明／term 引用、解析及名字解析诊断；document URI 与 module URI 分开 |
| `document.check` | `{document_uri}` | 结构检查状态和诊断；结构成功不声明对象逻辑命题成立 |
| `judgment.check` | 指定 LF `kind`、theory、类型化上下文、假设及待检查对象；typing 给出期望类型，equality 给出两项及类型 | 原生判断结果、已求解的替换、partial solution、remaining unknowns 和诊断；所有输入引用明确 |
| `qmt.query` | `{operation, scope, parameters, limits}`；operation 仅允许声明查找、类型检索与显式依赖查询 | 候选引用、来源、截断／未完成标记和诊断；内部映射到白名单 QMT 表达，不接收任意扩展函数 |
| `fragment.translate` | `{fragment: "QF_LIA", theory, context, term_ref, hypothesis_refs}` | SMT-LIB 表达、符号／类型／literal 映射、实际展开的定义依赖、translation 来源和诊断；不调用 solver、不建立证明 |
| `worker.shutdown` | 空对象 | `{operation_status: "completed", closed: true, diagnostics: []}`；随后关闭 stdin/stdout 并退出 |

`operation_status` 取 `completed`、`incomplete`、`unsupported` 或 `failed`。`failed` 表示该操作无法完成，具体来源见 diagnostics；它不能和领域判断的 `no` 混为一谈。QMT query 是发现／检索能力，返回匹配不建立结构或科学判断。MMT 对象使用原生文本或 MMT 标准对象序列化跨边界；不添加可由调用方任意修改的科学 JSON AST。

`judgment.check` 的 `kind` 限于 `has_type` 和 `equality`，等式按请求的 LF 规则解释。`yes/no/unknown` 保留后端原义；无异常、结构检查返回 Unit 或尚有未解未知量不能变成 `yes`。不能明确区分不成立与搜索失败的后端失败按 `unknown` 记录，并附原始信息。逻辑性质的反例、求解器的 `sat/unsat/unknown` 由相应方法结果返回，不得伪装成 MMT judgment。α 等价只比较绑定改名，与 LF 的一般等式判断分别使用。

JSON-RPC protocol error 或 Worker operation error 表示请求未正常执行。领域结果放在成功 RPC 的结构化 `result` 中，至少区分 `structure_check`、`judgment`、`query`、`unsupported`、`unknown` 和 `diagnostics`；一个领域失败不使其他已返回的结果改义。进程启动失败、超时、无效 JSON、错配 id 和 Worker 异常都是执行失败，不是科学否定。

## 5. 项目 Interface 与保存

I-Core 保留 `submit`、`advance`、`inspect` 三种操作。`submit` 接收 `GoalInput`、`ProblemWorld`、使用者已知事实／偏好、本地知识 Archive／材料引用，以及可选的现成 MMT query；缺少 query 时形成目标操作化问题，不要求调用方预先提供完整形式规格或方法路线。`advance` 接收研究引用、关注点和执行预算，返回 `MethodOutcome`、候选操作化与组合、条件和仍开放的问题。`inspect` 只读取 `StudyRecord`，不启动 MMT 或求解器。缺项区分可内部推导、需内部研究／创作，以及只能由使用者提供的事实／偏好。

每次推进先冻结源闭包与研究输入，再执行方法，返回后将内容副本、响应、产物和诊断作为一份完整记录保存。实现可沿用本地文件暂存与 SQLite 事务：先写全并校验文件，再原子定位文件与提交关联；失败回滚，启动时清理未引用的暂存／孤立内容。当前工作区在一次推进期间只有一个写入者，避免清理正在执行的研究。文件系统与 SQLite 不宣称共享 ACID 事务；已提交记录必须能取回完整内容。方法失败可保存为完整失败记录与诊断，不能留下半份成功状态或科学反驳。记录至少包括：

- 原始目标、问题世界、候选解释、实际采用的条件和局部假设；
- MMT theory/query source closure 与 URI 到快照路径的映射；
- 实际调用的 `MethodCapability`、adapter／规则来源、工具版本和执行参数；
- Worker 请求和响应、求解 query、结果、完整诊断、产物及依据；
- 覆盖、一致、不加码及目标满足义务的状态和未解条件。

新研究状态只采用这次调用实际提供的内容闭包。未知闭包内容时不能仅凭路径或摘要声明研究可复查。源内容变化后形成新输入和新判断；不建设多版本资源发布、审批、全库影响扫描或自动批量重算。新活动数据默认保存到 `.kernal/current`，允许 `--data-dir` 指定独立工作区；遇到既有 SQLite v2 数据库不能原地初始化或迁移。已有数据库和原报告原样留作只读归档，直接按文件查阅，不导入新工作区。

## 6. 阶段三实现验收场景

下列场景核对实现契约，不比较架构优劣，也不把自动化测试当作科学证据：

1. `urtheories?LF` 与受限 query closure 可加载；隐式外部 import 会被报告为缺失，不能静默载入。
2. 一个无法解析的 MMT 声明返回 parse/name-resolution 诊断；一个结构良构但无所需 judgment 的声明不会被标为科学支持。
3. 对指定 MMT 类型／等式判断，保留 yes/no/unknown、partial solution 和 remaining unknowns 的不同含义。
4. QF-LIA `sat` 返回可复核反例，`unsat` 保存完整 query 但不生成 MMT proof，`unknown` 不被解释为目标否定。
5. 空前提域不能支持全称函数目标；函数源及生成源码都必须解析回同一受限 MMT term。
6. SymPy 多解、无解和非线性输入不能成为唯一整数解，也不能回答根目标为无解。
7. 两次 `advance` 使用同一 URI 但不同源内容时，分别记录各自闭包；Worker Controller 不跨推进复用。
8. Worker 崩溃、超时、协议错配或保存事务失败不留下半份成功状态，不生成反驳判断；可完整保存失败诊断。
9. 新 CLI 对旧 SQLite v2 文件不执行读取或迁移；旧数据及报告文件原样保留。
10. 负数及超过机器位宽的大整数 literal 精确往返；同名不同 theory 的符号不合并，绑定改名和避免捕获由 MMT 结构处理。
11. 常数倍和 ite 可进入 QF-LIA；变量乘法、div/mod、幂、非线性和未知符号返回不支持／未知；对象理论仍可保存它支持表达的较宽内容。
12. 检查 GoalCandidate 的覆盖、一致和不加码：未消歧根目标、不相容假设及尚未建立的额外限制不得宣告满足；条件结果可独立追溯。
13. 可内联命名函数、受限 Python 源、MMT term 的绑定对应成立；篡改返回值、未解析调用、状态修改和越界语法不能取得原定义的判断。
14. 方程返回唯一解及代入、空集、无穷解、未完成集合或 timeout 时，各状态和后续实例化许可相符；多解防御性分类不扩张首批线性片段。

实际联调结果只能在阶段三实现后记录；本契约不宣称以上场景已执行通过。
