# 阶段五方向复核与实施依据

调研：2026-11-11；实现核对：2026-11-12。本记录区分原始来源、项目推论及工程事实。设计阶段实际联网读取论文、官方实现与标准；未以原型或性能排名选择架构。

## 已确认的方向

以带上下文的目标与义务为研究主干，过程路线和计算 DAG 分别关联；映射、组合、条件研究由目标与契约共同约束；复用保存带理由的推导，允许新上下文中的局部修复。MMT 仍是语义权威，Core 仍是共同状态唯一写入者。

| 来源及定位 | 来源事实 | 项目推论与限制 |
|---|---|---|
| [KAOS，FSE 2002](https://www.info.ucl.ac.be/~avl/files/FSE02.pdf)，§3 Definition 3，§4.2 | 操作化须满足完整、一致、最小三义务；模式有明确目标语言和成立前提 | 性质实例化和规则细化保留覆盖、一致、不加码；不把其定理外推到任意自然语言解释 |
| [Isabelle 官方 Tactical Reasoning 源文](https://github.com/isabelle-prover/mirror-isabelle/blob/34ca456d44ca14641450b5d52f51b38688d4d1b5/src/Doc/Implementation/Tactic.thy)，Goals/Tactics | 子目标支持受保护主结论，tactic 可返回多个后继状态 | 借鉴根目标、局部上下文、替代方法与回接；不引入单一基础证明器，也不把方法支持升级为 proof |
| [Aesop 官方实现说明](https://github.com/leanprover-community/aesop/blob/7d11bfa88558f8d3d90afdf6bd877ed70001498d/README.md)，Search Tree、Metavariables | 目标与规则应用交替，AND/OR 表示子义务和替代方法；共享未知量造成依赖 | 方法应用与义务独立，参数约束必须跨子任务保存；其概率排序不是科学可信度 |
| [Why3 官方文档](https://www.why3.org/doc/manpages.html)，Session；[转换文档](https://www.why3.org/doc/technical.html)，apply/assert/case | 任务、转换、工具尝试分离，保留有效、反例、unknown、失败与过期状态 | 保留精确输入和判断范围；研究任务结束不自动支持根目标 |
| [SHOP2](https://www.cs.umd.edu/~nau/papers/nau2003shop2.pdf)，§3.1.4、§3.3.3；[Goal-Task Networks](https://www.ijcai.org/Proceedings/16/Papers/429.pdf)，§2–3 | HTN 可组织分解但默认否定即失败；目标与任务语义不同 | 任务分解只承担过程安排，科研未知不能按闭世界变假 |
| [Compositional Modeling](https://www.qrg.northwestern.edu/papers/Files/QRG_Dist_Files/QRG_1991/FalkenhainerForbus_1991_CompModeling.pdf)，§1.1、§2–3 | query 驱动充分且一致的模型组合，假设与适用范围显式化 | 目标相关性优先；论文依赖特定领域理论，不能作为通用科研算法 |
| [Synquid](https://arxiv.org/pdf/1510.08419v3)，§2、§3.2、§3.4、§3.7 | 需求向下、保证向上的检查引导部分程序综合，条件推导参与同一过程 | 综合时使用目标与契约约束，最终独立检查；不直接继承其类型系统与完备性定理 |
| [无循环组件合成](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/12/pldi11-loopfree-synthesis.pdf)，PLDI 2011 §3–6 | 有限组件实例、单赋值连线、无环性和最终规格形成综合约束，反例修订候选 | 有限 DAG、仿射映射与反例驱动；每节点的实际前提须额外检查，不以位向量实验说明本项目性能 |
| [SyGuS 2.1](https://sygus-org.github.io/assets/pdf/SyGuS-IF_2.1.pdf)，§1、§4、§6 | 候选语法、语义约束与解的正确性分开；fail 不等于 infeasible | 搜索范围与科学结论分离；是社区语言标准，不是普遍科研标准 |
| [SemGuS POPL 2021](https://cseweb.ucsd.edu/~ldantoni/papers/popl21.pdf)，§1、§3–5；[Toolkit CAV 2024](https://arxiv.org/pdf/2406.01792)，§2 | 语言、语义、目标规格可与综合器分离；一般验证不可判定 | 借鉴能力声明边界，不建立第二可编辑语义或强制 CHC 内核 |
| [SYNGAR/Blaze](https://www.cs.utexas.edu/~isil/blaze.pdf)，POPL 2018 §3–4 | 抽象语义可压缩候选，伪解引发精化 | 可作为方法发展方向；满足样例不等于本项目全域支持，不将抽象精化设成必需依赖 |
| [受限溯因](https://homepage.divms.uiowa.edu/~ajreynol/ijcar20b.pdf)，IJCAR 2020 §3–4；[cvc5 1.4.2 API](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html) | 足够条件须相容、蕴涵目标且属于声明语法；专用 API 为 experimental，null 不等于不存在条件 | 条件保持候选地位；项目保存可恢复的候选和反例，不依赖 getAbductNext 内存状态 |
| [OMG SACM 2.3](https://www.omg.org/spec/SACM/2.3/PDF)，§7.3–4、§11.8–16 | 正式标准区分主张、假设、待支持事项、证据和推理边；论证表示不保证有效 | 三类网络分别表达，依据关系本身须评价；不引入管理审批或 SACM 运行时 |
| [PRODIGY/ANALOGY 推导重放](https://www.cs.cmu.edu/~mmv/papers/aaai-ss93-veloso.pdf)，§2–2.1 | 新问题重查选择理由，在失效处暂停、补前提或局部规划 | 配方保存理由并可修复；相似性或旧成功不能证明新用途 |
| [Focusing the ATMS](https://www.qrg.northwestern.edu/papers/Files/QRG_Dist_Files/QRG_1988/Forbus_1988_Focusing_the_ATMS.pdf)，§1–3 | 推理控制由任务引擎承担，所有一致上下文全展开会产生无关工作 | 维持局部、按需假设上下文，不建设全局真值传播 |
| [egglog](https://arxiv.org/pdf/2304.04332)，§3–5 | Datalog、格分析和等价饱和可协作；等价 union 具有同余含义 | 可用于有根据的局部重写，不把有方向、有条件采用合并成科学等价 |
| [DreamCoder](https://arxiv.org/pdf/2006.08381v1)，Model overview、Abstraction phase | 任务分布上学习抽象与搜索策略，依赖学习目标 | 不将自动库学习设为本阶段前置；描述长度或概率不能替代新用途检查 |

## 项目推导

对纯确定函数网络按拓扑顺序检查：目标域及当前局部条件、上游已建立保证，应蕴涵当前节点实际绑定后的前提。检查全部节点后，联合保证支持目标后置条件。每个结果仍以最终源码反解析和原目标反例查询复核。

条件 H 的相容性 SAT(P∧H) 只证明局部适用；UNSAT(P∧H∧¬Q) 只支持该条件域。必须另外建立 P⇒H，或研究互补分支并检查合并程序，才能回答原无条件目标。

搜索层控制节点数量、系数与项规模。层内候选均访问过，不代表 unknown 已被排除；在未决项、缺失来源或预算限制下保持不完整。公平轮转是一项控制承诺，不主张全局最优。

具体字段、实际支持和验收见[阶段五契约](../architecture/interfaces/stage5-contract.md)与根 README。
