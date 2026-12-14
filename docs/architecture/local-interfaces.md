# 本机 MCP 接口

从工程目录打开 Codex 并说“用 Noema，帮我看看这套装置为什么抖”。首次注册见[使用说明](../../README.md)。MCP 服务在握手时提供工作指引，工具清单提供各自的请求格式。

Codex 将本次会话的工程目录作为绝对路径 `project_root` 传入每次调用。先调用 `open-project` 读取或建立 `.noema/project.json` 并找到 `.noema/tasks/`。每项任务一个 Markdown 文件，由 Codex 读写。记下原话、相对工程的材料位置、判据的来源、临时假设、待决定的问题与回执 IRI。用户要求的报告等产物按约定写回工程目录。

MCP 请求中的 `file` 和 `directory` 使用绝对路径。服务的 `--workspace` 选择工作区，`--library` 选择组件文件库。工具响应中的 `library_files` 使用相对于所选文件库根目录的路径。[默认路径与文件库格式](file-library.md)

## 工程回执

`explore` 可按 `query`、`output`、`relation`、`want`、`given` 或一份 `base` 查找候选。`usage` 展示端口结构、语义和样例引用，`assertions` 列出能回答的关系。探索沿实际要求查找已有供应、历史成果和上游方法。`derivable` 是经接线分析可取得的输入，`missing` 汇总待补的叶子。各个备选方法的必要输入分别列在 `requirements`，选择其中一种方法时只需满足其前提。`conflicts` 保留协议差异和结构问题的 JSON Pointer。`truncated` 表示列表有截断，搜索是否完整另见 `coverage`。尚未执行的检查不得当作通过。

下面用 `call` 表示已带上 `project_root` 并取出 `result` 的 MCP 调用。质量保持恒定的前提来自装置说明。使用端口数组可以给出这类额外条件。仅有值时可用 `given={概念IRI: 值}`。

```python
call("explore", query="纵向")
mass = "urn:noema:concept:LongitudinalMassProperties"
first = call("advance", task="cart", request="cart/1",
             want=["urn:noema:concept:LongitudinalBalanceModel"],
             given=[{"concept": mass, "protocol": "constant-mass",
                     "value": {"mass_kg": 1000, "rotating_mass_kg": 100}}])
second = call("advance", request="cart/2", base=first["receipt"],
              change={mass: {"mass_kg": 1200, "rotating_mass_kg": 100}})
current = call("inspect", receipt=second["receipt"], current=True)
```

`request` 在本工程中唯一。相同请求重复发送会读回原回执，同键换内容会被拒绝。`task` 是检索名称，`inspect(task="cart")` 读取最近回执。继续研究时固定 `base`，同一基准可以产生多个分支。`change` 整份替换指定位置的值，`remove` 删除旧位置。`want` 与 `given` 分别使用 `requires` 与 `available` 的语义，判定和活动见[判定与活动](inquiry.md)。`adoption_basis` 给每个采用的方法图 IRI 记录理由，沿用范围限于本题及其继承分支。

| 回执内容 | 读取方式 |
| --- | --- |
| 问题与变化 | `goal`、`base`、`changes`。先给材料而没有目标时，`materials` 和 `questions` 保留在回执中。 |
| 成果与新工作 | `outputs` 按目标位置返回，`work` 列出该次执行已进入的外层调用。`reused` 指向所用的原执行、数据键及概念。 |
| 判断 | 分别检查 `accepted`、`decisions`、`premises`、`activities`、`derivations`、`claim_results` 和 `conditions`。 |
| 待决事项 | `questions` 给出缺口或选项。补齐材料或明确 `candidate` 后，带 `base` 和新的 `request` 继续。`partial` 表示已有独立结果，原问题仍待解决。 |
| 暂停与恢复 | `waiting`、`limit` 或 `recheck_required` 时固定 `base`，用新请求继续。需要时带 `answer` 或 `observed_action`，不能借此改写输入。`max_steps` 是累计步数上限，恢复时省略则使用默认值 1000。动作总额与截止时间保持原值。 |
| 搜索与执行 | `proposals`、`plans`、`executions` 分别列出提案、核查通过的计划、实际执行。`coverage.searches` 记录各轮停止原因，`explored`、`actions`、`steps` 记录开销。 |
| 原始记录 | `inspect(receipt=..., view="records")` 返回 `request` 与 `rounds`。每轮有 `draft`、`proposal`、`plan`、`run`，未进入的步骤为 `null`。部分工作另有 `partial`。`current=true` 的 `recheck` 数组按执行并列 `then` 与 `now`。`current_decisions` 复核条件推导。 |

`adoption_basis` 每项可写理由文本，也可用 `source`、`reason`、`scope`、`limits` 记录来源、理由、范围和限制。只有显式指定 `project_adoption=true` 并给齐已登记的 `adopt` 和依据，才设为本工程后续新判定的默认方法。显式设置空列表可清除约定。已分支的研究继续使用其原有依据，`alternative_methods` 提示其他声明。补交已检查的条件见[判定与活动](inquiry.md)。

### 有限对照

`advance` 的 `study` 同时声明 `choice` 位置、`scenarios` 工况、`options` 方案和 `metrics` 指标。工况和方案以 `name` 标识、以 `given` 给值。每个指标写 `name`、`output`、`pointer`、`unitCode`，可选 `min` 和 `max`。`limit` 默认允许三项方案。只有工况中标为 `available` 的观察位置才可列入 `depends_on`。观察值相同的工况必须选同一方案。

`study.rows` 给出各工况和方案的度量与凭据。`shared` 要求同一方案覆盖全部工况，`per_scenario` 允许逐工况选择，`adjustable` 只依赖声明时已经知道的信息。没有给定阈值时并列展示度量。比较完成且所有方案都未达目标时，问题可得到明确的否定回答。缺少一次核查则保留 `unknown`。[可运行的有限对照示例](../../tests/planning/test_studies.py)

可将 `receipt` 作为 `export-bundle` 的根交给另一工程。导入后按原 IRI 查询。举例见[接口回归](../../tests/interfaces/test_work.py)。

### 读取材料

`blob(file=...)` 返回完整材料 IRI，前缀为 `urn:noema:blob:sha256:`，后接 64 个小写十六进制字符。`ref`、图中的 `source` 以及样例材料使用同一表示。

```python
source = node["https://w3id.org/noema/source"][0]["@id"]
material = call("blob", ref=source)
```

## 动作速查

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `open-project` | 当前工程的绝对目录 `project_root`，可选 `foundations: true` | 稳定的 `project_id`、任务笔记目录 `tasks_dir` 及文件名列表 `tasks`。显式请求才登记随核心分发的三项核查方法。 |
| `explore` | 部分问题和事实，可选 `limit` | 候选、契约、可推导输入、外部缺口、冲突与历史线索 |
| `advance` | `request`，首次给目标和事实，后续给 `base` 与变化 | 可继续的回执、实际工作、结论和待答问题 |
| `blob` | `file` 或 `ref` | 写入返回完整材料 IRI。`ref` 接受同一 IRI，读回 Base64 字节。 |
| `draft-component` | `spec`、`from_receipt` 或 `from_plan`，后者接受单份或有序多份计划 | 可指定开放的事实、方法和实现。提炼草稿列出仍需核查的责任。[制作示例](knowledge-and-reuse.md) |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`，`document` 与 `file` 二选一。 | 仅在工程中登记，返回图 IRI、摘要和用途。 |
| `admit` | `graph`，先 `preview: true`，核对后送回 `review`、`decision` | 预览候选和摘要；正式收录记录及 `library_files`。 |
| `deliver` | `graph`、`implementation`（声明的交付组 IRI）、`directory` | 按依赖和摘要还原的实现清单。实际使用须另行取证。 |
| `export-bundle` | `roots` 和目标 `directory` | 带清单的离线知识目录。 |
| `import-bundle` | 已存在的本地知识目录 `directory` | 校验并登记的图和材料数量。 |
| `discover` | 可选 `output` 概念 IRI、`relation` 判定关系 IRI、`query` 文本和 `ontology_graphs` 本体范围 | 组件修订、端口、主张、关系、`assertions`、实现、检查、评估和缺口。按输出发现时另列 `history`。 |
| `draft-goal` | `goal`、`requires` / `activities` / `decide` 至少一项，可从 `revises` 显式继承；另可给 `available`、`adopt`、`assumptions` 和优化指标 | 未登记的 `document`、已知 `inputs`、缺值位置 `missing_values`、局部 `conflicts` 和改题差异 `revision`。 |
| `classify` | 可指定 `graphs`、`timeout_seconds` | 本体判定、来源图和证据引用。省略或给空数组时检查基础公理。指定图会加入此次范围及其本地依赖。 |
| `propose` | `goal` 必填，可给 `root_goal`、`previous_execution`、`knowledge_graphs`、`ontology_graphs`、`max_calls`、`search_budget` | 候选路线、调用上限、可选的授权选择结果。未找到完整路线时可列出局部贡献。 |
| `check-plan` | `goal` 和 `candidate` 必填，其余范围参数同 `propose`，可给 `optimality` | 提交路线的可行性、未核实项，以及请求比较时的 `optimality_status`。`ready` 包含执行入口。 |
| `run` / `resume` | 两者都要 `plan`、`execution`。首次可给 `inputs`，恢复交接可给 `answer`，二者均可给 `max_steps` | 累计步数、运行状态、数据及适用请求或判断。 |
| `assess` | `case` 是资格用例 IRI，可给知识或模型范围 `graphs` 及 `ontology_graphs` | 用例状态、实际范围、判断和评估图。 |
| `inspect` | `graph`、`receipt`、`task` 三选一，或不传 | 指定图的 JSON-LD、工程回执或图列表。可对回执或执行图请求 `current: true`。 |
| `import-model` | SysML/KerML JSON 交换文件 `file` 及目标图 `model` | 模型图、原始字节来源，以及未映射项和未解析引用的报告。 |

`knowledge_graphs` 接收知识图和模型图。规划默认搜索可用知识；模型图须由请求或实际依赖引入。`ontology_graphs` 接收领域本体或单位图。工作区根据目标的证据要求纳入评估图。

若需要整个实现的相对目录、入口、许可和依赖，使用 `discover` 给出的交付组和 `deliver`。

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

重复概念用各自的 `name`（绝对 IRI）区分位置。实值默认固定，只有 `parameter: true` 才能在运行时换值。`acceptance` 指定要验收的主张 IRI，`simulation: true` 标识模拟。`history` 中的已核查交付可用 `{concept, execution, key}` 显式引用，可另起位置名，不能覆盖。改题通常只要 `revises` 指向原目标图、`inherit: true` 和变化的条件。见[情境契约](context.md)和[判定与活动](inquiry.md)。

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
