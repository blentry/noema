# 首批语义基础与方法片段：一手依据

核查日期：2026-11-10（Asia/Shanghai）。本文提供第2阶段首批语义设计的理论依据、上游静态实现事实与边界。没有安装 MMT、构建框架或执行求解。来源事实不构成项目运行兼容性证明。

据此定稿的项目契约见[阶段二规格](../architecture/interfaces/stage2-contract.md)，架构决定见[ADR-0006](../architecture/decisions/0006-first-semantic-fragment-and-worker.md)。本文区分来源事实与项目选择；实现进度只在[项目入口](../../README.md)维护。

## 1. MMT-LF 的角色与 canonical theory

### 1.1 分层角色

- **元框架：**MMT-LF 的 `type`、依赖函数型 `Pi`、lambda、应用及 reduction/type rules 提供带绑定的理论结构。LF 本身不是 Noema 的一阶算术，也不规定 `Int` 表示数学整数。
- **对象语言：**Noema 的 QF-LIA 语法声明对象层 `Bool`、`Int`、项、公式、函数符号及有限定义；数学含义由其明示解释规则确定。
- **方法能力：**LIA 检查、受限 SyGuS 和单变量线性方程分别声明可处理片段、输入前提、可返回状态与方法依据；不是 theory declaration 自动授予的能力。

这三区分借用 MMT 对共享 syntax/foundation 的分离和 SMT-LIB 对 theory/logic 片段的分离。它防止 `Int`、`plus` 等符号只按名称被误认为已经获得标准模型或全片段可判定性。

### 1.2 为什么采用 canonical `urtheories?LF`

MMT v27.0.0 源码中 `mmt-lf` checker 按 `http://cds.omdoc.org/urtheories?LambdaPi` 等固定路径识别 Pi、lambda、apply、beta 等 rules；LF checker 本身不是仅看任意用户命名为“LF”的理论。

MathHub `MMT/urtheories` 的 [canonical `source/lf.mmt`](https://gl.mathhub.info/MMT/urtheories/-/blob/547cbaf1c82ebb9da19ae682c07da00857850ce5/source/lf.mmt) 声明并组织 `Typed`、`Kinded`、`TermsTypesKinds`、`LambdaPi`、`LFRules`、`LF`。`LFRules` 引用 MMT 的 Scala rules；Noema 自有首批对象 theories 应以 canonical `urtheories?LF` 为 meta-theory，而不是在不同 URI 下复制同名 LF。研究目标、问题、判断、假设上下文与证据继续作为项目研究记录，不塞入数学语义理论。

MMT v27.0.0 的正式发行物为 2025-09-07 的 [release tag](https://github.com/UniFormal/MMT/releases/tag/v27.0.0)，tag commit `fca5d7e12db5b4e9d6329590f9d25380017981d8`。该发行 commit 对 LF checker 源有相应实现。MathHub `urtheories` 没有发行 tags；采用上述 2023-09-18 `lf.mmt` commit 是一个明确引用，不代表上游保证 v27 compatibility。本计划必须把兼容性列为首次 Worker 实施需核实的前提。另，较新的 `urtheories` 组合依赖更广的 `MMT/meta-inf` 与 `sTeX/meta-inf` closure；首批仅加载 LF checker 所需的 canonical theory closure，不默认加载整个 atlas/知识库。

官方发行资产的 API 元数据显示 `mmt.jar` SHA-256 `e481c037e5785f3e6da4fa3110b683a98aced3ea9a0a7499f374a7d194565c3d`、大小 83,109,509 字节。该摘要为官方发布 metadata，本轮没有下载并重新哈希 jar。v27 build 配置含 Scala 2.13.4 和 sbt 1.9.3；CI 配置不能证明最低 Java 版本，也不替代在当前 OpenJDK 17 下首次联调。

MMT 原文及 Theory 文件语法样例见[公共语义基础证据](semantic-foundations-evidence.md#2-基础相关判断与态射保证)和 MMT v27.0.0 固定源码中的[`fol.mmt`](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/test/testarchive/source/fol.mmt)。该测试 archive 提供静态语法范例，不作为已检查的项目基础。

## 2. Int 与 Bool 的标准解释

### 2.1 语义层次

采用 SMT-LIB 2.7 Core 和 Ints 标准化定义的语义子集：

- `Bool` 的 carrier 正好为 `{true,false}`；`not`、`and`、`or`、implication、等式、`ite` 按标准解释。
- `Int` 的 carrier 是全部数学整数 `Z`；数值常量及加法、减法、整数序关系按 Ints theory 解释。不存在机器位宽、溢出或隐式实数转换。
- 等式类型化，变量和函数有显式分类／签名；同名但 theory 路径不同的符号不同一。
- 语义基础是 SMT-LIB Core/Ints 的上述标准模型解释，而不是从 Noema 手写的几个算术公理猜定 `Z`。MMT theory 将实际采用的 signature/subset 和其求解解释关联起来。

SMT-LIB [Core](https://smt-lib.org/theories-Core.shtml) 定义 Bool、逻辑连接和 ite；[Ints](https://smt-lib.org/theories-Ints.shtml) 明确 `Int` 的模型为全体整数且包含加减乘、div/mod。标准的完整 Ints theory 比本方法可判定子片段更宽。对象理论表达能力与某种 solver 对该公式有完备判定能力是两回事。

### 2.2 首批 judgment 片段

首批自动函数性质检查使用 **QF-LIA**：无量词闭公式、自由 Int 常量、Bool 连接、相等及线性序关系；Int 项为加减和带整数常数系数乘法，不含 `div`、`mod`、`abs`、幂或两个非常数项相乘。QF-LIA 的 SMT-LIB 定义要求整数项线性。

纯函数声明是对所有满足前提的 Int 参数的函数性质；query 以 `precondition ∧ adopted assumptions ∧ ¬postcondition` 搜索反例。`unsat` 是指定 LIA 翻译下没有反例的 solver 方法结果；翻译 adapter、对象声明映射、前提与方法出处仍是该判断的依赖。它不等于 MMT 中已检查的 theorem/proof term。

必须另行检查 `precondition` 的整数域非空；否则规格可真空满足，但不表示为任何实际输入提供功能。函数体须使用全定义的仿射整数运算和 `ite`。`sat` 给出反例，`unknown` 是未判定，不能解释为否定。

SyGuS 函数体的首批 grammar 为纯全定义整数仿射项与 `ite`：参数、整数常量、允许运算、Bool 判断及条件选取。变量相乘的表达虽可存作更宽 MMT 对象，但不属于首批 LIA synthesis grammar。生成源码须解析回同一受限函数表达，再以该映射检查最终产物。

SymPy adapter 限定单变量线性整数方程；返回精确解集，并对候选解进行整数类型和等式代入检查。只有确认恰有一个整数解的结果才支持边界实例化。多解、空解、未完成集合、unsupported 和 timeout 不是“研究目标无解”。含有变量相乘、非线性或不受当前 adapter 解释的额外假设可由理论表示，但方法应报告 unsupported/unknown。

官方依据：[Ints](https://smt-lib.org/theories-Ints.shtml)、[Core](https://smt-lib.org/theories-Core.shtml)、[logics](https://smt-lib.org/logics-all.shtml) 中 `QF_LIA`、[SyGuS-IF 2.1](https://sygus-org.github.io/language/) 和 [cvc5 1.4.2 Solver API](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html)。求解器能力不替代方法责任和目标解释。

## 3. MMT theory 组织

采用三层 MMT Theory 与单项研究文档：

1. **MMT-LF meta-theory closure：**canonical `urtheories?LF`、其 LF declaration/rules 引用和 v27 checker extension。核心研究／项目元数据不作为对象逻辑公理。
2. **对象语言与算术 theory：**`QF_Syntax` 定义 Bool/Int 分类、绑定函数签名、项与有限公式构造；`Ints_Core` 导入语法并声明首批整数运算及它们所采用的 SMT-LIB 解释义务。`Ints_Core` 不靠符号同名声称已有 theorem；解释 adapter 对明确符号签名执行翻译。
3. **领域 theory 和知识片段：**命名且有确定 namespace 的领域符号、定义、局部假设、模型结构或推理关系；按 MMT include/structure/view 显式复用／实例化底层理论。某研究使用的领域 theory 引用核心 theory；不把该研究的目标状态混入共用数学 theory。
4. **单项研究文档与目标记录：**研究 MMT 文档声明该 query 的变量、实例、局部操作化候选及其与可复用 theory 的 import。Python/SQLite 项目记录保存原始目标和问题世界、候选目标解释、创作者／领域依据、方法调用、假设上下文和 evidence/status。这些项目对象不伪装成对象理论的定理。

作者直接编辑 MMT 原生正文；阶段二不另建第二种科学 DSL，也不要求统一记录 schema 承载所有非形式含义。项目记录只声明本次操作所必需的关系和义务。

### 3.1 Archive 与逻辑定位的依据

**来源事实。** MMT 官方 [Archives](https://uniformal.github.io/doc/archives/) 文档将 archive 定义为维护和分发 MMT 内容的主要单元：人工内容位于 `source/`，`META_INF/MANIFEST.MF` 标识 archive；content、narration、relational 等是构建生成的索引。官方 [URIs](https://uniformal.github.io/doc/language/uris.html) 区分逻辑 URI 与物理 URL，catalog 负责定位；逻辑身份不要求可直接从网络下载。

**项目选择。** 核心语义和作者知识各用一个本地 Archive，保持标准布局、依赖声明与原生正文。研究复制本次 query 所需的实际 source、manifest 及必要依赖，记录解析时采用的映射；不建立另一套可编辑知识格式或网络发布服务。固定 LF closure 必须按实际依赖解析，不能只复制一个命名为 LF 的文件就宣称已具备完整基础。

### 3.2 精确整数 literal 与函数正文

**机制依据。** MMT 的 [Generic Literals](https://uniformal.github.io/doc/language/literals.html) 与固定 v27 源码的 [StandardLiterals.scala](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/uom/StandardLiterals.scala) 提供 UOM literal 及语义类型扩展机制。该机制将宿主值与 MMT 类型关联，不能单靠类型名确定项目的数学整数解释。

定稿时重新读取上述固定源码：`IntegerRepresented` 使用 `RSemanticType[BigInt]`，`IntegerLiteral.fromString` 调用 BigInt，`StandardInt` 继承整数 literal；文件中的 OpenMath realization 使用 `RepresentedRealizedType`。这支持复用已有整数表示机制并建立窄的项目声明绑定。该次读取未构建或加载 MMT；Generic Literals 页面重取超时，机制事实以成功取得的固定源码为依据。

**项目选择。** 窄 Scala `SemanticType`／`RealizedType` 扩展使用 BigInt，并绑定 Noema Int 的 canonical 声明；它只承担精确 literal 解析，运算的数学含义仍来自 Core/Ints 的显式解释。函数正文采用 MMT Lambda，Python 为交付物；反解析与 α 等价比较核对绑定和表达对应，最终 Python AST 另行生成性质查询。该往返契约不声称已有独立翻译保持定理；具体 API 装配和加载由首次实现检查核实。

## 4. 知识片段与方法能力

单个 knowledge fragment 是可引用的 MMT Theory/structure/view 或在其上的局部声明集合，连接到本地原件、问题世界中的对象/概念及项目记录中的适用说明。一个理论内容可按操作有不同状态，不能设一个全局“usable”布尔值。

Method capability 除问题类别外声明：它理解哪些理论／声明／类型／term；能执行何种判断或构造；要求什么前置条件、假设、非空域或 child results；能给何类结果／依据；哪些输入属于 unsupported 或会返回 unknown；不承担哪些现实解释。Capability 是能力范围说明，不是给某一具体实例的成功判断。

首批资源可被引用／查询／形成局部 query，就算这些知识还不能被 LIA 或 SymPy 自动处理。公共查询、形式结构检查、foundation 判断、外部 solver query 和经验评价分开记录。

## 5. MMT Worker Interface

本阶段目标采用 Python 研究核心启动**每次研究推进的新本地 JVM Worker 和 Controller**。该次 query 内可多次调用 MMT check/query；推进结束关闭 Worker。Worker 的 theory workspace 可见集合只包含 MMT v27 发行、选定 LF theory closure、必要规则扩展和该 query 的明确 import closure，不附带隐含的用户目录自动导入。研究闭包来源文件纳入该次研究实际内容记录，Worker 是短生命周期计算上下文而非资源发布服务。

Worker 给研究核心的 Interface 是窄的声明式请求／响应：load 明确理论输入；parse/name-resolution；结构检查；请求一个指定 judgment（对象、上下文、假设和类型/相等命题）；受限 QMT 查询。返回解析/结构/具体 judgment 等不同类别诊断、已解结果与 partial solution、remaining unknowns 和来源定位。结构检查返回 Unit/success 不能被映射为 science verified；对象 judgment 的 yes/no/unknown 要保留原语义。

传输建议为 JSON-RPC 2.0 over stdio：一行一个带 request id 的 JSON 消息；stdout 仅协议，日志／异常细节去 stderr。Worker operation/status 错误与方法判断的 sat/unsat/unknown 是两种字段／语义。JSON-RPC 是 Noema 选择的传输协议，MMT 本身不提供 Noema JSON-RPC endpoint。禁止向 Python 开放任意 Controller/JVM object 或 unrestricted shell。

[JSON-RPC 2.0 规范](https://www.jsonrpc.org/specification) §4–5 定义 request id、params、response result/error 和错误对象；newline-delimited stdio、Worker 生命周期与方法白名单是项目自己的传输约束。MMT [QMT 查询文档](https://uniformal.github.io/doc/api/queries.html) 提供查询及扩展能力，Noema 首批仅开放声明查找、类型检索和显式依赖查询；查询匹配不取得逻辑判断身份。受限 QF-LIA 翻译请求返回表达与声明映射，由 cvc5 Adapter 执行求解，不能混为 MMT 证明检查。

MMT v27 的控制器会在工作过程中累积已读取内容，部分 lookup 可能载入 backend 内容。新 Worker 避免跨研究共享 Controller 内存；同时必须限制 work directory/backend 和 import closure，才可说明本研究的语义输入集合。发行兼容和加载闭包尚未经项目运行确认，不将本设计写成联调完成事实。

SMT-LIB cvc5 和 SymPy 保持各自方法 adapter，不伪装成 MMT proof checking。若 MMT 对象项映射成 solver query，只允许受控 Int/Bool/QF-LIA 语法翻译；每个方法结果引用实际用到的对象、翻译定义和 query，basis 称方法判断／solver 结果。独立的证明项和 translation-preservation theorem 不作为首批必需；翻译不在声明片段内时返回 unsupported/unknown。

## 6. 轻量研究记录与保存边界

每项研究记录保存实际采用内容的最小依赖闭包：

- 核心理论／fragment 与 query 文档实际采用的 MMT 源内容副本及其逻辑 URI 到本地文件定位；
- 研究原始目标、问题世界、候选操作化与关联依据、实际领域条件／局部假设；
- 方法能力来源、adapter translation 标识／规则来源、cvc5/SymPy 方法及执行参数、查询和完整诊断；
- 形成的组合候选、支撑／未知状态及其依据引用。

复制范围只限此次 query 实际依赖，不复制整个本地 archive，不建立一般版本发布、审批或后台更新服务。科学结论所需的对象内容不能仅由路径或哈希代替；哈希可校验随研究保存的完整文件。

更宽于 QF-LIA 的 MMT 内容仍可作为作者知识保存或用于其它适配器。该次方法对它返回 unsupported/unknown；这个范围标记不意味着内容错误或科学不适用。

## 7. 理论结论与事实未知

上述语义、结构和 Interface 选择由需求、标准和理论分析确定；Worker 接入仍属于实现。下列是特定版本的工程前提，尚未通过运行确认：

- MMT v27.0.0 官方发行 jar 与选定 `urtheories` LF 声明及扩展可在选定本地 JVM 环境共同加载；
- 显式限制读取路径及 import closure 足以隔离一次研究的有效理论输入；
- 所需的 Int/Bool MMT 对象理论与受限翻译 Adapter 能按计划由 authoring、method 和 checker 共同使用。

这些未知项会在后续实现核验其对应契约，不构成需要重选 MMT 或更换科研主线的架构选型实验。
