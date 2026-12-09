# CLI 与 MCP

CLI 名称是 `kernal`。格式为 `kernal --workspace 目录 动作 --input 请求文件`。省略 `--input` 时从标准输入读取 JSON。请求文件内的相对路径以该文件所在目录为基准，标准输入内的相对路径以当前目录为基准。MCP 以 `kernal-mcp --workspace 目录` 启动，工具名与命令相同，参数进入同一分派器。[CLI](../../src/kernal/cli.py) · [MCP](../../src/kernal/mcp_server.py) · [请求契约](../../src/kernal/contracts.py)

## 跑一遍参考文件例子

安装工程后，将[作者示例](03-library-authoring-retrieval.md)的三个 JSON-LD 文档按给定文件名放在同一目录。在该目录的 Bash 运行下面命令。如果也保存了[实验室本体](07-interfaces-and-packs.md)，可在规划前执行 `k publish <<< '{"kind":"ontology","file":"lab-ontology.jsonld"}'`。

```bash
k() { kernal --workspace ./lab-workspace "$@"; }
printf %s 100 > reference-g.json
k blob <<< '{"file":"reference-g.json"}'
k publish <<< '{"kind":"knowledge","file":"material.jsonld"}'
k publish <<< '{"kind":"knowledge","file":"reader.jsonld","preview":true}'
k publish <<< '{"kind":"knowledge","file":"reader.jsonld"}'
k publish <<< '{"kind":"goal","file":"goal.jsonld"}'
k discover <<< '{"output":"urn:lab:MassReferenceRecord"}'
k propose <<< '{"goal":"urn:lab:goal:v1"}' > proposal.json
python - <<'BUILD_REQUEST'
import json
from pathlib import Path
proposal = json.loads(Path("proposal.json").read_text())["result"]
assert proposal["status"] == "proposed", proposal
request = {"goal": "urn:lab:goal:v1", "candidate": proposal["candidates"][0]["calls"]}
Path("candidate.json").write_text(json.dumps(request))
BUILD_REQUEST
k check-plan --input candidate.json > checked.json
python - <<'BUILD_RUN'
import json
from pathlib import Path
checked = json.loads(Path("checked.json").read_text())["result"]
assert checked["status"] == "ready", checked
request = {"plan": checked["plan_graph"], "execution": "urn:lab:run:001"}
Path("run.json").write_text(json.dumps(request))
BUILD_RUN
k run --input run.json
k inspect <<< '{"graph":"urn:lab:run:001"}'
```

运行应返回 `status: "completed"`、`data["urn:lab:MassReferenceRecord"] = 100` 和 `accepted: true`。最后一条命令导出执行图，能从判断追到比较数值的那一步，也能查到被读取的文件摘要。示例只验了参考文件中这个数值。

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `blob` | `file` 或 `ref` | 写入返回摘要，读回返回 Base64 字节。 |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`，`document` 与 `file` 二选一，可选 `preview` | 图 IRI、摘要、用途和适用的复用候选。 |
| `discover` | 可选 `output` 概念 IRI、`query` 文本和 `ontology_graphs` 本体范围 | 组件修订、命中的标签或关系路径、范围和证据。 |
| `classify` | 可指定 `graphs`、`timeout_seconds` | 本体判定、来源图和证据引用。省略或给空数组时检查基础公理。指定图会加入此次范围及其本地依赖。 |
| `propose` | `goal` 必填，可给 `root_goal`、`previous_execution`、`knowledge_graphs`、`ontology_graphs`、`search_budget` | 返回待选定和核查的候选数组。 |
| `check-plan` | `goal` 和 `candidate` 必填，其余范围参数同 `propose`，可给 `optimality` | 核查调用方提交的有序调用序列。返回 `ready` 时包含执行入口。 |
| `run` / `resume` | 两者都要 `plan`、`execution`。首次可给 `inputs`，恢复交接可给 `answer`，二者均可给 `max_steps` | 累计步数、运行状态、数据及适用请求或判断。 |
| `assess` | `case` 是资格用例 IRI，可给知识或模型范围 `graphs` 及 `ontology_graphs` | 用例状态、实际范围、判断和评估图。 |
| `inspect` | 可选 `graph` | 图列表，或指定图的 JSON-LD。 |
| `import-model` | SysML/KerML JSON 交换文件 `file` 及目标图 `model` | 模型图、原始字节来源，以及未映射项和未解析引用的报告。 |

`knowledge_graphs` 接收知识图和模型图。`ontology_graphs` 接收领域本体或单位图。工作区根据目标的证据要求纳入评估图。

## 提交外部候选与后续阶段

外部 AI 或作者可以直接编写有序 candidate。每项同时给出 component 和 graph。选择独立实现时，配对给出 implementation 与 implementation_graph。名称均为 IRI，具体入口、连接和依赖从固定图解析。默认的 `check-plan` 核查提交序列。`optimality: true` 会在同一请求范围内比较其他候选。预算用尽且最优性尚未证实时返回 `unknown`。

下例假定已发布总目标与第二阶段目标，第一阶段执行已完成，并已发布所引用的契约。`root_goal`、`previous_execution` 与 `goal` 都是请求顶层字段，可用于 `propose` 和 `check-plan`。`goal` 指向本阶段目标图，`root_goal` 指向总目标图，`previous_execution` 指向前一阶段执行图。首阶段可只给 `root_goal`。上一执行的实际产物和端口成为后续核查的依据。

~~~json
{
  "goal": "urn:lab:goal:report-v1",
  "root_goal": "urn:lab:goal:campaign-v1",
  "previous_execution": "urn:lab:run:001",
  "candidate": [{"component":"urn:lab:make-report", "graph":"urn:lab:make-report:v1"}],
  "optimality": false
}
~~~

若提案显式给过 `knowledge_graphs`、`ontology_graphs` 或阶段字段，核查时应提交相同请求范围，以复现候选搜索条件。`propose` 的 `proposal_graph` 用于查看搜索结果。`run` 的 `plan` 参数取自状态为 `ready` 的 `check-plan` 响应中的 `plan_graph`。

## 回答一次交接

遇到 `waiting` 时，保留同一执行 IRI，用实际返回的 `request` 写一份请求文件，再运行 `kernal --workspace ./lab-workspace resume --input reply.json`。示例中的三个 IRI 替换为该次运行返回的值。`value` 使用交接要求的 JSON 值。状态为 `limit` 时可省略 `answer`，传入高于已用步数的 `max_steps`。

```json
{
  "plan":"urn:example:plan",
  "execution":"urn:example:run",
  "answer":{"request":"urn:example:request","value":100}
}
```

协议响应以 `result` 或 `error` 包装，CLI 顶层错误使用非零退出状态。规划状态包括 `proposed`、`ready`、`blocked`、`unknown` 和 `inconsistent`。运行状态包括 `waiting`、`limit`、`recheck_required`、`completed` 和 `rejected`。报告同时给出状态、原因和证据。`waiting` 表示流程等待外部答复或外部动作结果观察。`accepted` 为 `null` 时，当前执行没有肯定接受判断。[动作分派](../../src/kernal/api.py) · [运行状态](05-runtime-roles-tools.md)

## 版本和执行预算

用 `disposition` 记录某一发布图的可用状态。参数为 `graph`、`state`（`active`、`unavailable`、`withdrawn`）、`reason` 和本次请求的稳定 IRI `request`。重交相同请求会拿到同一回执。用 `impact` 加 `graph` 能查看受影响的组件、计划和执行。新执行会检查固定依赖的可用性，已发生的观测仍可追溯。

`propose` 的 `search_budget` 限制候选搜索工作量。`check-plan` 默认核查提交的 `candidate`。请求 `optimality` 时会搜索并比较其它路线。搜索提前结束时，最优性结论为 `unknown`。`run.max_steps` 限制累计状态推进次数，`max_actions` 和 `deadline` 限制外部动作及交接。外部动作发起后发生中断时，先核对实际结果，再用 `resume.observed_action` 提交对应的 `action_key` 和 `outputs`。普通交接问题使用 `resume.answer`。计划依赖被撤回时，恢复执行报告 `recheck_required`。
