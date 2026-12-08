# CLI 与 MCP

CLI 名称是 `kernal`。格式为 `kernal --workspace 目录 动作 --input 请求文件`。省略 `--input` 会从标准输入读取 JSON。用请求文件时，里面的相对文件名相对于请求文件的目录；用标准输入时相对于当前目录。MCP 以 `kernal-mcp --workspace 目录` 启动，工具名与命令相同，参数进入同一个分派器。[CLI](../../src/kernal/cli.py) · [MCP](../../src/kernal/mcp_server.py) · [请求契约](../../src/kernal/contracts.py)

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
k plan <<< '{"goal":"urn:lab:goal:v1"}' > decision.json
plan_iri=$(python -c 'import json; r=json.load(open("decision.json"))["result"]; assert r["status"]=="ready", r; print(r["plan_graph"])')
k run <<< "{\"plan\":\"$plan_iri\",\"execution\":\"urn:lab:run:001\"}"
k inspect <<< '{"graph":"urn:lab:run:001"}'
```

运行应返回 `status: "completed"`、`data["urn:lab:MassReferenceRecord"] = 100` 和 `accepted: true`。最后一条命令导出执行图，能从判断追到比较数值的那一步，也能查到被读取的文件摘要。示例只验了参考文件中这个数值。

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `blob` | `file` 或 `ref` | 写入返回摘要；读回返回 Base64 字节。 |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`；`document`、`file` 任选其一；可选 `preview` | 图 IRI、摘要、用途和适用的复用候选。 |
| `discover` | 可选 `output` 概念 IRI、`query` 文本 | 组件修订、命中的标签或关系路径、范围和证据。 |
| `classify` | 可指定 `graphs`、`timeout_seconds` | 本体判定、来源图和证据引用。省略 `graphs` 检查规划默认本体范围；传入 `[]` 检查空本体。 |
| `plan` | `goal` 为发布图 IRI；可选 `choice` 为候选 IRI | 语义检查；一致后返回计划图、候选、解释和选路状态。 |
| `run` / `resume` | 两者都要 `plan`、`execution`；首次可给 `inputs`，恢复交接可给 `answer`，均可给 `max_steps` | 累计步数、运行状态、数据，以及适用的请求或判定。 |
| `assess` | `case` 是资格用例 IRI；可给固定范围 `graphs` | 用例状态、实际范围、判定和评估图。 |
| `inspect` | 可选 `graph` | 图列表，或指定图的 JSON-LD。 |
| `import-model` | SysML/KerML JSON 交换文件 `file` 及目标图 `model` | 模型图、原始字节来源，以及未映射项和未解析引用的报告。 |

## 回答一次交接

遇到 `waiting` 时，保留同一执行 IRI，用实际返回的 `request` 写一份请求文件，再运行 `kernal --workspace ./lab-workspace resume --input reply.json`。以下字段中的三个 IRI 需换成该次运行返回的值；`value` 取交接要求的 JSON 值。若状态是 `limit`，可以省略 `answer`，传入比已用步数更大的 `max_steps`。

```json
{
  "plan":"urn:example:plan",
  "execution":"urn:example:run",
  "answer":{"request":"urn:example:request","value":100}
}
```

协议响应以 `result` 或 `error` 包装；CLI 遇到顶层错误会以非零状态退出。成功收到报告之后，还要读内部状态。例如 `selection_required` 需要选择，`waiting` 需要外部答复，`accepted: null` 表示没有肯定的验收判定。[动作分派](../../src/kernal/api.py)

## 版本和执行预算

用 `disposition` 记录某一发布图的可用状态。参数为 `graph`、`state`（`active`、`unavailable`、`withdrawn`）、`reason` 和本次请求的稳定 IRI `request`。重交相同请求会拿到同一回执。用 `impact` 加 `graph` 能查看受影响的组件、计划和执行。新执行会检查固定依赖的可用性，已发生的观测仍可追溯。

`plan.search_budget` 限制一次搜索的工作量。搜索提前结束时，结论为 `unknown`。`run.max_steps` 限制状态转移的步数；`max_actions` 限制外部动作；`deadline` 是带时区的绝对时间。外部动作发起后若进程中断，应核对已发生的动作，再用 `resume.observed_action` 提交对应的 `action_key` 和 `outputs`。普通的交接问题仍通过 `resume.answer` 回答。
