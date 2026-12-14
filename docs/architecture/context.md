# 工程情境与改题

`draft-goal` 在草稿中固定本题采用的事实，不用目标要求反推已知量。`available` 的实值按 `name`（缺省为 `concept`）定位，键均为绝对 IRI。两个不同用途的电价即使概念相同，也要分别命名。例如：

```json
{
  "goal": "urn:plant:day1",
  "requires": ["urn:plant:Bill"],
  "available": [
    {"name":"urn:plant:dispatch", "concept":"urn:plant:Price", "value":1, "source":"合同第 3 条"},
    {"name":"urn:plant:settle", "concept":"urn:plant:Price", "value":1, "valueType":"number", "min":0, "max":2}
  ],
  "assumptions": [{"name":"urn:plant:no-tax", "value":true, "source":"算例约定"}]
}
```

`n:inputValues` 是目标上的一个 `rdf:JSON`：每个实值位置都有 `value`、`parameter` 和 `source`。来源省略时记录作出该声明的目标 IRI。只有名称和契约的来源端口仍列在 `missing_values`；历史供应通过端口的 `fromExecution` 与 `fromKey` 核查，不复制为新事实。草稿的 `inputs` 含全部已知实值，登记后的计划可不重报它们。

运行时 `context.inputs` 从 `goalGraph` 读值。固定值只能省略或原样重报。对象键顺序无关，数组顺序、数值表示及布尔类型有别。只有 `parameter: true` 开放新取值；默认取声明值，类型未写时由该值推断。换值须通过同一端口和字段的类型、编码、闭区间检查。重试同一执行仍必须与首次的实际输入一致，不能借参数改写检查点。

## 显式分支

日常使用 `advance` 时，传入不可变的回执 `base` 即可沿用此前目标，`change` 只需包含本轮更新的位置。`inspect(task=...)` 定位最近的回执。工程中其他研究的已核查交付也可参与组合，规划会重查实际依赖和适用范围。读取外部观测等依赖来源的工作跨研究复用还需明确来源。保留彼此独立、数值相等的观测身份。具体用法见[工程回执](local-interfaces.md#工程回执)。

先登记原目标，改结算价时另起目标：

```json
{
  "goal":"urn:plant:day2", "revises":"urn:plant:day1", "inherit":true,
  "available":[{"name":"urn:plant:settle", "concept":"urn:plant:Price", "value":1.5}]
}
```

`revises` 单独使用只记溯源；加 `inherit:true` 才沿用原情境。未提及的位置、来源和约束保留。按同名位置更新端口属性，字段按 JSON Pointer 更新；`value` 始终整份替换，换值未给新来源时记录新目标。`remove` 是要先删除的旧位置 IRI 数组，未知键报错。要舍弃原契约，可先删再声明。未给出的验收、模拟、优化、判定、活动和采用依据都继承；显式提交相应数组时使用新集合。至少保留一项交付、判定或活动。

`assumptions` 以 `name` 标识具体假设，记录 `source` 和非空 JSON 值；同名多来源可并列。分支按名称替换整组声明，`[]` 清空。`conflicts` 只列出同一名称下有不同值的断言（含同名固定事实），保留各方来源；不自动裁定真伪，也不把假设当作已核查结论。`adopt` 逐项指向本题采用的方法修订 IRI，不是执行证明。

`revision.changed_inputs` 和 `changed_requirements` 按位置比较。契约含概念、字段、角色、单位、对象与状态、范围、关系、来源绑定和活动限制；实值另比来源、值和开放性。`changes` 区分增删和修改，也列出验收、假设、硬约束等变化。历史交付清单只是复查线索；新目标仍要核查计划和判断。分支不修改原图、原执行或实物回执。

[草稿](../../src/noema/goal.py) · [事实读取](../../src/noema/context.py) · [反例](../../tests/planning/test_context.py)
