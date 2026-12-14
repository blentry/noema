# Noema 架构

作者或外部 AI 理解需求、创造方案并提出判据。Noema 在本机组织已有知识、执行可核查的工作并交回未决问题。核心 `0.6.0` 的语义与结构契约为 `7.0.0`。组件库按图固定各自的修订，本批 `motion-verify` 为 `6.0.1`，其余 67 项为 `6.0.0`。文件库清单采用 `format: 2`。日常入口见[工程回执](local-interfaces.md#工程回执)。

| 内核职责 | 做什么 | 主要模块 |
| --- | --- | --- |
| **知识工作区** | 发布、检索、比较组件和修订，登记原始材料、作者决定及版本关系。按需导入本体与模型，追踪撤回影响，导出和导入带依赖的离线包。 | `file_library.py`、`graph_workspace.py`、`library_graph.py`、`ontology.py`、`knowledge.py`、`reasoning.py`、`validation.py`、`sysml.py`、`governance.py`、`bundle.py` |
| **工程情境** | 从已知事实、假设、要求与采用依据起草目标，记录问题变化及可继续使用的回执。 | `goal.py`、`context.py`、`work.py` |
| **组合规划** | 根据目标查找提供者与前提，核查调用、接线和来源。 | `catalog.py`、`semantic_index.py`、`planning_scope.py`、`requirements.py`、`route.py`、`selected_call.py` |
| **实际执行** | 检查执行影响，记录真实事件、状态和材料，支持交接与恢复。 | `effects.py`、`workflow.py`、`resources.py`、`stages.py`、`cwl.py` |
| **证据判断** | 按主张、范围和判据保留各项证明及其依赖，重核历史交付。 | `claim_proofs.py`、`inquiry.py`、`history.py`、`assessment.py`、`scope_evidence.py`、`verifiers/` |

```mermaid
flowchart LR
    A[作者或外部 AI] -->|问题和变化| C[工程情境]
    C -->|目标与采用依据| P[组合规划]
    K[知识工作区] -->|修订、材料与语义见证| P
    P -->|待决定的选项| A
    P -->|已核查计划| X[实际执行]
    X -->|调用、交付与检查| E[证据判断]
    E -->|分项结论与未决事项| C
    E -->|可复查的记录| K
```

Codex 通过全局 MCP 调用这三项职责。工程身份和任务笔记随目录移动，组件修订由文件库提供，工作区保存已登记的图、计划和执行证据。方法、规程和可执行工作流都能作为组件组织；作者按需要声明主张、端口、组合关系和实现。[本机接口](local-interfaces.md) · [源码入口](../../src/noema/api.py)

## 本体在系统中的位置

BFO、IAO、PROV-O 和 Noema Core 构成默认语义基础。IOF、Noema 工程与验证器词汇、QUDT 和 UCUM 按需进入显式语义范围。OWL 2 表达类与关系，由 HermiT 对本次选定的公理进行分类。SHACL 在发布时检查已声明的数据结构，OWL 分类则使用单独选定的公理范围。

本体加载器安装并校验随项目固定的模块。每次判断再按请求选择推理范围。提案阶段纳入搜索范围中的知识候选。计划核查阶段以所选组件修订、实现修订及其依赖为核心，并加入请求中的模型和领域本体。显式请求最优性时，可比较的替代知识也进入分类范围。每项实际判断都会记录采用的本体和知识范围。

HermiT 负责检查本体一致性并给出分类结果。组件端口匹配会把这些结果与已声明的子类、等价类和端口属性结合起来，保留可追溯的类型见证。数值计算和实物性能通过运行检查、独立参考或测量证据判断。

## 当前能力的边界

- `discover` 通过概念、语义关系和标签查找候选。按输出查找时还会列出同工程可核查的交付，包括经检查的中间成果。
- 组件作者与工程使用者共用 [声明编译](../../src/noema/authoring.py)、[路线提炼](../../src/noema/extraction.py) 和 [实现移交](../../src/noema/delivery.py)。作者决定只在 `admit` 写入库清单。
- [保义接线](../../src/noema/mappings.py)、[实物使用](../../src/noema/resources.py) 和 [逐项证明](../../src/noema/claim_proofs.py) 分别处理表示、现实变化和结论依据。不能由某一项代替另一项。
- `explore` 在内存中分析尚未登记的问题。`advance` 可在一次请求中逐轮核查及执行。两者与 `propose`、`check-plan` 共用语义范围、要求展开和端口适用性规则。每条执行只为实际检查过的对象提供依据。
- 有限工况允许比较固定方案与依据已知信息调整的方案。连续参数域、真实装置或额外工况需要专门的证明或验证。
- 发布检查覆盖图结构，规划核查组件声明的条件。组件抽象质量、科学依据和长期复用价值需要独立的工程评价。
- Noema 固定并调用具体实现。通用算法合成、代码融合和跨学科整体优化需要对应的组件、工具与检查方法。

本架构说明描述当前代码支持的行为。组件的跨项目复用效果仍需用后续实际交付衡量。

## 阅读入口

| 问题 | 文档 |
| --- | --- |
| 知识、材料、计划和执行分别是什么 | [领域模型](domain-model.md) |
| 怎样只改一个条件，保留原问题和依据 | [工程情境与改题](context.md) |
| 如何询问一个命题，或要求一次新活动 | [判定与活动](inquiry.md) |
| BFO、本体、单位和工程模型如何接入 | [本体与互操作](ontology-and-interoperability.md) |
| 如何选择文件库、交付修订及核对当前可用版本 | [组件文件库规范](file-library.md) |
| 如何从需求检索候选、记录决定并发布组件 | [组件作者指南](knowledge-and-reuse.md) |
| 如何提出、核查和组合路线 | [规划与组合](planning-and-composition.md) |
| 怎样提炼多份计划、比较固定与可调整方案 | [过程提炼和有限工况](studies.md) |
| 如何执行、恢复和交接阶段产物 | [执行与恢复](execution-and-recovery.md) |
| 执行结果如何成为有范围的证据 | [证据与评估](evidence-and-assessment.md) |
| 如何通过 MCP 使用内核 | [本机接口](local-interfaces.md) |
