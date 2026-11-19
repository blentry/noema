# 阶段四方向性架构复核

核查日期：2026-11-11。本文针对阶段四的方向选择复核一手理论、标准、官方文档及固定版本源码，不设计字段、算法或接口，不按性能基准排名。来源事实、适用边界与 Noema 推论分开记录。

## 结论

上一轮提出的受限阶段四范围仍适合当前工程：以结构化 MMT 目标为输入，在 Int/Bool 与 QF-LIA 范围发现已有函数、评价其新用途，并保存新判断。联网核查未找到能够取代“语义候选发现与契约适用性判断分离”的通用理论或标准；但发现两处方向应调整。

1. **让内容原生查询承担各自擅长的发现工作。** 作者 MMT Archive 的候选发现应以 MMT/QMT 语义查询为优先方向；SQLite 研究成果仍由研究核心按只读来源视图暴露。统一的是研究核心理解的候选及其证据，不是把 MMT 内容、研究状态和 provenance 再复制进一个新的通用知识图谱。QMT 不是适用性判断器，也不覆盖 SQLite 中的研究产物。
2. **分开目标满足、检索完备性与来源唯一性。** 对“找到一个满足契约的函数”这一存在性目标，一个经允许依据验证的函数就是见证；其他来源尚未检查或结果未知，不会使该见证失效。多个有效函数应作为不同候选保留，不按未经目标授权的全局分数排序。只有目标明确要求唯一、最优，或需对整个来源集合作判断时，穷尽检索才是完成该项要求的前提。

其余主要选择得到支持：类型／签名与结构查询适合缩小候选集；候选是否能用于新目标，仍由方向明确的行为契约和指定判断依据决定。一个新用途有自己的适用性判断；来源判断不能仅因共享对象而继承。向量或 LLM 检索可以成为更大语料或较弱输入条件下的召回手段，不宜成为本阶段的语义权威。

## 方向比较

### 组件检索与行为适用

Zaremski 与 Wing 的组件匹配工作将 retrieval 视为按 query 从库中找匹配组件，将 reuse 视为后续适配环境。其匹配区分先筛选签名，再比较形式化规格；规格匹配可以是有方向的，不要求双方等价。论文 §6.1 的 `Retrieve` 结果是匹配组件集合，且展示多个行为不同的实现都可满足同一 query。见[作者论文](https://www.cs.cmu.edu/~wing/publications/ZaremskiWing97.pdf)，DOI [10.1145/261640.261641](https://doi.org/10.1145/261640.261641)。

Pahl 的组件匹配模型明确区分签名兼容与契约推理：提供方需在需求方允许的输入域内满足前置条件，并提供足以满足需求后置条件的行为；结构子类关系不能代替逻辑蕴涵。见[作者存档论文](https://doras.dcu.ie/16144/1/An_Ontology_for_Software_Component_Matching.pdf) §4.1–4.2。该模型的范围是软件组件契约，不是科研知识间任意异构关系的通用匹配定理。

Benveniste 等对 Assume-Guarantee contract 的精化与组合各自规定语义及组合假设；组合并非只凭端点接合自动成立。见[报告原文](https://hal.science/hal-00757488/document) §V-B–D。Synquid 则把精化类型合成和候选检查分开：候选须满足目标 refinement type；搜索分解不完备并不削弱已通过检查候选的 soundness。见[作者论文](https://arxiv.org/pdf/1510.08419v3) §2–3 与附录 A。程序 synthesis 的逻辑范围不能推广成通用科研自动化。

**对 Noema 的推论：**保留“结构／签名检索 → 新用途契约判断”的方向，不能把名称相似、类型匹配、来源研究成功或检索排名当成新用途支持。更关键的是，规格匹配通常产出一个集合；soundness 的对象是一个经验证的匹配，不是“该来源是唯一匹配”。所以阶段四原提议的“只有穷尽全部来源且唯一才回答”把存在性目标和检索完备性绑在一起了。对存在性目标应允许一个有效 witness 回答，同时独立说明搜索是否完整及是否发现其他候选。

### MMT/QMT、语义网与本地知识来源

Rabe 的 QMT 论文把 MMT 查询语言定位为形式数学库查询，区分面向对象的查询与基于关系索引的查询，并讨论组合多种查询范式。论文中更强的对象统一搜索依赖单独配置的 MathWebSearch 扩展，不能视为每套 MMT Controller 都天然提供的行为。见[作者论文](https://kwarc.info/frabe/Research/rabe_querying_12.pdf) §1–2、§6。

MMT 官方 [Queries 文档](https://uniformal.github.io/doc/api/queries.html)说明 QMT 查询建立在 MMT ontology/T-box/A-box 上。固定版本 [QueryEvaluator.scala](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/ontology/QueryEvaluator.scala) 中，`Paths` 与 `Related` 等查询使用 relational store。Archive relational 投影由 import/build 生成，并需要明确加载，见[Archive 文档](https://uniformal.github.io/doc/archives/)。这些事实支持 MMT-native retrieval 作为作者数学内容的方向，不证明当前 Noema Worker 已经在使用完整 QMT relational 索引。

固定 v27 [RelationalExtractor.scala](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/ontology/RelationalExtractor.scala) 对 Theory.meta 元理论关系的抽取不能推导出它也索引了所有 declaration metadata；其 Constant 路径记录声明、类型和定义依赖，没有把 `Constant.metadata` 键值作为对应 relational facts。当前项目的 [WorkerMain.scala](../../src/kernal/worker/src/main/scala/noema/WorkerMain.scala) 从显式快照读取 source；[`SemanticOperations.query`](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala) 只实现单 theory 声明名、完整类型项和显式依赖查询，尚未成为跨 Archive 候选服务。该事实限制了当前实现能力，不否定 MMT/QMT 的整体查询方向。

W3C [RDF 1.1](https://www.w3.org/TR/rdf11-concepts/)将图定义为主谓宾三元组；[SPARQL 1.1](https://www.w3.org/TR/sparql11-query/)定义图模式查询；[OWL 2 Direct Semantics](https://www.w3.org/TR/owl2-direct-semantics/)定义本体解释与 entailment。这些是有标准语义的关系查询与推理机制，适用于明确表示在其模型中的事实；它们不会自动解释 Noema 的函数前置／后置条件，也不会自动将 MMT 声明变为兼容的 RDF 知识图谱。阶段四引入额外全局图作为第二份可写事实来源，没有理论依据支撑其必要性。

**对 Noema 的推论：**调整候选发现的架构方向为 **MMT/QMT 优先处理作者 MMT Archive，Noema Core 以只读视图纳入 SQLite 研究成果**。二者通过统一的研究查询语义协作，但保留各自权威内容。既有研究记录不在 MMT relational A-box 中，不能只查 MMT Archive 就声称搜索完备；反过来，QMT 返回的结构关系也不构成适用判断。当前 QMT Worker 对 Archive relational load/build 的使用尚未运行验证，这项实现前提仍需按阶段四验收检查。

### 信息检索与代理记忆

CodeSearchNet 把自然语言到代码的语义搜索作为相关性检索问题，并使用文档与代码配对、人工相关性标注。见[数据集与论文](https://arxiv.org/abs/1909.09436) §1–4。CodeBERT 探索自然语言／程序代码的联合表示及代码搜索任务，见[作者论文](https://arxiv.org/abs/2002.08155) 摘要、§1、§4。二者展示了学习式候选召回的先进实践，但其相关度不是类型证明或契约蕴涵；研究对象和监督数据也不同于本地 MMT 形式契约。

RAG 使用 dense vector index 取回文本，再由生成模型完成知识密集任务；作者将 FEVER 的支持、反驳和信息不足作为学习分类任务报告，而没有提供对 Noema 式目标的形式保证。见[原始论文](https://arxiv.org/abs/2005.11401) §1–2、§4。Generative Agents 依赖相关性、近因性、重要性检索对话记忆以支持行为规划；作者也记录错误或不完整记忆检索。见[论文](https://arxiv.org/abs/2304.03442) §3、§8。MemGPT 研究的是有限上下文与外部存储间的分层 paging，见[原始论文](https://arxiv.org/abs/2310.08560) §1–2。它们面向开放文本检索、生成或代理上下文管理，不是科学论证、来源判断或形式契约合成方法。

Ontology Alignment Evaluation Initiative 是持续的本体匹配评估协作实践，提供对齐系统和数据集的共同评估语境；它不是规定系统语义的国际标准，也不意味着本项目需要引入通用 ontology matcher。见[OAEI 官方项目](https://oaei.ontologymatching.org/)。

**对 Noema 的推论：**暂不把 embedding、RAG 或 agent memory 设为阶段四主检索机制。未来语料或用户输入扩大后，它们可以提供额外召回候选；候选之后仍需回到明确语义身份、实际内容闭包和专业适用性检查。检索召回率或模型相似度不能支持采用结论。

### 证据、来源与多个候选

W3C [PROV-DM Recommendation](https://www.w3.org/TR/2013/REC-prov-dm-20130430/)将实体、活动、使用、生成、派生与来源关系组织为 provenance 数据模型，支持追踪什么内容由什么活动产生；它不定义派生对象的科学命题必然为真。见 §2.1.1–2.1.3、§5.1.1、§5.2、§5.5。

SEPIO 将 proposition、claim/assertion、evidence line、data item 与生成／评价活动分别建模，原文也明确 evidence 与 provenance 是相关但不同的信息。其例子保留同一命题的支持与反驳断言。见[作者论文](https://ceur-ws.org/Vol-1747/IT605_ICBO2016.pdf) §II–V。它起源于生物医学知识整合；尽管作者力求 domain-independent 且可扩展，不能当作所有科学领域的证据权重规则。Eshghi 与 Kowalski 的溯因逻辑编程允许受 abducible 谓词和完整性约束限制的多个互不相容解释。见[作者论文](https://www.doc.ic.ac.uk/~rak/papers/ALP-NAF.pdf)“Alternative Hypotheses”节。该结果说明在明确假设下保留分支有成熟理论先例，不支持无界生成假设。

**对 Noema 的推论：**复用、派生与科学支持属于不同关系；新目标必须拥有针对新上下文的判断与条件。多个互不相支配候选应作为多个研究候选保存，不能合并成单一评分。若形式目标只是存在一个合格结果，发现任一被充分支持的结果就可回答；若目标包含唯一性／最优性等额外要求，应将其作为独立目标义务而非默认检索政策。

## 阶段四决策建议

| 方向选择 | 复核结论 |
|---|---|
| 作者知识与当前 SQLite 研究成果均可作为来源 | 保留；分别经 MMT/QMT 与 Core 只读来源视图发现。语料仅是本地明确定义的集合，不能声称全局唯一。 |
| 类型／结构或相似检索直接决定是否采用 | 否决；只用于召回或排除明显不兼容候选。行为适用性仍由明确范围内的契约判断建立。 |
| 唯一 source+mapping 且穷尽整个来源集才可回答 | 调整；已验证 witness 可回答存在性目标。独立记录检索是否完整及来源集合是否唯一；多个已验证候选保留为备选，不排名。 |
| 在阶段四引入 embedding/LLM 作为主要科学发现方式 | 推迟；它们可作为以后更大、非结构化语料的候选召回技术，不能替代目标语义和契约判断。 |
| 将 PROV 来源关系当作判断继承或科学支持 | 否决；来源记录 provenance，新上下文适用性与证据判断必须独立。 |
| 扩大到自然语言目标、任意映射或跨基础组合 | 推迟；当前阶段理论来源支持在小型显式契约域内验证端到端闭环，不支持把此实现外推为通用自主研究。 |

“目标已找到一个可接受 witness”“对局部候选集合的检索已完整”及“当前搜索范围中仅有一个来源”是三个不同结论。阶段四可报告其中适用的一项，不应把后两者作为第一个结论的默认前提。若任务目标要求全局或唯一性结论，当前本地语料和受限查询自然不能支持这种承诺。

## 核查限制

本次按源论文、W3C 标准、MMT 官方文档与固定 v27 源码复核；不以运行 benchmark 比较框架，不声称测得候选召回率或现实科学效力。当前 Worker 是否能在阶段四所需的 archive 配置中装载 QMT relational 索引，以及该索引的编辑后重建策略，尚未通过本工程运行验收。该实现核查不改变本次关于检索与判断职责分离的方向结论。

## 阶段四实现补充

固定 v27 原生读取确认使用 tag + link 表达候选及 URI 契约端点；meta 是对象项。当前实现使用 MMTExtractor 在冻结快照内重建内存 depstore，再执行 QMT，不以磁盘 relational build/load 服务为前置。该窄路径有实际执行检查，不能推广为任意 QMT 表达都可用。实现边界见[阶段四契约](../architecture/interfaces/stage4-contract.md)，执行事实见[阶段四记录](stage4-acceptance-2026-11-11.md)。
