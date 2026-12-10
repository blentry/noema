# 本机接口：CLI 与 MCP

CLI 名称是 `kernal`。格式为 `kernal --workspace 目录 动作 --input 请求文件`。省略 `--input` 时从标准输入读取 JSON。请求文件内的相对路径以该文件所在目录为基准，标准输入内的相对路径以当前目录为基准。MCP 以 `kernal-mcp --workspace 目录` 启动，工具名与命令相同，参数进入同一分派器。[CLI](../../src/kernal/cli.py) · [MCP](../../src/kernal/mcp_server.py) · [请求格式](../../src/kernal/contracts.py)

## 从空工作区读取一份质量参考文件

实验报告需要引用一份以克计的参考值，并能交代数字来自哪个文件。在仓库根目录完成 `uv sync --locked`、备好 Java 17 后，将整个代码块交给 Bash。它调用本机 CLI，在新的临时目录中生成材料、组件和目标三份 JSON-LD，并保留源工作区、离线包和收件工作区供检查。

```bash
.venv/bin/python - <<'PY'
import base64
import json
from pathlib import Path
import subprocess
import tempfile

cli = Path(".venv/bin/kernal").resolve()
work = Path(tempfile.mkdtemp(prefix="noema-reference-"))
print(f"示例目录 {work}", flush=True)

def call(action, *, workspace="source", **request):
    proc = subprocess.run([str(cli), "--workspace", workspace, action],
                          cwd=work, input=json.dumps(request), text=True, capture_output=True)
    if proc.returncode:
        raise RuntimeError(f"{action}: {proc.stdout} {proc.stderr}")
    return json.loads(proc.stdout)["result"]

def ref(iri):
    return {"@id": iri}

def document(filename, graph, rows):
    body = {"@context": {"n": "https://w3id.org/noema/", "lab": "urn:lab:"},
            "@id": graph, "@graph": rows}
    (work / filename).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")

output = "urn:lab:MassReferenceRecord"
(work / "reference-g.json").write_bytes(b"100")
blob = call("blob", file="reference-g.json")["ref"]
source = ref("urn:noema:blob:" + blob)
document("material.jsonld", "lab:material:v1", [
    {"@id": "lab:reference", "@type": "n:MaterialRecord", "n:source": source}
])
document("reader.jsonld", "lab:reader:v1", [
    {"@id": "lab:reader", "@type": "n:Component", "n:version": "1",
     "n:scope": ref("lab:bench"), "n:claim": ref("lab:file-value"),
     "n:usesGraph": ref("lab:material:v1"), "n:provides": ref(output),
     "n:outputPort": ref("lab:grams"), "n:entry": ref("lab:read"),
     "n:requiresCheck": ref("lab:check")},
    {"@id": "lab:file-value", "@type": "n:Claim", "n:scope": ref("lab:bench"),
     "n:statement": "该参考文件记录 100 g", "n:verificationMethod": "将读出的克数与约定值 100 比较"},
    {"@id": "lab:grams", "@type": "n:Port", "n:portName": "grams",
     "n:concept": ref(output), "n:unitCode": "g"},
    {"@id": "lab:read", "@type": "n:Data", "n:source": source,
     "n:mediaType": "application/json", "n:resultKey": "grams", "n:next": ref("lab:check")},
    {"@id": "lab:check", "@type": "n:Check", "n:guardKey": "grams", "n:equals": 100,
     "n:evidence": ref("lab:reference"), "n:next": ref("lab:end")},
    {"@id": "lab:end", "@type": "n:Final"}
])
document("goal.jsonld", "lab:goal:v1", [
    {"@id": "lab:goal", "@type": "n:Goal", "n:requires": ref(output),
     "n:requiresCheck": ref("lab:check")}
])

call("publish", kind="knowledge", file="material.jsonld")
assert call("discover", output=output)["candidates"] == []
draft = {"kind": "knowledge", "file": "reader.jsonld"}
preview = call("publish", **draft, preview=True)
assert preview["status"] == "preview" and preview["reuse_candidates"] == []
decision = {"author": "urn:lab:author", "choice": "create",
            "reason": "工作区尚无可交付该参考记录的组件，报告需要能复查文件来源",
            "boundary": "固定 JSON 文件中的克数", "evidence_limits": "未测量秤的实物准确度"}
published = call("publish", **draft, review=preview["review"], decision=decision)
assert published["graph"] == "urn:lab:reader:v1" and not published.get("preview")
goal = call("publish", kind="goal", file="goal.jsonld")["graph"]
assert [c["graph"] for c in call("discover", output=output)["candidates"]] == [published["graph"]]

scope = {"goal": goal, "max_calls": 1}
proposal = call("propose", **scope)
assert proposal["status"] == "proposed", proposal
candidate, = proposal["candidates"]
plan = call("check-plan", **scope, candidate=candidate["calls"])
assert (plan["status"], plan["feasibility"]) == ("ready", "feasible"), plan
execution = "urn:lab:run:001"
run = call("run", plan=plan["plan_graph"], execution=execution)
assert (run["status"], run["accepted"], run["data"][output]) == ("completed", True, 100), run

call("export-bundle", roots=[execution], directory="delivery")
call("import-bundle", workspace="recipient", directory="delivery")
receipt = call("inspect", workspace="recipient", graph=execution)["document"]
n = "https://w3id.org/noema/"
rows = {row["@id"]: row for row in receipt[0]["@graph"]}
assert rows[execution][n + "judgment"] == [ref(run["judgment"])]
evidence, = rows[run["judgment"]][n + "evidence"]
check = rows[evidence["@id"]]
assert check[n + "outcome"] == [{"@value": "pass"}]
assert ref("urn:lab:reference") in check["http://www.w3.org/ns/prov#used"]
copied = call("blob", workspace="recipient", ref=blob)
assert base64.b64decode(copied["data_base64"]) == b"100"
print(proposal["status"], plan["status"], run["status"], run["accepted"], run["data"][output])
PY
```

末行应为 `proposed ready completed True 100`。这里的肯定判断只覆盖“读出的数值等于 100”。收件工作区可以通过执行图追到判断和检查证据，也可以按摘要取回写着 `100` 的原始字节。若要判断某台秤是否准确，还需要校准和独立测量证据。

## 动作速查

| 动作 | 请求中的关键字段 | 返回什么 |
| --- | --- | --- |
| `blob` | `file` 或 `ref` | 写入返回摘要，读回返回 Base64 字节。 |
| `publish` | `kind` 取 `knowledge`、`goal`、`ontology` 或 `model`，`document` 与 `file` 二选一。含组件的知识图先用 `preview` 获取比较摘要，正式提交带 `review` 和 `decision`。 | 图 IRI、摘要、用途；组件预览还给出复用候选和比较摘要。 |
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

协议响应以 `result` 或 `error` 包装，CLI 顶层错误使用非零退出状态。规划状态包括 `proposed`、`ready`、`blocked`、`unknown` 和 `inconsistent`。运行状态包括 `waiting`、`limit`、`recheck_required`、`completed` 和 `rejected`。报告同时给出状态、原因和证据。`waiting` 表示流程等待外部答复或外部动作结果观察。`accepted` 为 `null` 时，当前执行没有肯定接受判断。[动作分派](../../src/kernal/api.py) · [运行状态](execution-and-recovery.md)

## 版本和执行预算

用 `disposition` 记录某一发布图的可用状态。参数为 `graph`、`state`（`active`、`unavailable`、`withdrawn`）、`reason` 和本次请求的稳定 IRI `request`。重交相同请求会拿到同一回执。用 `impact` 加 `graph` 能查看受影响的组件、计划和执行。新执行会检查固定依赖的可用性，已发生的观测仍可追溯。

规划的 `max_calls` 约束单条路线的顶层调用次数，`search_budget` 约束探索工作量；显式请求比较时，读 `optimality_status` 判断比较结论。执行的 `max_steps` 约束累计状态推进次数，恢复时可提高。`max_actions` 和带时区的绝对 `deadline` 在首次执行时固定，限制外部动作和交接的发起。计划依赖被撤回时，恢复执行报告 `recheck_required`。[可行性与最优性](planning-and-composition.md) · [执行与恢复](execution-and-recovery.md)
