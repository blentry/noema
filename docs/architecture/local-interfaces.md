# 本机 MCP 接口

从工程目录打开 Codex 并说“用 Noema，帮我看看这套装置为什么抖”。首次注册见[使用说明](../../README.md)。MCP 服务在握手时提供工作指引，工具清单提供各自的请求格式。

Codex 将本次会话的工程目录作为绝对路径 `project_root` 传入每次调用。先调用 `open-project` 读取或建立 `.noema/project.json` 并找到 `.noema/tasks/`。每项任务一个 Markdown 文件，由 Codex 读写。记下原话、相对工程的材料位置、判据的来源、临时假设、待决定的问题与正式图和执行标识。用工程身份和任务标识构造目标及执行 IRI，以便在共享库中区分各项目。用户要求的报告等产物按约定写回工程目录。

MCP 请求中的 `file` 和 `directory` 使用绝对路径。服务的 `--workspace` 选择工作区，`--library` 选择组件文件库。工具响应中的 `library_files` 使用相对于所选文件库根目录的路径。[默认路径与文件库格式](file-library.md)

## 动作速查

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `open-project` | 当前工程的绝对目录 `project_root` | 稳定的 `project_id`、任务笔记目录 `tasks_dir` 及文件名列表 `tasks`。 |
| `blob` | `file` 或 `ref` | 写入返回 `sha256:` 加 64 位十六进制的短摘要。`ref` 接受这个短摘要，读回 Base64 字节。 |
| `draft-component` | `spec` 或 `from_plan`，后者可指定开放的 `open_steps` | 可编辑的原生知识图和身份。提炼草稿列出仍需核查的责任。[制作示例](knowledge-and-reuse.md) |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`，`document` 与 `file` 二选一。 | 仅在工程中登记，返回图 IRI、摘要和用途。 |
| `admit` | `graph`，先 `preview: true`，核对后送回 `review`、`decision` | 预览候选和摘要；正式收录记录及 `library_files`。 |
| `deliver` | `graph`、`implementation`（声明的交付组 IRI）、`directory` | 按依赖和摘要还原的实现清单。实际使用须另行取证。 |
| `export-bundle` | `roots` 和目标 `directory` | 带清单的离线知识目录。 |
| `import-bundle` | 已存在的本地知识目录 `directory` | 校验并登记的图和材料数量。 |
| `discover` | 可选 `output` 概念 IRI、`query` 文本和 `ontology_graphs` 本体范围 | 组件修订、命中依据、端口及字段、主张、关系、实现、必过检查、当前评估和缺口。 |
| `draft-goal` | `goal`、`requires`，可给 `available`、`selection`、`minimize`、`maximize` | 未发布的目标 `document`、能直接传给运行的 `inputs` 和缺值概念 `missing_values`。 |
| `classify` | 可指定 `graphs`、`timeout_seconds` | 本体判定、来源图和证据引用。省略或给空数组时检查基础公理。指定图会加入此次范围及其本地依赖。 |
| `propose` | `goal` 必填，可给 `root_goal`、`previous_execution`、`knowledge_graphs`、`ontology_graphs`、`max_calls`、`search_budget` | 候选路线、调用上限、可选的授权选择结果。未找到完整路线时可列出局部贡献。 |
| `check-plan` | `goal` 和 `candidate` 必填，其余范围参数同 `propose`，可给 `optimality` | 提交路线的可行性、未核实项，以及请求比较时的 `optimality_status`。`ready` 包含执行入口。 |
| `run` / `resume` | 两者都要 `plan`、`execution`。首次可给 `inputs`，恢复交接可给 `answer`，二者均可给 `max_steps` | 累计步数、运行状态、数据及适用请求或判断。 |
| `assess` | `case` 是资格用例 IRI，可给知识或模型范围 `graphs` 及 `ontology_graphs` | 用例状态、实际范围、判断和评估图。 |
| `inspect` | 可选 `graph` | 图列表，或指定图的 JSON-LD。 |
| `import-model` | SysML/KerML JSON 交换文件 `file` 及目标图 `model` | 模型图、原始字节来源，以及未映射项和未解析引用的报告。 |

`knowledge_graphs` 接收知识图和模型图。`ontology_graphs` 接收领域本体或单位图。工作区根据目标的证据要求纳入评估图。

**取回文件时注意两种表示。** 图中 `n:source` 或二进制输出的 `@id` 是 `urn:noema:blob:sha256:…`。用 `blob` 取原件时只去掉 `urn:noema:blob:`，保留 `sha256:`；写进源图时再使用完整 IRI。若需要整个实现的相对目录、入口、许可和依赖，直接使用 `discover` 给出的交付组和 `deliver`，不用从磁盘文件名反推路径。

## 从实值到运行

例如，已知质量和旋转等效质量，想得到可独立使用的纵向模型。对提供该模型的组件库，先用 `discover.output` 查输出概念，再发出下列 `draft-goal` 请求（省略每次都要给的 `project_root`）：

```json
{
  "goal": "urn:example:cart:balance",
  "requires": ["urn:noema:concept:LongitudinalBalanceModel"],
  "available": [{
    "concept": "urn:noema:concept:LongitudinalMassProperties",
    "protocol": "constant-mass",
    "value": {"mass_kg": 1000, "rotating_mass_kg": 100}
  }]
}
```

`requires` 可写概念 IRI、`{graph, port}` 或带条件的 `{name, concept, ...}`。`available` 用 `{concept, value}` 提供实值，只据此声明 JSON 编码与外层类型。也可用 `{graph, port}` 引用具名模型端口或组件输出，固定其单位、字段等条件；端口描述本身没有运行值。消费者的输入要求不能当成已有事实。上例的 `protocol` 来自工况已知的质量恒定前提。

重复概念用各自的 `name`（绝对 IRI）区分位置。用 `acceptance` 指定要验收的主张 IRI，用 `simulation: true` 标识模拟。`discover` 的 `history` 可提供同一工程早先的交付，显式引用 `{concept, execution, key}`，可另起位置名。引用只取已完成执行的正式交付并核查来源，不用重复输入值，也不能覆盖。改题时 `revises` 指向原目标图，`revision` 列出变化、原交付与重新核查要求；旧判断不会转移到新目标。

审阅约束，按 `publish(kind="goal", document=...)` 发布目标。将返回的图 IRI 给 `propose.goal`。本例只考察发现的模型和它依赖的运行器，在 `propose` 和 `check-plan` 的 `knowledge_graphs` 中给出该候选的 `graph` 和 `relations.usesGraph` 里的图。范围缩小后只比较这些候选；若想搜索替代路线，应一并纳入相关的其他知识。

选定路线后，把 `calls` 交给 `check-plan.candidate`。核对 `missing_values`，按位置键补足真实输入。把核查通过的 `plan_graph`、新的执行 IRI 与 `inputs` 分别交给 `run.plan`、`run.execution` 和 `run.inputs`。本例输出的 `value.variables` 给出惯性质量 1100 kg、重力 9806.65 N。二者不同是因为旋转等效质量影响加速所需的力，不增加实际重量。计算关系和依据可在 `value.relations` 和 `value.sources` 中核对。

## 提交外部候选与后续阶段

每个候选调用都给出 `component` 与 `graph`。独立实现还要成对提供 `implementation` 与 `implementation_graph`。同一组件可重复调用，用每项的 `inputs`、`outputs` 将局部端口名绑定到数据键 IRI。核查时沿用提案的 `knowledge_graphs`、`ontology_graphs`、`max_calls` 和阶段字段，以复现同一比较范围。也可以把作者自行设计的有序调用直接交给 `check-plan`。

首阶段可给 `root_goal` 指定总目标图。后续阶段用 `goal` 指向本阶段目标图，并给出 `root_goal` 和 `previous_execution`。内核读取前一阶段已接受或带条件完成的真实交付物，按原数据键、实际概念和端口条件核查继承值，保留尚未核实的条件。总目标、阶段目标和前一执行均为请求顶层字段。[阶段规划](planning-and-composition.md)

## 回答一次交接

普通交接进入 `waiting` 时，`resume` 复用同一 `plan` 和 `execution`。从 `handoffs` 核对问题、允许角色、上下文、答复端口和验收依据。`answer` 必填 `request`（本次请求 IRI）、`respondent`（答者 IRI）、`role`（`author` 或 `ai`）、`basis`（实际依据）和 `conditions`（无附加条件填 `[]`）。`value` 与 `unable` 二选一，分别交回符合端口的值或无法完成的原因。若原因是 `outcome_unknown`，则用 `observed_action.action_key` 和 `observed_action.outputs` 交回已观察到的外部动作结果。[交接示例](execution-and-recovery.md)

协议响应以 `result` 或 `error` 包装，MCP 用 `isError` 标识工具错误。规划状态包括 `proposed`、`ready`、`blocked`、`unknown` 和 `inconsistent`。运行状态包括 `waiting`、`limit`、`recheck_required`、`completed` 和 `rejected`。报告同时给出状态、原因和证据。`waiting` 表示流程等待外部答复或外部动作结果观察。`accepted` 为 `null` 时，当前执行没有肯定接受判断。[动作分派](../../src/noema/api.py) · [运行状态](execution-and-recovery.md)

## 版本和执行预算

用 `disposition` 记录某一发布图的可用状态。参数为 `graph`、`state`（`active`、`unavailable`、`withdrawn`）、`reason` 和本次请求的稳定 IRI `request`。重交相同请求会拿到同一回执。用 `impact` 加 `graph` 能查看受影响的组件、计划和执行。新执行会检查固定依赖的可用性，已发生的观测仍可追溯。

规划的 `max_calls` 约束单条路线的顶层调用次数，`search_budget` 约束探索工作量；显式请求比较时，读 `optimality_status` 判断比较结论。执行的 `max_steps` 约束累计状态推进次数，恢复时可提高。`max_actions` 和带时区的绝对 `deadline` 在首次执行时固定，限制外部动作和交接的发起。计划依赖被撤回时，恢复执行报告 `recheck_required`。[可行性与最优性](planning-and-composition.md) · [执行与恢复](execution-and-recovery.md)
