# 阶段四：自动跨研究采用契约

本契约覆盖已有纯整数函数的发现、有限参数对应、新用途评价与完整保存。理论方向见[方向复核](../../research/stage4-directional-reassessment.md)，实际运行事实见阶段四执行记录；项目进度仍以根 README 为准。

## 入口与语料

公开 CLI 保留 submit、advance、inspect。新增 query.operation=adopt；目标用 theory、precondition_ref、postcondition_ref 和目标自身 Archive/source 列表表达，goal 保留 formal_target、formal_domain、interpretation_basis 和 acceptable_evidence 的既有语义。调用方不提供 function_ref、bindings 或提供方契约。完整例子见 examples/native_adopt_clamp.json；目标三段性质不引用来源函数。

--knowledge-dir 默认 .kernal/knowledge，要求 Noema/knowledge Archive。历史来源为当前 SQLite v3 工作区内其他研究的原生函数成果，包括条件化成果；不导入旧 v1/v2 工作区。没有作者目录时仍可发现历史成果。研究核心通过只读查询准备候选和实际输入，方法不直接读数据库。inspect 不扫描作者知识或启动求解器。

## MMT 内容与发现

函数声明使用 tag http://noema.local/discovery?Contract?integer_function，并以原生 link 分别指向 precondition、postcondition；可重复列出不同 assumption、condition 链接。标签/链接是内容角色，不是支持判断。前置条件与函数参数按位置对应，后置条件增加末尾整数结果；不依赖变量名称。

MMT v27 的 tag、link、meta 含义不同：tag 为标签，link 为 URI，meta 为对象项。Theory.meta 是元理论，与普通 metadata 无关。Worker 对冻结内容调用原生 MMTExtractor 构建内存 depstore，执行真实 QMT Paths(IsConstant)，再通过 getTags/getLinks 读取声明契约。每页默认32项，支持显式 offset/limit，单页上限256。未标注资源可作依赖；坏标注形成诊断。查询不建立科学判断。

加载次序用 MMT KeywordBasedParser 与原生命名空间/路径解析估计模块依赖，完整解释后再取得真实声明。首批支持 LF 元理论及普通 include 的多文件依赖；复杂参数化模块不因能够保存就自动进入函数采用片段。选择后的源闭包以解析对象中的引用、契约端点及 uri_source_map 定位，保留完整文件和它们可恢复所需的依赖、manifest。一次发现会记录实际扫描的作者文件；采用评价只组合目标和候选实际闭包。不存在隐式联网补载。

## 有限采用与判断

来源参数绑定取值为目标 Int 参数或目标前/后置契约展开后出现的精确整数文字，允许重排、重复和常量特化。绑定枚举是完整有限集合，每次评价最多处理64组并受时间预算约束。它不合成新常数、算术输入转换或输出转换，也不寻找方程求值路线。绑定由 MMT 同时替换与 Lambda 构造完成，不能用显示名称推断符号同一性。

每项采用检查：目标域非空；来源声明条件下的域非空；来源函数满足来源后置条件；目标域覆盖来源前提；来源保证足以推出目标保证；最终 Python AST 与 MMT 项往返一致且最终源码满足目标。来源条件、假设以及目标必要条件都单独在未收窄的目标域上评价。支持范围内的条件自动检查；不支持或未建立的条件保留，不作为隐藏缩域手段。

首次评价重新检查来源契约，不直接继承来源判断。所有 solver 结果保留 method_support 含义；目标只接受 formal_proof 时保持开放。目标覆盖、一致和不加码仍由显式目标对应及实际条件评价；额外限制、偏好和未确认解释不由函数检查自动回答。

一个被目标接受、全部必要义务已建立的结果即可回答存在性目标；不需要排除其他来源或完成整个搜索。多项已获得的候选均保存，不默认排序、唯一或最优。候选反例、不适用、unknown、unsupported、超时和运行失败分别保留；搜索没有找到符合当前规则的采用关系不等于目标无解。

## 身份、恢复与保存

精确直接复用保留源对象引用，新用途创建独立判断和 checked_function_adoption 关系；参数变化生成派生函数。派生函数保存可供下一研究发现的契约、实际闭包及继承条件。条件再次评价保留已有派生候选身份。来源 Archive 尚无对象时保存 KnowledgeFragment 快照。

采用关系记录源、结果、当前问题、绑定、新判断和依据；开放条件同时见关系及判断。历史判断不被新判断覆盖。相同 URI 不同内容在不同候选中隔离处理；同一次必要闭包冲突则拒绝该候选，不能覆盖或改名混用。

采用进度是独立 StudyRecord 内容，不伪造问题分解 continuation。每次 advance 至多执行一个方法步骤；发现分页或绑定批次耗尽时保存游标，再次推进继续。新作者内容或历史成果形成新输入；失败或 unknown 不在相同预算下无限重试，增加预算允许重试未完成检查。已有结果依然指向当时的快照。

搜索结果独立报告 exhausted、complete、scope、unique=not_claimed。unknown、未完成发现、不可用候选等阻止完整搜索声明，但不阻止其他合格结果满足存在性目标。结果、判断、采用关系、进度和实际依据由 Core 一次事务纳入，失败不推进游标。继续使用 v3 对象表，无新增数据库迁移。
