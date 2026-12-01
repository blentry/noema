# Noema 正式架构

工程从 `project.json` 开始。目录保存本次目标、材料与可编辑代码，工作区保存实际运行的冻结版本、候选路线与独立判断。[可运行的冷链项目](../../examples/cold-chain/)

库中的内容有统一身份。资料用 `data` 提供原始字节，工具用 `bound` 提供可执行实现，组合用 `composite` 连接具名子调用。Goal 描述本次需要的结果，Execution 记录实际用了什么，Judgment 记录这次检查支持什么结论。

| 使用者的问题 | 正式说明 |
|---|---|
| 什么事情交给外部 AI？什么由内核处理？ | [范围和原则](01-vision-scope-principles.md) |
| 怎样表示一个可拆分的单元，后来怎么复用？ | [对象与生命周期](02-domain-model.md) · [组合原理](13-reuse-and-composition-theory.md) |
| 怎么编写、登记和找到它？ | [作者通道和检索](03-library-authoring-retrieval.md) · [外部协议](08-protocol-api.md) |
| 哪些端口可以连，缺材料时怎么处理？ | [规划和缺口](04-planning-gaps-composition.md) · [端口语义](07-interfaces-and-packs.md) |
| 为什么能续跑，结果到底说明什么？ | [运行与恢复](05-runtime-roles-tools.md) · [证据规则](06-assurance-evidence.md) |
| 怎样验收组件、跟踪用途、弃用或撤回一个版本？ | [组件库治理](10-library-governance.md) |
| 当前实现边界在哪里？ | [设计选择](09-alternatives-decisions.md) · [风险](11-risks-open-questions.md) · [工程工具证据](12-appendix-tooling-and-fit.md) |

协议处理、检索、规划、执行和存储分别在正式 Python 包中实现。CLI 和 MCP 共用同一个请求处理函数。安装后的 schema 可从包资源读取。[正式包](../../src/kernal/) · [JSON Schema](../../src/kernal/schemas/) · [软件验收](../../scripts/acceptance.py) · [纯软件 workbench](../../workbench/)
