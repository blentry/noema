# 从计划入口运行，再从检查点继续

一次执行有自己的 IRI。首次 `run` 指定就绪计划和新的执行 IRI，可同时传 `inputs`。执行器读取计划的 `entry` 与固定图，验证控制边，再保存计划修订摘要和初始输入。以后沿用同一执行 IRI，可恢复当时的状态、数据、调用栈、循环计数以及尚未答复的交接。[执行器](../../src/kernal/workflow.py)

| 状态类型 | 执行时发生什么 |
| --- | --- |
| `Step`、`Final` | 前进到 `next`；子流程到达终点时检查本次调用的必过项，再把输出交回调用方。 |
| `Data`、`Bound` | 校验固定的源字节。Data 按媒体类型解码 JSON 或传递 blob 引用；Bound 调用指定函数，可固定辅助模块、依赖包版本和参数。 |
| `Invoke` | 进入具名组件，在调用边界用局部端口与数据键传值；返回后继续当前流程。 |
| `Guard`、`Loop` | Guard 以 `guardKey` 和 `equals` 选 `then` 或 `else`。Loop 有非负 `maxIterations`、`body` 和退出后的 `next`。 |
| `Fork`、`Join` | 各分支取得自己的数据副本，可分别等待交接；汇合时合并结果。两个分支给同一键写入不同值会报冲突。 |
| `External`、`Check` | 前者产生一张交接单，答复进入 `resultKey`。后者在本次数据上作检查，落下结果和依据。 |

流程验证会查悬空入口、不按规定汇合的分支、无界循环，以及计划要求但无法到达的检查。每次状态推进在执行图写入事件和新检查点，同时更新当前指针。事件的稳定 `actionKey` 可以提供给接受该参数的 Python 实现。对外部副作用，进程可能在动作已经发生、检查点尚未写入时中断；实现方按相同键识别重试，才能避免重复做事。[恢复和并发测试](../../tests/test_graph_workflow.py)

| 返回状态 | 下一步 |
| --- | --- |
| `waiting` | 读取 `request` 或 `requests`，用 `resume` 传同一计划、执行，以及 `answer: {"request": "返回的 IRI", "value": …}`。相同答复可重发，同一请求的冲突答复会报错。 |
| `limit` | 本次运行用尽累计步数上限。通过 `resume` 提高 `max_steps`；默认累计上限 1000。 |
| `completed` | 读取 `data`、`judgment` 和 `accepted`。一次没有检查的流程走到终点时，`accepted` 为 `null`。 |
| `rejected` | 检查失败、结果未知或必过检查被跳过。执行图保留检查证据或 `missingCheck`，`accepted` 为 `false`。 |

状态图工作方式与 SCXML 的进入、分支、汇合和返回相似；作者实际提交 JSON-LD 状态和关系。Python 入口是 `workflow.run(dataset, plan_iri, execution_iri, *, answer=None, load_blob=None, inputs=None, max_steps=1000, save_blob=None)`。通过 CLI 或 MCP 调用时，工作区接好字节读取与保存。[协议入口](08-protocol-api.md)

作者可在 External 状态声明 `n:question` 和 `n:answerPort`。等待中的 `handoffs` 会同时给出问题、请求 IRI 和所需概念。例如询问采用哪套标定参数时，可以把合法编号约束为 0 到 2 的整数。超出范围的答复可更正后重交，原交接单持续有效。
