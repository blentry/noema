# 判定与活动

“给我账单”“按当前条件再做一次结算”“账单在预算内吗”可以指向同一个工程，却需要不同的证据。

| `draft-goal` 要求 | 满足它的依据 | 能否沿用以前的工作 |
| --- | --- | --- |
| `requires` | 指定位置的交付符合契约 | 可以。已有交付仍需核对依赖和来源。 |
| `activities` | 本次实际发生且返回的调用 | 不能用旧事件代替。活动可以消费已有结果。 |
| `decide` | 已采用的方法对同一命题给出有证据的判断 | 可以。必须重新检查适用性。 |

三种要求可单独出现，也可组合。它们描述本题想得到什么，不给组件设定永久类别。`acceptance` 用于核对具名主张的执行实例，`requiresEvidence` 是使用既有资格证据的门槛。两者均不会因 `decide` 而取消。

## 从问题到方法

假设原目标 `urn:site:bill` 只要求电费对照，原执行已经结束。现在只问启用储能的未舍入费用是否不超过 55。先用 `discover` 查询 `relation: "urn:noema:relation:within-cost-ceiling"`，核对计价单位、计量点和判据。下例是确认采用该方法后的 `draft-goal` 参数，省略公共字段 `project_root`：

```json
{
  "goal": "urn:site:budget",
  "revises": "urn:site:bill",
  "inherit": true,
  "available": [
    {"concept": "urn:noema:concept:StorageCostCeiling", "value": {"max_active_cost": 55}}
  ],
  "adopt": ["urn:noema:component:storage-cost-ceiling:6.0.0"],
  "decide": [{
    "relation": "urn:noema:relation:within-cost-ceiling",
    "scope": "urn:noema:component:storage-cost-ceiling/scope",
    "arguments": {
      "bill": "urn:noema:concept:StorageGridCostComparison",
      "budget": "urn:noema:concept:StorageCostCeiling"
    }
  }]
}
```

`arguments` 指向实际数据位置，未另命名时位置就是概念 IRI。上例沿用原交付要求，账单可能来自本次调用，也可能来自前次执行的已核查输出。无需猜它的历史键。`adopt` 表示同意采用哪些精确修订，不代替调用和检查。只有原情境和证据仍适用时才有零新增调用的路线。`propose` 仍须经 `check-plan` 核查，即使选定的 `calls` 是空数组。

组件作者在 `draft-component.spec` 中给出相反方向的映射：从关系的具名参数到本组件的局部端口。这里截取上述组件的 `assertions`：

```json
[
  {
    "relation": "urn:noema:relation:within-cost-ceiling",
    "scope": "urn:noema:component:storage-cost-ceiling/scope",
    "arguments": {"budget": "request", "bill": "bill"},
    "output": "report",
    "pointer": "/value/decision"
  }
]
```

`output` 是被检查的返回端口，`pointer` 是其中判断所在的 JSON Pointer，省略时读取整个值。返回项包含 `verdict`，可附 `basis`、`conditions` 和 `questions`。额外的参考、证书和辅助输入可以参与检查，不必全部进入命题。例如两种证明可回答同一组配水事实、方案和价格的最优性；证书不同不等于问题不同。但换掉证书仍须重核它的适用性。

## 证据与验收

`decisionPlan` 固定实参、判定来源及本次活动位置。实际 `Invoke` 有 `stepPosition`，返回记录关联 `returnedOutput`、材料和检查事件。`decisionRecord` 保留每项判定及其证据。命题身份取决于关系、范围、具名实参、对象和原端口的语义契约。实参默认使用完整端口值的摘要。声明 `"candidate": {"port": "candidate", "pointer": "/point"}` 时，只用所指候选点的值计算这项实参的摘要。补充一个更便宜的替代点会改变证据，仍可反驳原命题。计算依赖和检查材料继续固定完整输入。

`assertions[].premises` 中每项给出 `relation`、`scope` 和从参数名到本地输入名的 `arguments`。`expect` 缺省为 `pass`。规划时用采用范围内的方法展开前提，按具体位置共享子问题。运行时逐条判定证明的前提，主问题列在 `decisions`，附加前提列在 `premises`。循环引用本身不能提供支持。

| `decisions[].verdict` | 询问是否成立 | 要求 `expect: "pass"` |
| --- | --- | --- |
| `pass` | 已回答：是 | 满足 |
| `fail` | 已回答：否 | 不满足 |
| `unknown` | 现有证据不足 | 未证实 |
| `conditional` | 证据附带未证条件 | 未无条件证实 |
| `conflict` | 依据相反，保留双方 | 未证实 |

也可显式要求 `expect: "fail"`。总验收还要满足交付、活动、检查、范围和条件要求。`completed` 本身不保证通过。方法运行出错、输出没有经过对应检查，不能据此把被问的命题判为假。同一工程可从其他分支或整体未决的运行中逐项核实依据。撤回会阻止依赖该依据的新执行。其他独立证明仍可支持原结论。有相反证据时保留双方，按 `inspect(receipt=..., current=true)` 并列复核当时与当前的依据。

例如价格处于 `[2,5]` 时，价格 2 的反例足以否定“所有价格都最优”，实际价格下的最优性仍未知。专业方法可在 `questions` 中给出待查的事实。带 `concept` 的问题会给出 `subgoals` 草稿参数。

若检查过的 `unknown` 结果还给出 `condition`、固定的 `given` 和 `branches`，`advance` 会在采用范围内递归求证。每个分支给出 `verdict` 和 `basis`。只声明充分条件时，条件不成立仍须保留未知。配水案例中价格是否达到 3 就能判断原方案的最优性，已经发生的行动改变可行域，需按新证书重新判断。

使用者也可提交 `observations`。每项带原回执中的 `question` 标识、`source`、`role`、`respondent`、`basis`、`conditions` 和 `verdict`。此时只引用原 `base`，修改工况须另开请求。记录保留原检查与答复来源。AI 的答复自动附加该问题标识作为待核实条件。原始专业判断仍可由 `inspect` 查询。[条件求证和撤回测试](../../tests/planning/test_inquiry.py)

## 本次必须发生的活动

两个分别声明的活动占用不同的实际调用位置，即使两次读取相同也会保留两个事件。多个成果可以引用同一次具名活动。判断统计独立性还需要专门的证据。

要求重新测量并用本次读数生成报告，可以给活动命名，并在交付位置引用它。

```json
{
  "activities": [{"name":"urn:lab:fresh", "component":"urn:lab:measure",
                  "graph":"urn:lab:measure:1", "arguments":{"sample":"urn:lab:batch-7"}}],
  "requires": [{"concept":"urn:lab:Report", "derivedFromActivity":"urn:lab:fresh"}]
}
```

`graph` 和 `arguments` 可省略，提供时分别约束修订和局部输入位置。规划核对连接路径，执行核对 `activities[].event` 和 `derivations` 所指的实际来源。旧读数即使数值相同也不能代替本次读数。仅要求端口来自本次工作时可用 `requireActivity: true`。实际物理效果需要单独检查或独立观测。

[工程情境](context.md) · [核查方法与资格](evidence-and-assessment.md) · [匹配与判断](../../src/noema/inquiry.py) · [公开接口反例](../../tests/planning/test_inquiry.py)
