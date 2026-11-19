# 公共语义和形式信任的取舍

调研组 A，2026-11-18（Asia/Shanghai）。

**保留 MMT 承担公共符号、绑定、理论导入和知识定位的决定。对要求交付可重检证明的整数契约，Lean 是已经能竞争的路线。** 在同一条 clamp 区间性质上，kernal 给出了最终 Python 源码经受限翻译后的 cvc5 方法判断。把可接受依据收紧为 `formal_proof`，求解仍成功，研究结果保留为条件结果。手工写成 Lean 的同一数学命题则取得了可导出的证明，外部检查器 Nanoda 实际接受了它。选择取决于使用者要复核哪一个命题，以及该命题怎样与原件关联。[ADR-0002](../architecture/decisions/0002-mmt-public-semantics.md) · [ADR-0006](../architecture/decisions/0006-first-semantic-fragment-and-worker.md)

## MMT 给了哪些保证

Rabe 与 Kohlhase 在《A Scalable Module System》§6.2 定义 24 中把上下文中的类型与等价判断交给 foundation。§7.3 定义 37 用总是接受这两类判断的 structural foundation 定义结构良构。定理 38 从给定基础下的良构推出结构良构。§10.1 的实现把结构验证和借助基础插件验证剩余类型、等价约束分成两步。因此，检查一个理论的引用、声明和作用域，与检查“该整数函数保持区间”有不同的前提。[作者论文，定义 24、37 及定理 38][mmt]

§7.2 定理 34 在**固定的 regular foundation** 下讨论良构态射。第 3、4 项给出良构复合的结合性、单位态射和总态射复合的总性。第 7 项对类型与等价保持另需态射为 total。按定义 32，需要递归考虑元态射，并为源理论的未定义常量给出有效像。作者在定理后用公理过滤说明了知识采用的风险。若源中用于推出两项相等的公理被部分态射滤掉，即使两项都有像，目标中仍可能推不出其相等。核对了端点、名称和类型的采用记录，还需说明所用推导依赖的公理去了哪里。[作者论文，定义 32、定理 34(7) 及其后反例][mmt]

项目实际固定 MMT v27.0.0、发行 JAR 摘要及 canonical LF 闭包。对应提交的 `Controller` 初始化 `ExtensionManager`、`Backend`、`Memory` 并经扩展获取对象解析器。`Solver.applyMain` 处理给定 judgment，`getPartialSolution` 可带未解变量，`getConstraints` 返回延迟约束。论文说明何时可依赖保持定理，这些 Scala 接口说明一次调用实际能返回什么。[项目固定版本](../../src/kernal/mmt_runtime.py) · [上游 Controller][controller] · [上游 Solver][solver]

## 从权威正文到研究结论

| 在 kernal 中跟踪的对象 | 本次源码核对得到的责任与边界 |
|---|---|
| 原件、身份和输入闭包 | `QF_Syntax` 在 LF 中声明 `Int`、`Bool`，`Ints_Core` 导入它并声明运算签名。`SemanticSession` 在采用时恢复实际字节、核对摘要、比较 Worker 所见的输入集合并记录运行时身份。同一份闭包可重放，算术解释仍取决于翻译规则。[对象声明](../../src/kernal/archives/Noema/core/source/qf_syntax.mmt) · [整数 theory](../../src/kernal/archives/Noema/core/source/ints_core.mmt) · [闭包恢复](../../src/kernal/semantic_session.py) |
| 结构、LF 判断与发现 | `checkDocument` 调用注册的 MMT checker，公开结果为 `structure_check=well_formed`。`judgment` 对指定项作类型或等式检查，成功、解完整且无遗留约束和错误才返回 `yes`，未完成为 `unknown`。`query` 的声明、类型和依赖查询返回候选路径。三种响应各自有明确用途。[WorkerMain](../../src/kernal/worker/src/main/scala/noema/WorkerMain.scala) · [SemanticOperations](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala) |
| MMT → QF-LIA → 最终产物 | `translate` 按限定 URI 和签名识别运算，展开已知定义，使用 MMT 替换，并拒绝两个非常数因子相乘。翻译留下表达式、参数、依赖及 `noema.mmt-qflia/1`。原生方法先查前提与所采假设的合取可满足，再把最终 Python 源码反解析、检查 α 等价，针对该源码查找违反后置条件的输入。`native_math.check` 保存实际查询、版本、结果和可得模型。这一路径返回 `method_support`，其可信性涉及 Scala 映射、Python 反解析、查询生成与 cvc5。[翻译器](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala) · [原生方法](../../src/kernal/native_method.py) · [求解适配器](../../src/kernal/native_math.py) |
| 新用途与科学依据 | `AdoptionMethod` 在目标域重查源前提、契约蕴涵及最终源码。量模型中的 `compose_error_bounds` 计算条件界 `L·ε₁+ε₂`，还依赖中间像域、下游 Lipschitz 前提和原误差界。即使把这个代数推导完整形式化，对某台设备采用哪一个 L、有限留出样本能支持哪个环境，仍须相应材料。[整数采用](../../src/kernal/adoption.py) · [量与误差计算](../../src/kernal/quantity_math.py) · [阶段七留出材料与接受条件](stage7-acceptance-2026-11-13.md) |

**跨基础时须写出翻译方向。** DOL 1.0 §9.6.1 要求 interpretation 的符号映射覆盖源的非逻辑符号，形成签名态射，并产生“目标蕴涵译后的源”的义务。§10.2 定义 6 写作 `Δ′ ⊨ φ(Δ)`。定义 7 的 institution comorphism 还给出句子正向翻译 α 和目标模型归约 β，使每个目标模型满足 `M′ ⊨ α(F) ⇔ β(M′) ⊨ F`。把目标端的无反例用于源整数契约，还要保证每个相关源反例都能在目标编码中出现。漏掉一类源输入，就可能在较窄的域得到真实的 `unsat`。本例需要这条片段内的保证，构造整个 institution 并非使用局部方法结果的必要条件。[OMG 规范，§9.6.1、§10.2 定义 2、6、7][dol]

**只需交换对象时，OpenMath 是更轻的选择。** 2.0r2 §1.5 把内部表示与公共对象之间的转换交给应用的 phrasebook，收到对象后怎样计算由应用决定。§4.2 规定内容字典符号须有说明，formal mathematical properties 可为零条。由此可以发布可识别的夹取函数、参数与表达式。若要替代当前内核，还需实现理论实例的身份、依赖闭包、检查和采用时的义务。若消费方仅需要读写数学对象，承担这些额外职责的理由随之减弱。[OpenMath 正式规范，§1.5、§4.2][om]

## 同一条区间性质的实测

取整数 `x, lo, hi`。候选函数 `f` 在 `x < lo` 时返回 `lo`，在 `hi < x` 时返回 `hi`，其余返回 `x`。本次比较的命题为 **若 lo ≤ hi，则 lo ≤ f(x,lo,hi) ≤ hi**。区间内恒取下界也能满足这个后置条件。若目标是完整夹取行为，还须区间内部保持原值、越过两端分别取对应端点。仓库恰有 `within`、`interior`、`exterior` 三项可独立引用的性质。[候选正文](../../examples/native/source/clamp.mmt) · [三项性质](../../examples/autonomous/source/properties.mmt)

先在临时数据库实际执行原样 `native_clamp.json` 的 `submit` 和一次 `advance`，得到 `unsat / answered`。原始 `Clamp?post` 检查结果与 `Clamp?body` 相等。为比较上述区间性质，在临时 archive 副本中保留函数体和参数，把 `post` 正文改成 `and (int_le lo result) (int_le result hi)`，用 `check` 指向 `Clamp?body`。各次研究使用独立数据目录，同样经公开 CLI 提交，再以一个方法调用、30 秒方法预算推进。下面的域见证与反例取自保存的 `domain`、`final_source` 记录。[原始输入](../../examples/native_clamp.json) · [CLI 入口](../../src/kernal/cli.py)

| 临时输入 | cvc5 1.4.2 实际结果 | kernal 处理 |
|---|---|---|
| 有序端点，接受方法依据 | 域为 `sat`，见证三数均为 0，最终反例查询为 `unsat` | `answered`，接受范围为声明的整数域和编码 |
| 同一域和性质，仅接受 `formal_proof` | 同一域见证，最终仍为 `unsat` | `conditional_result`，三个目标义务均为 `established`，依据种类未满足 |
| 前提放宽为 `true`，接受方法依据 | 最终为 `sat`，模型给出 `x=1, lo=2, hi=0`，函数返回 2，越过上界 | `candidate_refuted` |

Lean 对照使用本机 4.35.0（提交 `eb6cafb7290e8bd5f2937522d8d804f58f02bafc`），手工把同一函数和性质写入临时模块 `ClampReview.lean`。完整输入如下。

```lean
import Init

def clampBody (x lo hi : Int) : Int :=
  if x < lo then lo else if hi < x then hi else x

theorem clampWithin (x lo hi : Int) (h : lo ≤ hi) :
    lo ≤ clampBody x lo hi ∧ clampBody x lo hi ≤ hi := by
  unfold clampBody
  split
  · omega
  · split <;> omega

theorem badDomain : ¬ ((1 : Int) ≤ clampBody 0 1 0 ∧ clampBody 0 1 0 ≤ 0) := by decide
#print axioms clampWithin
#print axioms badDomain
```

`lean -o ClampReview.olean ClampReview.lean` 成功。`#print axioms` 对主定理列出 `propext`、`Classical.choice`、`Quot.sound`，对具体反例列出零项。`leanchecker -v ClampReview` 在已有导入环境中用同一内核重放该模块。随后用 `leanexport ClampReview -- clampWithin badDomain` 导出两项及依赖。Nanoda 0.4.19 读入导出文件，启用自然数、字符串扩展，只许可上述三项公理，遇未许可公理即报错，输出两条定理的类型及 **Checked 1490 declarations with no errors**。只从许可清单移除 `Classical.choice`，同一导出即被拒绝，退出码 1。复核适用于此份证明及公理闭包，其他证明可能有不同依赖。[Lean 手册 §2.3][lean] · [内核定理检查][env] · [Nanoda 配置说明][nanoda]

这个结果支持把 Lean 作为整数契约的权威语言，也支持让它只接收个别证明义务。前一种方案可让作者直接审查被证明的正文，后一种保留 MMT 作者入口，却需要给出源 URI、绑定、整数解释、定义展开与 Lean 命题的对应。两者若交付 Python，仍须核对最终产物。此次手译、区间性质和反例都可逐项阅读，尚无把 MMT 原件或最终 Python 行为连接到该 Lean 定理的机器检查。另据所用提交的 `Omega.lean`，求不等式时没有实现 dark 和 grey shadows，某些矛盾可能搜不到。证明可重检与自动找到证明的覆盖率须分别评价。[Lean 固定版本的策略说明，Solving inequalities / Shadows][omega]

## 最强反方与重开条件

**反对把 MMT 设为唯一公共入口的最强理由**是当前可交付成果集中在少数明确片段。整数运算的有效解释写在专用翻译器里，采用还依赖 Python 的契约与产物检查。若主要用户要求第三方复核形式结论，直接把函数和规格写在 Lean 中，经 tactic 或其他搜索产生证明项，检查者可丢开搜索过程，只带命题、依赖、公理及检查器重检。这既消去 MMT 到 Lean 的一次规格转写，又在本例中交付了现有 `formal_proof` 请求缺少的依据。项目所支持的整数、仿射量和经验材料之间存在学科差别，但数量和整数 theory 目前都声明同一个 LF 元理论。仅凭领域数量，无法估计使用异构 foundation 的实际收益。[量 theory](../../src/kernal/archives/Noema/core/source/quantities.mmt) · [原生判断的接受逻辑](../../src/kernal/native_method.py) · [Lean 手册 §2.3][lean]

**保留 MMT 的理由**是单人本地工作流还要给部分形式化知识分配身份、在局部上下文实例化、发现候选并追溯采用依据。把一个片段改用 Lean 足以重检该处定理。若改整个知识入口，就需演示另一领域的原件如何保留可编辑的唯一正文、不透明材料如何引用、条件如何跨研究传递、改变目标域后如何重新评价。现有理论和验收支持其中一部分具体操作，通用跨基础采用仍是待兑现的目标。此次没有测量两种路线的维护成本或总体性能。[项目约束](../architecture/02-constraints.md) · [当前能力与阶段十一目标](../../README.md) · [阶段三既有验收](stage3-acceptance-2026-11-11.md)

| 可观察的重开条件 | 要比较的决策及可判定结果 |
|---|---|
| 一个实际交付只接受形式证明，方法已完成而结果持续有条件 | 重开该片段的证明后端。用同一份冻结原件和最终产物生成证明义务，让第三方复核命题、域、公理和依赖。删掉关键前提或换错绑定应当暴露反例或阻止接受。若只能复核手译规格，就把信任声明止于该规格。 |
| 实际任务在两种 foundation 之间复用结论，或拟将某条部分 view 用于结论传递 | 重开该翻译的采用规则。列出两端理论、被使用的源公理、目标解释和反例回推所需的模型覆盖。以“端点均有像但证明用到的公理被滤掉”为负例。若只获得单向保持，就只开放有依据的推论方向。[MMT 定理 34][mmt] · [DOL 定义 6、7][dol] |
| 一组连续真实任务都能在 Lean 权威正文内完成，或相反地因统一编码反复丢失外部语义 | 重开 ADR-0002 的公共入口选择。在整数采用和至少一个带条件或有限观测的复用任务上，对照作者重复定义次数、需维护的翻译、可重检交付、未解义务和新域复评。若 Lean 能用较少重复定义覆盖这些职责，单基础入口可取代现决定。若跨基础复用确实依赖 MMT 的实例或态射，则保留 MMT 并仅调整证明出口。 |
| 新需求关心设备、实验适用域、误差或外推 | 先查缺的是形式推导、领域前提还是观测。缺误差传播推导可重开证明方法，缺下游适用域或新环境留出数据则重开模型或经验评价。换检查器不能补出观测。[阶段六契约](../architecture/interfaces/stage6-contract.md) · [阶段七契约](../architecture/interfaces/stage7-contract.md) |

## 本次检索和失败记录

下列字节数为 2026-11-18 在当前环境用 `curl -sSL --fail` 联网取得的响应正文大小。成功项均为 HTTP 200 且 curl 退出码 0。PDF 经 `pdftotext -layout` 读取正文。项目 ADR 属于设计决定，既有验收属于项目历史记录，前述 clamp 结果属于本次临时运行。源码定位以可见工作树的路径和函数名为准，当前挂载未提供可解析的仓库 HEAD。

| 来源及其性质 | 实际读取位置及获取情况 |
|---|---|
| Rabe、Kohlhase 作者稿 | 814,551 字节，95 页。§6.2、§7.2、§7.3、§10.1，含定理 34 后的过滤反例。[PDF][mmt] |
| UniFormal/MMT 上游实现，固定发行提交 `fca5d7e12db5b4e9d6329590f9d25380017981d8` | Controller 29,189 字节，读扩展和后端初始化。Solver 46,228 字节，读 `applyMain`、`checkSucceeded`、解与约束访问器。[Controller.scala][controller] · [Solver.scala][solver] |
| OMG 正式标准 DOL 1.0，formal/18-09-02 | 首次 HTTP 200 但 curl 退出 18，仅收到 2,391,947 字节。重取 2,419,020 字节，与 Content-Length 一致，209 页，SHA-256 为 `6f3faa639b06c240e671440e5758629a677821f5d99ac0344f86ff4e03816343`。§9.6.1、§10.2 引自完整重取件。[规范 PDF][dol] |
| OpenMath Society 正式标准 2.0r2，2019-07 | 481,108 字节，§1.5 Phrasebooks、§4.2 Abstract Content Dictionaries。[规范 HTML][om] |
| Lean 官方动态参考手册与固定实现 | 手册 210,431 字节，§2.3 The Kernel。与本机提交相同的 `environment.cpp` 12,457 字节，`environment::add_theorem` 的检查分支验证命题、证明类型及定义等价。同提交 `Omega.lean` 9,449 字节，另取 v4.19.0 的 9,418 字节作版本区分，实验使用 4.35.0。[手册][lean] · [内核源码][env] · [4.35.0 策略源码][omega] · [4.19.0 策略源码][omega-old] |
| 外部检查器的作者说明与本机工具 | Nanoda README 首次 curl 退出 28，SSL 连接超时，HTTP 000、0 字节，重取 7,140 字节，读 Usage 和 Configuration options。成功复核取自本机 Nanoda 输出。另读 Lean4Lean 项目 README（5,872 字节）对其 C++ 实现渊源的说明，本机 `lean4lean` 对本例 .olean 报 `incompatible header`，尝试传导出文件又报找不到对应 olean，两次均未形成复核依据。两个 README 均为分支页面。[Nanoda README][nanoda] · [Lean4Lean README][lean4lean] |

[mmt]: https://kwarc.info/people/frabe/Research/mmt.pdf
[controller]: https://raw.githubusercontent.com/UniFormal/MMT/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/frontend/Controller.scala
[solver]: https://raw.githubusercontent.com/UniFormal/MMT/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/checking/Solver.scala
[dol]: https://www.omg.org/spec/DOL/1.0/PDF
[om]: https://openmath.org/standard/om20-2019-07-01/omstd20.html
[lean]: https://lean-lang.org/doc/reference/latest/Elaboration-and-Compilation/
[env]: https://raw.githubusercontent.com/leanprover/lean4/eb6cafb7290e8bd5f2937522d8d804f58f02bafc/src/kernel/environment.cpp
[omega]: https://raw.githubusercontent.com/leanprover/lean4/eb6cafb7290e8bd5f2937522d8d804f58f02bafc/src/Lean/Elab/Tactic/Omega.lean
[omega-old]: https://raw.githubusercontent.com/leanprover/lean4/v4.19.0/src/Lean/Elab/Tactic/Omega.lean
[nanoda]: https://raw.githubusercontent.com/ammkrn/nanoda_lib/master/README.md
[lean4lean]: https://raw.githubusercontent.com/digama0/lean4lean/master/README.md
