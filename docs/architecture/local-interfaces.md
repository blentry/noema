# 本机 MCP 接口

从工程目录打开 Codex 并说“用 Noema，帮我看看这套装置为什么抖”。首次注册见[使用说明](../../README.md)。MCP 服务在握手时提供工作指引，工具清单提供各自的请求格式。

Codex 将本次会话的工程目录作为绝对路径 `project_root` 传入每次调用。先调用 `open-project` 读取或建立 `.noema/project.json` 并找到 `.noema/tasks/`。每项任务一个 Markdown 文件，由 Codex 读写。记下原话、相对工程的材料位置、判据的来源、临时假设、待决定的问题与正式图和执行标识。用工程身份和任务标识构造目标及执行 IRI，以便在共享库中区分各项目。用户要求的报告等产物按约定写回工程目录。

MCP 请求中的 `file` 和 `directory` 使用绝对路径。服务的 `--workspace` 选择工作区，`--library` 选择组件文件库。工具响应中的 `library_files` 使用相对于所选文件库根目录的路径。[默认路径与文件库格式](file-library.md)

## 动作速查

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `open-project` | 当前工程的绝对目录 `project_root` | 稳定的 `project_id`、任务笔记目录 `tasks_dir` 及文件名列表 `tasks`。 |
| `blob` | `file` 或 `ref` | 写入返回摘要，读回返回 Base64 字节。 |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`，`document` 与 `file` 二选一。含组件的知识图先用 `preview` 获取比较摘要，正式提交带 `review` 和 `decision`。 | 图 IRI、摘要、用途；组件预览还给出复用候选和比较摘要。组件预览及正式发布都返回文件列表 `library_files`。 |
| `export-bundle` | `roots` 和目标 `directory` | 带清单的离线知识目录。 |
| `import-bundle` | 已存在的本地知识目录 `directory` | 校验并登记的图和材料数量。 |
| `discover` | 可选 `output` 概念 IRI、`query` 文本和 `ontology_graphs` 本体范围 | 组件修订、命中的标签或关系路径、范围和证据。 |
| `classify` | 可指定 `graphs`、`timeout_seconds` | 本体判定、来源图和证据引用。省略或给空数组时检查基础公理。指定图会加入此次范围及其本地依赖。 |
| `propose` | `goal` 必填，可给 `root_goal`、`previous_execution`、`knowledge_graphs`、`ontology_graphs`、`max_calls`、`search_budget` | 候选调用数组与本次调用上限。 |
| `check-plan` | `goal` 和 `candidate` 必填，其余范围参数同 `propose`，可给 `optimality` | 提交路线的可行性、未核实项，以及请求比较时的 `optimality_status`。`ready` 包含执行入口。 |
| `run` / `resume` | 两者都要 `plan`、`execution`。首次可给 `inputs`，恢复交接可给 `answer`，二者均可给 `max_steps` | 累计步数、运行状态、数据及适用请求或判断。 |
| `assess` | `case` 是资格用例 IRI，可给知识或模型范围 `graphs` 及 `ontology_graphs` | 用例状态、实际范围、判断和评估图。 |
| `inspect` | 可选 `graph` | 图列表，或指定图的 JSON-LD。 |
| `import-model` | SysML/KerML JSON 交换文件 `file` 及目标图 `model` | 模型图、原始字节来源，以及未映射项和未解析引用的报告。 |

`knowledge_graphs` 接收知识图和模型图。`ontology_graphs` 接收领域本体或单位图。工作区根据目标的证据要求纳入评估图。

## 提交外部候选与后续阶段

每个候选调用都给出 `component` 与 `graph`。独立实现还要成对提供 `implementation` 与 `implementation_graph`。同一组件可重复调用，用每项的 `inputs`、`outputs` 将局部端口名绑定到数据键 IRI。核查时沿用提案的 `knowledge_graphs`、`ontology_graphs`、`max_calls` 和阶段字段，以复现同一比较范围。也可以把作者自行设计的有序调用直接交给 `check-plan`。

首阶段可给 `root_goal` 指定总目标图。后续阶段用 `goal` 指向本阶段目标图，并给出 `root_goal` 和 `previous_execution`。内核从前一阶段已完成且接受的执行读取真实交付物，按原数据键、实际概念和端口条件核查继承值。总目标、阶段目标和前一执行均为请求顶层字段。[阶段规划](planning-and-composition.md)

## 回答一次交接

普通交接进入 `waiting` 时，`resume` 复用同一 `plan` 和 `execution`。在 `answer.request` 中照填运行返回的请求 IRI，`answer.value` 中填写符合该端口的实际 JSON 值。若原因是 `outcome_unknown`，则用 `observed_action.action_key` 和 `observed_action.outputs` 交回已观察到的外部动作结果。

协议响应以 `result` 或 `error` 包装，MCP 用 `isError` 标识工具错误。规划状态包括 `proposed`、`ready`、`blocked`、`unknown` 和 `inconsistent`。运行状态包括 `waiting`、`limit`、`recheck_required`、`completed` 和 `rejected`。报告同时给出状态、原因和证据。`waiting` 表示流程等待外部答复或外部动作结果观察。`accepted` 为 `null` 时，当前执行没有肯定接受判断。[动作分派](../../src/noema/api.py) · [运行状态](execution-and-recovery.md)

## 版本和执行预算

用 `disposition` 记录某一发布图的可用状态。参数为 `graph`、`state`（`active`、`unavailable`、`withdrawn`）、`reason` 和本次请求的稳定 IRI `request`。重交相同请求会拿到同一回执。用 `impact` 加 `graph` 能查看受影响的组件、计划和执行。新执行会检查固定依赖的可用性，已发生的观测仍可追溯。

规划的 `max_calls` 约束单条路线的顶层调用次数，`search_budget` 约束探索工作量；显式请求比较时，读 `optimality_status` 判断比较结论。执行的 `max_steps` 约束累计状态推进次数，恢复时可提高。`max_actions` 和带时区的绝对 `deadline` 在首次执行时固定，限制外部动作和交接的发起。计划依赖被撤回时，恢复执行报告 `recheck_required`。[可行性与最优性](planning-and-composition.md) · [执行与恢复](execution-and-recovery.md)
