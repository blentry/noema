# 公共语义基础：一手证据与适用边界

核查日期：2026-11-09（Asia/Shanghai）。本文核对作者论文、正式规范、官方文档及固定提交的源码，分别记录来源事实和本项目推论。来源事实说明机制及其前提；项目推论说明这些机制对跨领域科研、部分形式化和知识组合的意义。本文不作运行兼容性、性能最优或科研适用性已经成立的声明，不替代架构章节中的设计决定。

## 1. MMT 已有的公共操作与责任

### 1.1 模块、符号与绑定

**来源事实。** MMT 官方语言文档以 theory 组织声明，以 meta-theory 提供语言背景，以 view 表达理论间映射。include 引入已有声明；命名 structure 可以实例化导入内容，并区分不同导入实例。多个相同来源的命名 structure 不自动合并实例，共有元理论的处理另有规则。普通元数据可附于模块或声明，但元数据存在不代替对应的类型检查要求。[S02][S03]

MMT API 提供上下文、替换、恒等替换、替换应用与复合等操作；这些具有实际 API 承载。它不是只有一个用于包装不同内容的文件格式。[S04]

**项目推论。** 符号解析、绑定、参数实例化及结构操作具有可复用的现成机制。本项目若采用这些操作，需要说明研究资源与 MMT 理论、声明、实例之间的对应；不能把资源名称、对象版本和理论中的实例身份混为一项。

### 1.2 查询、检查与扩展

| 官方能力 | 已核对的职责 | 含义边界 |
|---|---|---|
| Controller | 协调内容存取、后端、扩展、解析、检查、查询和化简。[S05] | 接入 Controller 不会自动为新知识族提供科学解释。 |
| QMT | 对 MMT 内容及关系进行带类型的查询，可经 API 或 HTTP 使用，并可增加查询函数。[S08] | 查询得到候选关系，不等于建立该关系的科学性质。 |
| 判断检查 | 官方文档列出上下文良构、类型检查／推断、等价、化简、子类型及类型是否有项等判断，并提供扩展规则的入口。[S06] | 具体判断依赖所装配的语言与规则。 |
| 扩展 Interface | 提供导入、导出、解析、检查、解释与化简等扩展位置；扩展可以经 shell 或 ExtensionManager 装载。[S07] | 含有扩展位置不表示任意转换、证明或研究方法已经实现。 |

官方扩展文档将通用处理管线中的定理证明、代码生成、程序执行与编译描述为尚未成熟实现的步骤。该页面描述的是文档中的通用管线状态，不能据此断言所有专用扩展都没有相关能力，也不能把 MMT 接入直接称为已经取得全部科研方法。[S07]

**项目推论。** 公共机制可以复用检查和扩展 Interface，把专业判断委托给明确的语义方法。公共性取决于判断形式、规则、适用条件与后续用途是否明确，不取决于所有判定算法是否集中在同一个实现中。

## 2. 基础相关判断与态射保证

以下理论事实来自《A Scalable Module System》的作者稿，须连同前提使用。[S01]

- **§6.2，Definition 24：** foundation 定义项的类型与等价判断，可由推理规则、判定过程或指称语义给出；论文所述实现通过插件提供基础相关判断。结构良构是另一类、基础无关的判断。
- **§7.3，Definition 37；§10.1：** 结构验证处理引用、作用域和态射结构；完整验证还检查基础相关的类型与等价约束。结构验证通过不能直接替代完整语义验证。
- **§3 的 Partial Morphisms；§7.2，Definition 32：** 部分 view 可以表达未完成映射，未映射内容及相关依赖会被过滤；总性的定义包含元态射及未定义常量的要求。仅观察到若干端点已映射，不足以宣称整个映射总性成立。
- **§7.2，Theorem 34：** 在 regular foundation 前提下，良构态射复合满足规定的结合及恒等性质，总态射复合保持总性；其中项的类型与等价保持要求态射为 total。部分态射不普遍保持源理论的全部结论。

**项目推论。** 候选映射、结构良构的映射和满足所需保持条件的映射应有不同研究地位。部分映射可以携带未解义务参与研究；需要使用某个保持结论时，应核对其确切适用范围。专业方法返回的肯定状态必须说明对应的判断及依据，不能仅凭一个成功标记套用总态射定理。

## 3. 原生内容、公共表达与部分形式化

### 3.1 公共表达并不要求只有一种内部表示

**来源事实。** OpenMath 2.0r2 的 §1.1 区分应用私有表示、公共抽象对象与通信编码；§1.5 以 phrasebook 说明应用侧与公共对象的转换。§2.1、§2.3 规定对象、绑定及名称相关结构。§4.2 的内容字典提供符号意义说明；§4.4.1 允许采用不同类型系统。交换格式与符号说明本身不提供所有应用后端的统一计算语义。[S14]

**项目推论。** 原生文件与可操作公共语义资源可以分别具有明确身份，并通过明确的解释关联连接；目标架构将该解释关联称为语义视图。公开的结构、类型或契约只承担其实际表达的内容；没有公开的科学含义仍应作为未知或待澄清内容保留。公共表示的成立不能由“原件与视图来自同一文件”推出。

### 3.2 未完全形式化内容能够表达什么

**来源事实。** MMT 官方 flexiformal 页面说明其主要关注 OMDoc 的形式子集，也说明已有灵活形式化的实现及使用，其中大量内容由 sTeX 转换而来；该页面同时说明相关文档尚不完整。[S09]

**项目推论。** 这为形式化程度不同的知识共同组织提供了实现依据，但不足以证明任意论文、测量记录、模型文件或经验主张都能自动取得操作语义。本项目可保留原生材料，并仅对已公开且可解释的片段开展相应操作。完全不透明的内容可以被引用、检索或作为研究输入，未公开部分的含义不能由类型标签补出。

### 3.3 导入与解释关系本身有正确性义务

**来源事实。** 《Experiences from Exporting Major Proof Assistant Libraries》§2.1–2.6 描述了不同系统的导出路径及语义保留差异。作者指出，目标侧重检成功与导出过程正确是不同问题；部分导出还弱化或省略了证明内容。[S15]

**项目推论。** 本项目需要分别说明原内容、公共语义资源和解释／导入关系；规范定义见[术语表](../architecture/12-glossary.md)。目标系统内部判断通过，只支持所检查表达及其基础下的结论。针对原始研究要求还需要解释关系的依据；若缺少该依据，应保留未决，不能借目标系统证明掩盖表达偏移。研究记录须能说明实际采用的内容、导入方法、语义基础与转换规则；构建或方法版本可作为来源信息。本项目据此保留必要依据，不要求使用者维护资源版本生命周期。

## 4. 跨逻辑翻译需要额外语义义务

下列事实来自 OMG DOL 1.0 正式规范。[S13]

- **§2.2；§10.2，Definition 2：** 支持某一语言需要相应语义基础；institution 组织签名、句子、realizations、满足关系及满足条件。
- **§9.6.1：** interpretation 的符号对应须形成签名态射，并产生源理论经翻译后由目标理论蕴涵的义务；该种解释要求覆盖源的非逻辑符号。alignment 属于另外的映射关系，不能仅凭其记录或置信值视为已建立的逻辑解释。
- **§10.2，Definitions 6–7：** 理论态射要求目标满足翻译后的源公理；跨逻辑 comorphism 规定签名、句子及模型侧的对应与满足条件，faithful 进一步要求逻辑后承的保持与反映。
- **§2.6：** 解析、静态分析、转换和推理具有不同符合性要求。能处理格式不等于已经提供翻译的语义依据。

**项目推论。** MMT 的共同结构与模块操作可以承载理论关系；跨逻辑翻译所声称的科学或逻辑效果仍须单独说明。借用 DOL／Institutions 的义务不要求把所有研究记录改写为 DOL，也不自动要求同时运行另一套权威知识系统。是否提供某种翻译、保证何种性质，以及哪些义务尚未建立，应由具体语义方法及判断明确表达。

精确等价、单向保持、精化、抽象和近似不能统一取得同一种推论许可。尤其是近似误差、经验支持和现实模型适用性，不能仅由理论结构或符号对应推出；这些内容需要本项目定义相应的判断含义。

## 5. 官方实现与本地装配的静态依据

**来源事实。** 官方 API 文档明确给出 Scala API。官方运行文档给出 Java jar 入口、批处理、交互与服务运行方式；并说明实际使用需要配置语言和应用。官方设置文档提供发行 jar 与源码构建入口，源码构建使用 sbt。[S04][S10][S11]

本次还静态读取官方仓库提交 `71814b0fec9c1f2dbe7d677ab65bb433bc90ec08`，其提交时间为 2026-10-22。该提交的 `Controller.scala` 确有扩展管理、后端、查询和内容存取实现；`Context.scala` 提供上下文与替换数据结构；`src/build.sbt` 声明独立 `mmt-api` 子项目及可执行入口。固定提交用于准确定位所读源码，不表示本项目已选择该构建。[S12]

**项目推论。** 采用 MMT 的实际实现作为依赖具有明确的库及本地进程装配依据。Python 研究核心若需要该能力，可以设计明确的本地 JVM 调用边界；这不等于已经证实 Python 能直接导入 Scala API，也不构成特定 jar、语义库与当前环境的兼容性结论。架构文档宜先约定职责和调用效果，具体构建及依赖版本由实施约定精确固定。

## 6. 对本项目的支持、约束与未解决事实

| 关注点 | 证据支持的推论 | 仍需由项目明确的责任 |
|---|---|---|
| 最少新增机制 | 可复用符号、绑定、结构导入、替换、态射及查询基础设施。[S02][S04][S07][S08] | 研究目标、贡献、候选及多类依据怎样使用这些机制。 |
| 跨领域 | 公共结构允许不同基础；跨逻辑关系可按明确语义义务组织。[S01][S13] | 新知识族的解释、类型／契约和适用条件。 |
| 部分形式化 | 部分映射及灵活形式化内容有理论或实现依据。[S01][S09] | 哪些片段能够操作、哪些条件未解，以及缺失含义的后续研究。 |
| 主动映射发现 | 公共结构和查询为候选检索、结构分析提供输入。[S04][S08] | 候选生成、选择、解释和性质建立；不能把查询关系直接当作已核验 view。 |
| 多类依据 | 公共类型／等价判断有明确范围。[S01][S06] | 求解器结论、反例、近似保证与经验材料各自的支持含义，不能统一伪装为形式定理。 |
| 历史与来源 | 理论及表达对象可被明确引用。[S02][S04] | 实际研究内容、解释、规则来源与判断依据的关联，以及修改后使用时的范围核对。 |

现有来源没有证明：本项目所需全部语义库或导入器已经存在；任意新映射能够自动发现；任意原生内容能够无损进入公共表示；结构验证、完整形式验证和现实适用性可以互相替代。官方 flexiformal 文档完整度、具体发行构建与所需扩展的精确对应，也不能由本文列出的接口能力直接推出。

本次核查没有安装或运行 MMT、Hets 或其他框架，没有改变工程实现，没有据此给出性能、规模或整体最优判断。上述事实边界不影响采用理论前提、公开责任和逻辑推导进行架构论证，但必须限制相应结论的强度。

## 7. 一手来源与定位

所有网页和源码均于 2026-11-09 核查。动态文档按本次读取内容使用，不宣称代表所有发行构建。PDF 以正文节号定位，不混用查看器页码。

- **S01｜Rabe、Kohlhase，《A Scalable Module System》。** [作者全文](https://kwarc.info/people/frabe/Research/mmt.pdf)，2012-12-17 作者稿；§3 Partial Morphisms、§6.2 Definition 24、§7.2 Definition 32／Theorem 34、§7.3 Definition 37、§10.1。已取得全文并在内存中提取文字核对。
- **S02｜MMT 官方语言文档：Modules。** [正文](https://uniformal.github.io/doc/language/modules.html)，Theories、Views、Morphisms、Implicit Morphisms。
- **S03｜MMT 官方语言文档：Symbol Declarations。** [正文](https://uniformal.github.io/doc/language/declarations.html)，Constants、Imports/Inheritance between Theories、Includes、Structures、Rules。
- **S04｜MMT 官方 API。** [正文](https://uniformal.github.io/doc/api/)，API 定位及 Operators and Conversions／Objects。
- **S05｜MMT 官方 API：The Controller。** [正文](https://uniformal.github.io/doc/api/controller.html)，内容、后端、扩展、解析、检查、查询与化简职责。
- **S06｜MMT 官方 API：Type Checking。** [正文](https://uniformal.github.io/doc/api/checking/)，Judgment 表及规则扩展说明。
- **S07｜MMT 官方 API：Extensions。** [正文](https://uniformal.github.io/doc/api/extensions/)，Loading Extensions、Writing Extensions、Extension Interfaces。
- **S08｜MMT 官方 API：Queries。** [正文](https://uniformal.github.io/doc/api/queries.html)，QMT、Evaluation、Extending the Query Language、Querying via HTTP。
- **S09｜MMT 官方语言文档：Flexiformal Knowledge。** [正文](https://uniformal.github.io/doc/language/informal.html)，形式子集、sTeX 来源及文档完整度说明。
- **S10｜MMT 官方运行文档：Running MMT without a GUI。** [正文](https://uniformal.github.io/doc/setup/running.html)，Run Modes、Customizing MMT、Other Ways to Run MMT during Development。
- **S11｜MMT 官方设置文档。** [正文](https://uniformal.github.io/doc/setup/)，Requirements、Get the MMT jar file、Setup MMT。
- **S12｜MMT 官方仓库固定提交。** [提交](https://github.com/UniFormal/MMT/commit/71814b0fec9c1f2dbe7d677ab65bb433bc90ec08)；[Controller.scala](https://github.com/UniFormal/MMT/blob/71814b0fec9c1f2dbe7d677ab65bb433bc90ec08/src/mmt-api/src/main/info/kwarc/mmt/api/frontend/Controller.scala)，第74、87、89、115、338、534行；[Context.scala](https://github.com/UniFormal/MMT/blob/71814b0fec9c1f2dbe7d677ab65bb433bc90ec08/src/mmt-api/src/main/info/kwarc/mmt/api/objects/Context.scala)；[build.sbt](https://github.com/UniFormal/MMT/blob/71814b0fec9c1f2dbe7d677ab65bb433bc90ec08/src/build.sbt)，第212、214、234行。
- **S13｜OMG DOL 1.0 正式规范。** [规范 PDF](https://www.omg.org/spec/DOL/1.0/PDF)，formal/18-09-02，封面 October 2018；§2.2、§2.6、§9.6.1、§10.2 Definitions 2／6／7。已取得全文并在内存中提取文字核对。
- **S14｜OpenMath 2.0r2。** [官方标准目录](https://openmath.org/standard/)；[规范正文](https://openmath.org/standard/om20-2019-07-01/omstd20.html)，正文标示 Version 2.0r2、July 2019；§1.1、§1.5、§2.1、§2.3、§4.2、§4.4.1。这里只使用这些章节的表示、转换及类型职责。
- **S15｜《Experiences from Exporting Major Proof Assistant Libraries》。** [作者论文](https://arxiv.org/html/2005.03089v1)，2020，§2.1–2.6；用于核对导出和目标侧重检的边界，不引用其性能数字作本项目预测。

[S01]: https://kwarc.info/people/frabe/Research/mmt.pdf
[S02]: https://uniformal.github.io/doc/language/modules.html
[S03]: https://uniformal.github.io/doc/language/declarations.html
[S04]: https://uniformal.github.io/doc/api/
[S05]: https://uniformal.github.io/doc/api/controller.html
[S06]: https://uniformal.github.io/doc/api/checking/
[S07]: https://uniformal.github.io/doc/api/extensions/
[S08]: https://uniformal.github.io/doc/api/queries.html
[S09]: https://uniformal.github.io/doc/language/informal.html
[S10]: https://uniformal.github.io/doc/setup/running.html
[S11]: https://uniformal.github.io/doc/setup/
[S12]: https://github.com/UniFormal/MMT/commit/71814b0fec9c1f2dbe7d677ab65bb433bc90ec08
[S13]: https://www.omg.org/spec/DOL/1.0/PDF
[S14]: https://openmath.org/standard/om20-2019-07-01/omstd20.html
[S15]: https://arxiv.org/html/2005.03089v1
