# 实现与证据核查：2026-11-11

这是对当前源码、测试和既有实际运行报告的日期化核查，不另建项目进度权威入口。阶段状态仍见[根 README](../../README.md)。本次没有修改研究实现或已有研究记录。

## 结论

工程已有可工作的本地科研核心，能够在明确的 MMT-LF / Int / Bool / QF-LIA 范围内完成构造、检查、方程求解、固定分解回接、条件补证和跨研究函数采用。阶段四的关键进展成立：使用者提交独立目标契约后，系统可以自行发现来源、枚举有限参数对应、重新判断新用途并保存可再次使用的成果。

距离愿景最关键的缺口是研究路线与操作化的自主形成。当前使用者仍需指定研究 operation；策略选择已有输入可执行的方法，不能在采用失败后自行改走构造或新的组合路线。四步组织也由输入显式指定通用函数、契约、方程及待解参数；它验证了分解—回接机制，尚不是通用问题分解。

以上是对声明范围的确认，不表示通用自主科研已经完成；201 项回归也不能换算成整体愿景完成百分比。

## 本轮实际检查

执行命令：

```text
uv run python -m unittest discover -s tests -q
----------------------------------------------------------------------
Ran 201 tests in 142.497s

OK
```

本轮运行没有 skip。Python 为 3.12.3，cvc5 为 1.4.2，SymPy 为 1.14.0。`load_runtime()` 返回 MMT v27.0.0、Java 17.0.21.0.3、LF 固定提交 `547cbaf1c82ebb9da19ae682c07da00857850ce5`，Worker SHA-256 为 `bfcd776ef9de43e6fb81ac706955002b85377ccd82dd0b8bb57050751ce72021`。本轮未重新执行 setup、wheel 构建或 CLI 验收脚本；这些事项的既有结果不能当作本轮执行。

测试组成包括采用 26 项、原生研究 17 项、MMT Worker 11 项、MMT runtime 3 项和 Worker transport 4 项，其余为研究状态、方法、组织、复评及视图回归。原生研究和采用测试直接调用实际 runtime，未就绪时不会静默跳过；部分失败/unknown 场景用故障注入验证恢复语义，不能当成真实求解器自然产生这些状态的证据。参见 [test_native_research.py](../../tests/test_native_research.py)、[test_adoption.py](../../tests/test_adoption.py)、[test_mmt_worker.py](../../tests/test_mmt_worker.py)。

## 实现责任与证据对应

| 能力或边界 | 代码依据 | 核查判断 |
|---|---|---|
| 对外入口 | `cli.py:38–67` | CLI 为 setup、submit、advance、inspect；仅装配 AdoptionMethod 与 NativeResearchMethod，旧数学 JSON AST 被公开入口拒绝。 |
| 本地状态权威 | `state.py:85–178`，`orchestration.py:258–403` | Core 管理写锁、对象、状态视图及结果纳入；方法返回贡献，由 Core 保存。inspect 使用只读连接。 |
| 原生内容与身份 | `native_input.py:87–170`，`semantic_session.py:21–87` | 提交冻结源文件原字节和摘要；执行恢复快照并核对 Worker 实际输入闭包；同名文件不同内容不能直接混合。 |
| 公共语义结构 | `worker/src/main/scala/noema/WorkerMain.scala:73–86`，`SemanticOperations.scala:78–108` | Worker 暴露原生解析、结构检查、LF 类型/等式判断、受限查询、翻译和实例化；MMT 判断不自动成为算术证明。 |
| 整数研究方法 | `native_method.py:184–203`，`native_math.py:76–119`，`native_math.py:482–512` | cvc5 检查/SyGuS 构造与 SymPy 方程方法真实接通；方法支持保留为 method_support，合成有进程级超时。 |
| 支持片段 | `SemanticOperations.scala:138–147,199–237` | 翻译明确限定 Int/Bool 与 QF-LIA，未知操作与非线性项受限；MMT 能表达的内容不等于本方法能求解。 |
| 目标满足 | `native_method.py:483–530`，`adoption.py:326–344` | 目标对应目前要求明确 formal_target、formal_domain、interpretation_basis；额外约束、未建立条件、只接受 formal_proof 会阻止 answered。 |
| 固定研究组织 | `native_input.py:61–68`，`native_organization.py:35–145` | 显式输入通用函数及方程后，生成两个子问题和一个 continuation，最终回接原目标；尚不自行发现该分解配方。 |
| 作者资源发现 | `knowledge_query.py:14–35`，`AdoptionOperations.scala:66–110` | 一个 Noema/knowledge Archive 的原生 tag/link，经真实 QMT Paths(IsConstant) 查询；标签仅用于候选发现。 |
| 跨研究历史成果 | `knowledge_query.py:38–91` | Core 只读查询当前 SQLite 工作区中的原生函数成果，包括已有 adoption_contract；方法不直接遍历数据库。 |
| 有限绑定与新用途判断 | `adoption.py:254–344` | 参数取值来自目标变量及目标契约中的整数常量，允许重排、重复和常量特化；每次最多 64 组，同时检查域、来源契约、适用性、契约桥接和最终源码。 |
| 再次使用与身份 | `adoption.py:337–387` | 派生函数保存契约、闭包及继承条件；直接复用可保留 result_ref，新用途产生独立判断和采用关系。 |
| 策略与停止 | `orchestration.py:169–255` | FirstApplicableStrategy 按开放问题和方法顺序选择；记录输入/方法/预算去重；一次 advance 执行至多一步，尚无自主路线规划。 |

源码入口：[cli.py](../../src/kernal/cli.py)、[state.py](../../src/kernal/state.py)、[orchestration.py](../../src/kernal/orchestration.py)、[native_input.py](../../src/kernal/native_input.py)、[native_method.py](../../src/kernal/native_method.py)、[native_math.py](../../src/kernal/native_math.py)、[native_organization.py](../../src/kernal/native_organization.py)、[knowledge_query.py](../../src/kernal/knowledge_query.py)、[adoption.py](../../src/kernal/adoption.py)、[semantic_session.py](../../src/kernal/semantic_session.py)、[WorkerMain.scala](../../src/kernal/worker/src/main/scala/noema/WorkerMain.scala)、[SemanticOperations.scala](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala)、[AdoptionOperations.scala](../../src/kernal/worker/src/main/scala/noema/AdoptionOperations.scala)。

## 既有 CLI 报告的直接核对

读取了 `.kernal/stage4-acceptance-2026-11-11-release/report.json`，执行时间字段为 `2026-11-11T10:56:21.301953+00:00`：

- 作者 Archive 采用：两次推进，从发现到 answered，最终开放问题为空。
- 派生成果再次使用：一次推进，保留首次采用的 result_ref，创建独立判断。
- 历史原生函数构造：一次推进；后续独立采用该成果：两次推进，最终 answered。
- `archive_bytes_unchanged` 为 true。

读取了 `.kernal/stage3-after-stage4-2026-11-11/report.json`，执行时间字段为 `2026-11-11T10:45:23.183569+00:00`：函数和方程各一次推进；组织四次推进；条件恒等函数三次推进，同一 result_ref 先后为 conditional_result、conditional_result、answered。`archive_bytes_unchanged` 为 true。报告包含实际输入、记录和回读结果，与[阶段三验收](stage3-acceptance-2026-11-11.md)及[阶段四验收](stage4-acceptance-2026-11-11.md)的声明相符。

## 从愿景看仍需完成的工作

1. **目标与路线分离。** 当前 `query.operation` 从 construct/check/equation/organize/adopt 中选择（`native_input.py:39`），NativeResearchMethod 直接拒绝 adopt（`native_method.py:42`）。显式目标存在时，仍由调用方选择研究路径；只有自然语言目标而无可操作 query 时，会返回内部操作化缺项（`orchestration.py:247–250`）。
2. **从单来源绑定走向多段组合。** 阶段四只选择一个 provider，参数空间为目标变量和已出现整数文字的笛卡尔积（`adoption.py:271–287`）；没有函数串接、算术输入适配、输出适配或方程辅助发现。源契约检查已经形成可扩展的基础，但必须另外定义组合规则及其义务。
3. **条件处理走向局部假设研究。** 当前会保存/检查输入声明的条件，采用会自动检查可支持的条件；`HypothesisContext` 只是从输入形成记录（`native_input.py:205–217`），尚不会提出新假设、构造竞争分支或选择补证路线。
4. **形成可规划的方法能力。** MethodCapability 只有 method_id/version/family（`methods.py:14–18`），尚无输入输出性质、前提、支持依据类型等足以供路线生成器消费的能力契约。不能仅增加策略评分便得到自主研究。
5. **继续扩展科学范围。** 量与单位、近似模型、经验支持、仿真和实验还需要各自语义、方法与证据契约；现有方法支持不能自然延伸为这些能力。长期范围由[愿景](../architecture/01-introduction-and-goals.md)与[未决问题](../architecture/11-risks-and-technical-debt.md)定义。

## 建议的下一批可验收切片

最先完成阶段五的范围契约：仍限定显式 MMT 整数目标，用户给目标契约、输入域、可接受依据和预算，系统选择有限研究路线。第一步可只接通“先尝试已有成果采用，明确未取得满足目标的结果后再尝试原生构造”；再加入由契约推导的有限两段函数组合。路线顺序是受支持范围内的工程策略，不应冒充全局最优或科学判断。

两段组合的示例可以是已有 `lower(x, lo)=max(x,lo)` 和 `upper(x,hi)=min(x,hi)`，目标独立表达 `[3,7]` 截断性质。系统发现两者并构造 `upper(lower(x,3),7)`；需要分别检查每段前提、输出进入下一段输入域、条件传递和最终源码对根目标的满足。若作者只提供单个完整 clamp，这一用例不能证明系统获得了多段组合能力。

建议验收至少涵盖：

- 用户不提供来源引用、参数绑定、组合顺序或研究 operation，系统取得满足明确目标的结果。
- 单来源采用不可行但可构造时，系统自动继续；某一路线 unknown 不阻止另一条路线形成合格结果。
- 两个资源各自不足而组合后成立；错误中间域、矛盾条件、漏传条件和最终源码偏离都不能标 answered。
- 预算耗尽与支持范围内搜索耗尽分别报告；继续推进能恢复进度，事务失败不推进游标。
- 新结果可再发现、再评价；目标不因路线切换而改变，method_support 不升级为 formal_proof。

实现前需要明确一项当前模型约束：一个精确问题只能有一个 continuation（`state.py:378–420`、`orchestration.py:280–287`），且现有测试明确拒绝第二条路线（`test_continuation.py:279`）。替代路线应先区分“稳定根目标、路线候选、每条路线自身的 continuation”，然后决定如何沿用已有对象与事务机制。它是阶段五要处理的扩展限制，不是当前阶段四契约内的故障。

当前未发现必须推倒公共语义内核或存储层才能继续的证据。优先扩展目标到路线的连接、有限组合与局部条件处理；复杂版本管理、发布审批、多角色和全库自动更新不构成前置条件，符合[单人约束](../architecture/02-constraints.md)。
