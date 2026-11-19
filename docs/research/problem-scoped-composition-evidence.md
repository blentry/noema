# 问题范围内的目标细化与知识组合：一手理论依据

核查日期：2026-11-10（Asia/Shanghai）。本文记录阶段一采用的方向性论据：以现实问题范围锚定目标；将目标逐步操作化为可处理的问题；按问题组合足够且连贯的知识；明确假设、方法能力和依据。本文区分来源事实、Noema 的设计推论与理论不能支持的承诺。没有安装软件、运行原型、执行科学方法或作性能比较。

## 1. 来源结论概要

| 来源 | 实际提出的机制 | 可供 Noema 借鉴的方向 | 不能直接推广的部分 |
|---|---|---|---|
| Zave 与 Jackson，Four Dark Corners | 形式词项必须指称现实；区分定义、断言、需求、规格与领域知识；以 subject matter 限定目标解释 | 原目标应锚定对象和范围；操作化须保留它为何服务目标 | 论文处理软件需求的形式面，不提供自动理解自然语言的方法 |
| Letier 与 van Lamsweerde，FSE 2002 | 将 AND/OR 目标细化到 agent 责任及操作；对操作化给出完整、一致、最小三项正确性义务 | 对每个候选操作化分别核对覆盖目标、不矛盾、不额外限制；模式可以揭示直觉草案漏掉的前提 | 形式语义针对软件操作与目标表达；不能要求开放科研目标全部可形式证明 |
| Falkenhainer 与 Forbus，AI 1991 | 以领域理论中的细粒度条件化模型片段，按 scenario 和 query 组合最有用、连贯且足以回答问题的模型 | 将问题驱动组合提升为研究主线；显式表示片段的结构、假设、作用范围及关系 | 实例是工程物理模型；算法预设结构化词项查询、已知近似有效范围和特定结构分解 |
| Fensel 等，UPML，IJCAI 1999 | 区分 task、problem-solving method、domain model、ontology，以 bridge/refiner 说明对应和逐步细化 | 目标、方法能力、知识内容和映射不应混为一种契约 | 复用是半自动的；Task Solvability 约束假定前提满足时目标可达，不适合一般开放研究 |
| Eshghi 与 Kowalski，FGCS 1988 | 溯因候选受 abducible 范围和完整性约束；多个解释可以并存，并由后续观察区分 | 系统可以提出候选假设，但须标候选状态、作用范围、约束和依据 | 该形式框架不等于可无界发现任意学科的科学规律 |

这些来源互补而不构成一个可直接照搬的统一方法。Noema 采用其职责划分、满足关系和问题驱动组合原则，不声称任一理论已解决通用科研自主性。

## 2. 目标必须有现实指称与问题范围

**来源事实。** Zave 与 Jackson 指出，形式表示中的原始词没有内禀的形式意义；其现实含义来自 designation。论文分别说明：definition 扩充形式词汇而不约束现实；indicative assertion 对现实作可真假的陈述，需要验证。见 §2，PDF pp.3–4。

同一节的 zoo-turnstile 例讨论 goal regression：若只给“未付费者不得入园”的目标，设计者可能不断将目标上推到提高动物园利润、出售土地等目的。作者指出，工程目标之所以有界，是因有明确 subject matter；他们建议连同目标给出具体研究对象及可观察现象，用以限定可考虑的满足策略。见 §2，PDF pp.4–5。

论文 §1（PDF p.2）概括核心关系：正确规格与适当领域知识共同支持需求满足。§2 区分定义与断言；§4.1讨论机器内状态、环境状态及可观察信息的不同地位。

**项目推论。** Noema 将用户原始目标及其研究对象／问题范围作为稳定的语义锚点。系统可以提出更细的操作问题、假设和范围外研究支路，但不能在不说明的情况下把原目标替换为另一个更宽的目的。实际对象的同一性、测量与可观察事实要有 designation 或来源；纯定义不能伪装成经验事实。

非专业使用者只需提供实际目标、偏好和不可由现有资料推断的现实信息。系统内部的词义歧义、知识缺项及方法能力不足，不是让使用者自行设计专业桥接的理由。

## 3. 操作化是有证明义务的设计活动

**来源事实。** Letier 与 van Lamsweerde 把 goals 分为 AND/OR refinement 结构；目标可以涵盖高层意图、软件 requirements 和 environment assumptions。操作化把声明性性质目标映射为 agent 应承担的操作规格。见 §1及操作模型定义，PDF pp.1–4。环境 agent 负责的目标作为 assumptions 或 normative policies，不能强加给软件承担。见 discussion，PDF p.10。

该文 Definition 3 将目标 G 的操作化表示为针对 operation model 的一组 required conditions {R1,…,Rn}。在论文使用的形式语义中，正确操作化须同时满足：

1. **Completeness：**`[|R1|], …, [|Rn|] |= G`。该组操作条件支持形式化目标。
2. **Consistency：**`[|R1|], …, [|Rn|] |≠ false`。操作条件集不能不相容。
3. **Minimality：**`G |= [|R1|], …, [|Rn|]`。操作要求不能比原目标更强，从而避免为满足目标添加不必要的限制。

见 §3 Definition 3，PDF pp.4–5。§4.2.2（PDF p.7）指出，凭直觉作出的第一版操作化常会不完整；将其与适用的 refinement pattern 匹配可以指出缺失操作前提。模式的意义是引导规范化推导并给出对应的证明义务，不是声称每个研究目标都属于其模式库。

**项目推论。** 每个目标细化／方法采用方案，须说明它如何覆盖原目标、内部是否相容、是否引入额外限制。可形式化时用所声明 foundation 内的蕴涵与一致性依据；不能形式化时由相应方法提供语义或经验评价，或标未知。证据类型和操作化义务分开记录，不能把方法支持伪装成上述形式蕴涵。

KAOS 的严格正确性语义只适用于其形式化 goal、operation model 和 agent 责任前提。对近似、非功能或开放科研目标，可使用同样三类检查问题，但不能宣称已得到 Definition 3 意义下的证明。原始目标对应关系和研究对象范围仍是独立义务。

## 4. 问题驱动组合足以回答目标的知识

**来源事实。** Falkenhainer 与 Forbus 将 compositional modeling 定义为从一般 domain theory、特定 scenario 的结构描述和关于行为的 query，组合出足以回答 query 的 scenario model。见 §1.1，Artificial Intelligence 51 (1991), pp.97–100。

其模型片段是条件化对象。Definition in §2.1（pp.102–103）把 fragment 表为 `(I,A,O,R)`：I 是适用的结构条件，A 是相关性、抽象或近似假设，O 是行为运行范围，R 是对对象及参数的定性／定量关系。§2.3（pp.107–110）将假设分成 simplifying assumptions 和 operating assumptions；assumption class 对一个选择维度规定互斥备选及激活条件，激活后恰选其一，不相关时忽略。Domain-specific constraints 表达组合片段的必要依赖。

其算法包含 model composition、use/validation 和必要的 model revision，见 §3 开头（约 pp.112–113）。选择时“sufficiency must dominate”：模型须相关，涵盖 query 所需对象和参数，并有足够准确性；随后才减少无关细节和解题成本，见 §3（约 pp.114–115）。对未知系统行为，作者允许场景模型依赖显式假设；分析若发现假定与导出行为冲突，可用结果修订模型。

**适用限制。** §1.1（pp.99–100）明确列出算法预设：scenario 分解是严格结构 part-of 层级；使用者／接口先将需求表达为 requisite modeling terms，算法靠匹配这些词项，不进一步推断 query 隐含的信息需求；每个近似已有可先验检查的有效范围。作者指出，在缺少这些先验条件时，推理近似的成本／精度权衡可能与不采用近似同样昂贵。该理论主要针对工程物理模型，不提供跨所有学科的共同模型计算器。

**项目推论。** Noema 的主线从研究问题构造知识组合，而不是把完整问题和方法绑定成静态资源目录查询。模型组合中的“fragment”可按语义基础对应到理论片段、数据关系、程序契约或模型；具体合成规则属于相应方法，不能把物理 fragment 算法冒充通用演算。

组合的必要条件是目标性质的覆盖和内部一致；相对最小只在存在领域认可的比较规则时做。如果多种组合在不同条件下互不支配，返回多个候选及其条件，不以一个全局复杂度分数隐藏取舍。

## 5. 方法复用与能力描述的边界

**来源事实。** UPML 将 Task、PSM、Domain Model 与 Ontology 作为不同 specification components，使用 bridge 表达不同部分之间的对应，refiner 表达逐步专化。见 §2、§4，PDF pp.16–20。其目标是通用问题求解方法的半自动复用，要求组件说明可供知识工程师理解且基于形式表达。

UPML 的 T2（§4，PDF pp.17–18）明确假设 ontology axioms、method preconditions 和 assumptions 在给定 domain/case data 下成立时，task goal 可由该方法达成。T3 是可选的假设／前提最弱化义务。其 §7 outlook 指出，自动生成 bridge 还要求库提供方共享一部分对象层 vocabulary；共享元语言本身不足。

**项目推论。** Task／Method／Domain 的分工有助于表达作者契约：作者提供问题类别、能力、输入语义、前提、输出保证和支持方法；系统据此为具体目标寻找与组合知识，不要求使用者编排过程。但不能采纳 T2 为 Noema 所有研究问题的前提；开放目标可能尚不可解。没有能力不能由 profile 声明补出。共享词汇有助于提出候选映射，语义适用性仍需核查。

OWL-S 1.1 把 discovery profile、process behavior 与 grounding 区分；§4.1指出 Profile 与 Process 可各自合法却相互矛盾。文档是 2004 W3C Member Submission，不是 W3C Recommendation。该例进一步说明：描述和接口符合性不证明实际操作契约一致。[OWL-S submission](https://www.w3.org/submissions/2004/SUBM-OWL-S-20041122/)。

## 6. 候选假设与未解决分支

**来源事实。** Eshghi 与 Kowalski 的 abductive logic programming 将候选解释限制在声明的 abducible predicates，并使用 integrity constraints 约束解释；多个 alternative hypotheses 可并存，后续证据帮助区分。见 *Abduction Compared with Negation by Failure*, FGCS 1988, pp.235–239。[作者原文](https://www.doc.ic.ac.uk/~rak/papers/ALP-NAF.pdf)。该机制不宣称能自动发现任意学科的假设。

Horvitz 的 mixed-initiative 原则要求考虑用户目标不确定性、对话打扰成本及帮助精度；允许系统在未完全解决时仍给正确的部分帮助，见 CHI 1999 principles 2、4、5、8、11。该文是交互研究，不是科学判断理论。[作者原文](https://erichorvitz.com/chi99horvitz.pdf)。

**项目推论。** Noema 在当前明确解释的概念范围内可以提出新的候选假设；候选须标明其类型、来源、上下文、依赖和待核查约束。新增基本概念或现实指定是知识创作／澄清缺口，不能由假设生成暗中补造。相容的假设上下文可以局部并存；出现冲突时只排除对应组合。无需采用全局自动 truth maintenance。无法推断的目标偏好或现实事实才交使用者澄清；专业知识缺项属于 Noema 的研究或创作任务。

## 7. 阶段一方向结论

将“作者给每项知识填契约，系统按契约检索”提升为：

> **以有明确研究对象和范围的原始目标为根，通过有依据的目标细化和问题驱动组合，为当前问题构造足够且一致的知识—方法组合；对细化的完整性、一致性和是否加码分别论证；在规则可比时相对简约，其他候选保留为显式分支。**

创作者准备可复用的知识片段、词义／designation、适用范围、操作能力、关系及已有依据，但不必预列未来用途。Noema 的公共知识内核使用 MMT 完成结构操作，研究核心组织目标与状态，策略选择候选组合和后续工作，方法负责语义合成和依据解释。发现、组合和推理的能力缺口由系统记录，不转嫁给非专业使用者。产物按“已满足目标”“条件化部分结果”“未完成义务”区分。

本结论是综合不同领域理论后的项目架构选择，不宣称现有任一理论能直接解决 Noema 的开放科研问题。KAOS 的三项定义、Compositional Modeling 的最小 scenario model、UPML 的能力复用、溯因假设和混合主动交互各自承担不同责任，不应合并成一条通用的逻辑证明规则。

## 8. 一手资料定位

- **Falkenhainer & Forbus, “Compositional Modeling: Finding the Right Model for the Job,” Artificial Intelligence 51 (1991), 95–143。** [作者/研究组原文](https://www.qrg.northwestern.edu/papers/Files/QRG_Dist_Files/QRG_1991/FalkenhainerForbus_1991_CompModeling.pdf)，§1.1 pp.97–100、§2.1–2.3 pp.102–110、§3 pp.112–127、§6.1 pp.138–140。PDF全文实际读取；术语及局限按正文页码引用。
- **Letier & van Lamsweerde, “Deriving Operational Software Specifications from System Goals,” FSE-10 (2002)。** [作者全文](https://www.info.ucl.ac.be/~avl/files/FSE02.pdf)，§1、§3 Definition 3、§4.2.2，尤其 PDF pp.4–7。PDF全文实际读取。
- **Zave & Jackson, “Four Dark Corners of Requirements Engineering,” 1996 author draft。** [作者全文](https://www.pamelazave.com/4dc.pdf)，§1、§2（designation / definition / assertion / goal regress）、§3、§5。全文实际读取。
- **Fensel et al., “UPML: A Framework for Knowledge System Reuse,” IJCAI-99 (1999)。** [IJCAI proceedings PDF](https://ijcai.org/proceedings/1999/0003.pdf)，§2、§4、§7，PDF pp.16–21。全文实际读取。
- **Eshghi & Kowalski, “Abduction Compared with Negation by Failure,” FGCS 1988。** [作者全文](https://www.doc.ic.ac.uk/~rak/papers/ALP-NAF.pdf)，pp.235–239（Conditional Answers, Integrity Checking, Alternative Hypotheses）。全文实际读取。
- **Horvitz, “Principles of Mixed-Initiative User Interfaces,” CHI 1999。** [作者全文](https://erichorvitz.com/chi99horvitz.pdf)，Principles 2、4、5、8、11 与 Dialog as an Option for Action。论文用于交互澄清原则，不用于科学真值。
- **OWL-S 1.1。** [W3C Member Submission](https://www.w3.org/submissions/2004/SUBM-OWL-S-20041122/)，§3–4.1、§6。核对 Profile、Process、Grounding 职责及 profile/process 表述可能冲突；该文档不是 W3C Recommendation。

### 参考文献边界

MMT 仍是 Noema 已选的公共结构内核，不是本轮的待选项。上述来源没有证明任何具体框架的运行成本、搜索覆盖率、用户参与率或跨学科普适性。本文不以来源作者报告的成功案例或性能数字作为 Noema 的架构排名；只依据其明确的对象定义、理论条件、正确性关系和作者承认的适用范围进行推导。
