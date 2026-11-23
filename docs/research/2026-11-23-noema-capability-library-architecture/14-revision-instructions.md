# 14 修改指令：把"配方"改为"推导 + 模板"

> 这是给实施 AI 的机械修改指令。**不需要先做实验**；验收只用静态检查（schema 校验、样例解析、引用完整性、grep 一致性）。
> 目标：把"配方"从一个库对象种类，改回它应有的位置——**推导是复用单位，模板是推导的泛化，方法是搜索规则，草案是未检查的候选**。
> 原则：只改设计层；保留真实实验、schema 骨架、协议纪律、端口语义。

---

## 0. 执行顺序

1. 复制一份工作副本，在任何修改前先冻结。
2. 改 schema（第 3 节）。
3. 改 examples（第 4 节）。
4. 改校验脚本（第 5 节）。
5. 改文档（第 6 节），按 02 → 03 → 04 → 08 → 09 → 10 → 11 → 12 → 01 → README 的顺序。
6. 跑第 8 节的一致性检查。
7. 提交；一次提交只做一类改动（schema / examples / docs 分开）。

**不要**新增对象种类；**不要**保留 `recipe` 作为 `entry.kind`；**不要**把本文的默认值写成协议契约。

---

## 1. 全局术语替换表

| 旧说法 | 新说法 | 说明 |
|---|---|---|
| 配方（作为库对象、entry kind） | **删除** | 按语境改为：推导（derivation）、模板（template）、候选子图（candidate subgraph）、方法（method） |
| 配方图 / 具名配方 | 推导 / 已发布模板 | 已检查的图是推导；泛化后发布的是模板 |
| 局部配方 | 候选子图 | 外部 AI 提交的是待检查的图，不是库对象 |
| 种子配方 | 种子推导 / 种子模板 | 领域包携带的是示例推导或已发布模板 |
| 槽（slot，节点种类） | 未绑定端口 / 缺口（gap） | 未绑定输入不是一个节点 |
| 简卡 / 简短报告 | 报告卡片 / 首轮报告 | 保留"卡片"这个词，但它是投影，不是对象 |
| 4 KiB / 3 张卡（契约） | `default_report_budget` / `max_cards`（默认值） | 见第 7 节 |
| 10 万条（产品面向） | 设计负载点（design load） | 不是上限，不是语义边界 |
| 0.205% 验收 | 0.205% 数值验证（solution verification） | 不是 validation |
| 配方验收 / 配方适用条件 | 模板的 side conditions 与实例证据 | 见第 3.2 节 |

**硬规则**：在规范性正文、schema、协议、examples 的 `kind` 与动作名中，不得出现 `recipe` / `配方`。历史说明可以出现一次，格式为"旧版 recipe 已迁移为 template"。

---

## 2. 对象模型（唯一权威定义）

### 2.1 七个对象

| 对象 | 定义 | 存放 | 是否可检索 |
|---|---|---|---|
| **Goal** | `(target, outputs τ, acceptance Φ, constraints, parent_goal_ref?)` | goal 命名空间；`noema.goal/1` | 否（可存 goal template，另见 2.4） |
| **Capability** | `(Γ → τ, pre, post, effects, binding)`，叶算子 | `entry.kind = capability` | 是 |
| **Content** | 资料：`(media_type, blob, source.revision, validity, constraints)` | `entry.kind = content` | 是 |
| **Adapter** | 有方向转换：`(from, to, coercion, coherence_tests)` | `entry.kind = adapter` | 是 |
| **Derivation** | 带绑定的能力调用 DAG，边界 `Γ ⊢ τ`，附假设、判断、快照；内容寻址 | 账本；`noema.derivation/1` | 否（可被引用、被泛化） |
| **Template** | 推导的泛化：参数、side conditions、实例、反例、证据 | `noema.template/1` | 是，但标记 `derived: true` |
| **Method** | 分解规则：`(goal pattern → subgoals)` | `methods/`；`noema.method/1` | 仅在 `discover(mode=methods)` 时 |

**Package / Snapshot** 是分发与冻结单位，不是条目：`noema.package/1`（pins + set_test）、`snapshot`（条目摘要 + 策略 + 词表版本）。原 `bundle` 归到这里。

**Goal template** 是可复用的目标：`noema.goal.template/1`，放 goal 命名空间，不参与能力检索。

### 2.2 Entry kinds（只有三个）

```
entry.kind ∈ { capability, content, adapter }
```

- `method` 不是 entry kind；它是独立的规划对象，单独 schema、单独索引、默认不出现在能力检索结果里。
- `bundle` 不是 entry kind；它是 package。
- `requirement` 不是 entry kind；它是 goal template。
- `template` 不是 entry kind；它是 derivation 的派生视图。

### 2.3 Derivation 字段

```json
{
  "schema": "noema.derivation/1",
  "id": "sha256:…",
  "boundary": {
    "inputs":  [ { "name": "plant", "port": "…" } ],
    "outputs": [ { "name": "trace", "port": "…" } ]
  },
  "snapshot": "sha256:…",
  "goal_ref": "…",
  "nodes": [ {
    "id": "n1",
    "capability": "ncap://local.noema/ctrl/lqr",
    "version": "1.4.0",
    "digest": "sha256:…",
    "bindings": { "Ts": "0.01" },
    "inputs":  { "plant": "sha256:…" },
    "outputs": { "controller": "sha256:…" },
    "assumptions": [ "…" ],
    "judgments": [ "sha256:…" ]
  } ],
  "edges": [ { "from": "n0.y", "to": "n1.x", "reason": "unify|coerce|adapter|reuse" } ],
  "acceptance": [ "…" ],
  "assumptions": [ "…" ],
  "judgments": [ "sha256:…" ],
  "parent": "sha256:… | null",
  "supersedes": "sha256:… | null"
}
```

**复用判定（写进文档与校验脚本）**：

```
embed(D, need) 成立，当且仅当：
  1. need.inputs  ⊑ D.boundary.inputs
  2. D.boundary.outputs ⊑ need.outputs
  3. ∀ a ∈ D.assumptions：discharge(a, snapshot)
  4. ∀ j ∈ D.judgments：valid(j, snapshot)
```

不成立时返回 `interface_mismatch` 或 `guarantee_shortfall`，不得静默接入。

### 2.4 Template 字段

```json
{
  "schema": "noema.template/1",
  "id": "ncap://…/template/…",
  "version": "1.0.0",
  "derived_from": [ "sha256:derivation…" ],
  "parameters": [ {
    "name": "sensor",
    "type": "port | constant | capability_ref",
    "domain": "…"
  } ],
  "side_conditions": [ { "expr": "…", "checker": "…" } ],
  "boundary": { "inputs": [ … ], "outputs": [ … ] },
  "body": { "nodes": [ … ], "edges": [ … ] },
  "acceptance": [ … ],
  "instances": [ { "substitution": { … }, "derivation": "sha256:…" } ],
  "counterexamples": [ … ],
  "evidence": [ … ],
  "status": "draft | published | deprecated",
  "provenance": { "authored_by": "…", "reviewed_by": "…" }
}
```

**发布规则**：

- `status=published` 至少要求：1 条实例推导；要么 side_conditions 有检查器证明，要么 ≥3 条不同实例；无已知反例；作者签字。
- 模板**永远只产生候选**：`instantiate(T, σ)` 的结果必须重新检查，不能直接当作推导。
- 模板在检索结果里带 `derived: true`，排序低于原生能力；外部 AI 必须能从卡片看出"这是泛化，不是已验证步骤"。

### 2.5 Method 字段（最小）

```json
{
  "schema": "noema.method/1",
  "id": "ncap://…/method/…",
  "goal_pattern": { "outputs": [ … ], "acceptance": [ … ] },
  "subgoals": [ { "goal": "…", "order": "seq|par|alt" } ],
  "strategy": "…"
}
```

方法只影响搜索顺序与分解建议；它的正确性是"产生的子目标可完成"，属于规划器质量，不进入证据账本。

### 2.6 计划图

- 节点只有两种：`capability` 调用、`subgoal`。
- 边只有一种：数据依赖（`unify | coerce | adapter | reuse`）。
- **未绑定输入不是节点，是 gap**。
- gap 由未绑定端口派生：

| 条件 | 结果 |
|---|---|
| 该端口类型无生产者、无推导边界可嵌入、无 adapter 链 | `missing_capability` |
| 有生产者但无材料 | `missing_material` |
| 声明了 `handoff` | `missing_material`，`fulfillment=handoff` |
| 多个候选无法区分 | `ambiguity` |
| 有生产者但保证不足 | `guarantee_shortfall` |

`fulfillment ∈ { auto, material, handoff, subgoal }`；`kind` 仍是原来的九类。不要新增 `slot` 节点，也不要新增 `handoff` 作为独立 kind。

---

## 3. Schema 修改

### 3.1 `schemas/entry.schema.json`

- `$id` 改为 `noema.entry/2`。
- `kind` 枚举改为 `["capability", "content", "adapter"]`。
- 删除 `recipe`、`bundle`、`requirement` 的 payload 分支。
- `payload` 用 `oneOf` 按 `kind` 判别；每个分支加 `"kind"` 常量。
- 保留现有必填字段（id/version/title/summary/scope/provenance_ref/license/redistribution/judgment_refs/payload）。
- 增加可选 `derived_from`（仅当条目由推导泛化而来，但模板不走 entry；此字段留给 adapter 的"由某次转换泛化"场景，可省略）。
- 增加 `entry_version` 常量 `2`。

### 3.2 `schemas/recipe.schema.json` → `schemas/template.schema.json`

- 删除旧 `$id`；新 `$id` 为 `noema.template/1`。
- 用 2.4 的字段替换。
- `body.nodes` 只允许 `capability` 与 `subgoal`；不得出现 `slot`。
- `instances` 必填（至少 1 条）当 `status=published`。
- 保留 `acceptance`、`boundary`。
- 文件名可保留 `recipe.schema.json` 作为弃用别名，但 `$id` 与文档必须用 template；建议直接改名，并更新所有引用。

### 3.3 新增 `schemas/derivation.schema.json`

- 用 2.3 的字段。
- `id` 必须等于对规范化内容（去掉 `id` 自身）计算的 SHA-256。
- `nodes[].judgments` 与 `assumptions` 允许为空，但空表示"未检查"，必须在 `status` 或报告中体现，不能默认通过。

### 3.4 `schemas/protocol.schema.json`

- 动作枚举改为七个动词：

```
discover | check | freeze | run | submit | inspect | register
```

- 每个动词带 `mode` 或 `projection`：

| 动词 | mode / projection | 覆盖旧动作 |
|---|---|---|
| `discover` | `describe` / `list` / `search` | describe、capabilities.list、catalog.search |
| `check` | `validate` / `plan` / `change` | precheck、plan.check、request_change |
| `freeze` | — | plan.freeze |
| `run` | — | plan.run |
| `submit` | — | solution.submit |
| `inspect` | `report` / `gap` / `verdict` / `trace` / `artifact` / `status` | plan.explain、verdict.get、trace.get、artifact.get、plan.status |
| `register` | `entry` / `template` | capability.register |

- 保留 `request_key`、`report_ref`、`scope`、`stop_reason`、错误码。
- `check(mode=change)` 的 payload 必须带 `parent_goal_ref` 与新 `goal`；拒绝同一请求同时带 `goal` 与 `report_ref`（保留旧的 `silent-goal-change` 反例语义）。
- `run` 的响应只返回执行引用；状态查询走 `inspect(projection=status)`。

### 3.5 `schemas/assurance.schema.json`

- 增加可选 `claim_kind`（`contract | stability | fit | compatibility | …`）。
- 增加可选 `axis`：`verification | validation | uncertainty | integration`。
- 保留 E0–E4；正文说明"等级只在同一 claim_kind 内比较"。

### 3.6 `schemas/goal.schema.json`

- 增加可选 `parent_goal_ref`（目标版本链）。
- 不改其他字段。

### 3.7 新增 `schemas/package.schema.json`

- `$id` 为 `noema.package/1`；字段 `pins[]`、`set_test`、`created_at`。
- 原 `bundle` 的 examples 迁到这里。

---

## 4. Examples 修改

### 4.1 重命名

| 旧文件 | 新文件 | 说明 |
|---|---|---|
| `examples/recipe/feedback.valid.json` | `examples/candidate/feedback.valid.json` | 候选子图，不是库对象 |
| `examples/recipe/pcb-layout.valid.json` | `examples/candidate/pcb-layout.valid.json` | 候选子图 |
| `examples/recipe/feedback.invalid.json` | `examples/candidate/feedback.invalid.json` | 保留反例 |
| （无） | `examples/template/pcb-layout.template.json` | 新增：由候选/推导泛化出的模板，带 instances 与 side_conditions |
| （无） | `examples/derivation/lqr.derivation.json` | 新增：一条 3 节点推导，供复用与 template 示例引用 |

### 4.2 内容修改

- 所有 `examples/entry/*.json`：删除 `kind: recipe/bundle/requirement` 的样例；`board-artifact` 保持 `content`；`misra1a-fit` 保持 `capability`；`offset-module` 保持 `adapter`。
- `examples/goal/*.json`：如需演示版本链，加 `parent_goal_ref`。
- `examples/protocol/*.json`：动作名按 3.4 的表替换；`replace-subgraph.valid.json` 的 `recipe` 字段改为 `candidate`；`action_cases.json` 重写为七个动词的案例（每个动词至少一个成功、一个失败）。
- `examples/port/*.json`：不改。
- `examples/check_graphs.py`：节点种类改为 `capability/subgoal`；删除 `slot` 分支；未绑定端口生成 gap 的断言。

---

## 5. 校验脚本修改

- `examples/validate_contracts.py`：加载新 schema 名称；校验 `entry.kind` 只有三个值；校验 `template` 的 `status=published` 必须有 `instances`；校验 `derivation.id` 的摘要一致性。
- `examples/check_graphs.py`：校验计划图无 `slot` 节点；每个未绑定输入生成一个 gap；反馈环只允许出现在 `repeat` 子目标或能力内部声明。
- `evidence/two_projects/check.py`：把"配方"断言改为"推导/候选子图"断言；共享步骤用推导边界复用判定。
- `evidence/registration/replay.py`：不变（登记事务与本次修改无关）。

---

## 6. 文档逐章修改

### 6.1 `README.md`

- 开头"搜索可复用的能力和配方" → "搜索可复用的能力、推导和已发布模板"。
- "本包是六项设计的实施规范" → 保留，但补一句"复用单位是推导；模板是推导的泛化"。
- "从一次真实交互读起"：把"交一段局部配方" → "交一段候选子图"。
- "重放契约"：更新 schema 列表（entry / port / goal / template / derivation / protocol / assurance / package）。
- "已运行的软件链"：0.205% 改为"数值解与解析解相差 0.205%（solution verification）"；补一句"当前没有实验 validation"。
- 新增一节"对象与术语"（四原语 + 三个 entry kind + 派生对象），放在"实施导航"之前。

### 6.2 `01-vision-scope-principles.md`

- 参与者表：外部 AI "可提出局部配方" → "可提交候选子图"。
- "核心交付通用的配方、接口……" → "核心交付通用的能力、推导、模板、接口、搜索、检查、溯源机制"。
- 首版约束："100,000 条英文库条目" → "设计负载点 100,000 条；在 1 万 / 10 万 / 50 万三档测"。
- 新增一条原则："复用是推导的嵌入；模板是推导的泛化；草案不是库对象。"
- 新增一条："报告首轮预算是默认值，不是契约。"

### 6.3 `02-domain-model.md`

- 标题改为"目标、推导与执行记录"。
- 对象表：删除 Recipe 行；新增 Derivation、Template 两行；`bundle/requirement` 不在本表（分别指向 package/goal）。
- 删除"配方是可部分绑定的有向图"整节，替换为两节：
  - "推导是可复用的证明"：边界 `Γ ⊢ τ`、节点、边、假设、判断、快照；复用判定四条。
  - "模板是推导的泛化"：参数、side conditions、实例、反例、证据、发布规则；模板只产生候选。
- 节点表：`capability / subgoal`；删除 `recipe`、`slot`。
- "登记、补全与冻结"五步：
  1. 读取草案（candidate），校验边界；
  2. 检查图（节点、边、gap；反馈环规则）；
  3. 绑定与补全（未绑定端口 → gap，九类归因）；
  4. 冻结（固定推导/能力版本、材料、参数、检查器、预算、交接、残余义务）；
  5. 续查或复用（按 2.3 的四条判定；发布时泛化为模板）。
- "冷启动"：种子配方 → 种子推导 / 种子模板。

### 6.4 `03-library-authoring-retrieval.md`

- 开头"寻找适用的整份配方" → "寻找可复用的推导与已发布模板"。
- 条目表：只留 `content / capability / adapter`；`recipe` 改为"模板（派生视图，不在此表）"；`bundle` 移到"包与快照"；`requirement` 移到"目标模板"。
- "从项目交付到下次复用"：把"布局流程登记为 recipe"改为"布局候选子图检查通过后成为推导；作者可将其泛化为模板并附实例证据"。
- 检索通道：增加"模板作为 `derived: true` 的候选，排序低于原生能力；不得替代推导检查"。
- 短报告与完整库：把"4 KiB"标为默认值；增加"可配置"。
- 十万条：标为设计负载点。

### 6.5 `04-planning-gaps-composition.md`

- 开头"附一份已有配方" → "附一份候选子图"。
- 三层判定不变。
- "从输出往回找"五步：把"展开子配方"改为"展开子目标或嵌入已有推导"；深度计算对推导按边界算一层，不按内部节点重算（或明确写"按展开后的实际节点计深度"二选一，并在文中固定）。
- 缺口表：增加 `fulfillment` 列（auto/material/handoff/subgoal）；`missing_capability` 的见证增加"无生产者且无推导边界可嵌入"。
- 修复与停止：把"替换节点/配方"改为"替换子推导或插入候选子图"。

### 6.6 `05-runtime-roles-tools.md`

- 执行从冻结计划开始；每个节点绑定能力版本；执行后**追加一条推导**（边界、节点、判断、快照）。
- 外部交接：AI 提交候选子图；检查通过后成为推导；未通过留在项目。
- 工具表与沙箱不变。

### 6.7 `06-assurance-evidence.md`

- E0–E4 表保留；加一句"等级只在同一 claim_kind 内比较"。
- 增加三轴表：

| 轴 | 问题 | 当前证据 |
|---|---|---|
| verification | 代码/模型是否解对 | 0.205%、收敛检查 |
| validation | 模型是否代表现实 | 无实验数据 |
| uncertainty | 误差界 | 区间/容差，无统计分布 |
| integration | 工具链是否接上 | KiCad→ngspice、ARM 构建 |

- 倒立摆/循迹/Misra1a 的"用途"表：标注各自属于 verification / integration / reproduction，不是 validation。
- 组合规则保留；补一句"模板不是证据；模板只影响搜索"。

### 6.8 `07-interfaces-and-packs.md`

- 端口语义不变（这是全文最好的部分）。
- 删除对"配方"的引用，改为"推导边界"。
- 资源占用：`resource` 字段保留；补一句"资源约束进入推导的 assumptions，复用时按 2.3 检查"。

### 6.9 `08-protocol-api.md`

- 动作表改为七个动词 + mode/projection（3.4 的表）。
- 补 15→7 的映射表（可放在动作表之后）。
- `plan.check` 的首次/续查/补材料/替换子图四段，改为 `check` 的四种 `mode/delta`；`replace_subgraph` 的 payload 用 `candidate`，不用 `recipe`。
- `describe`/`capabilities.list`/`catalog.search` 合并为 `discover` 的三种 mode；`plan.explain`/`verdict.get`/`trace.get`/`artifact.get`/`plan.status` 合并为 `inspect` 的五种 projection。
- 首轮预算：4 KiB/3 卡改为 `default_report_budget`/`max_cards`，注明可配置。
- 错误码保留；补一句"`unknown` 与 `blocked` 都用 0，但 `stop_reason` 必须区分"。

### 6.10 `09-alternatives-decisions.md`

- 决策表每行补"替代方案是什么、为什么不选"。
- 增加四条决策：
  - 复用单位是推导，不是配方；
  - 模板是推导的泛化，发布需实例与反例；
  - 协议是七个动词的最小完备集；
  - 默认值与契约分开。
- "共享步骤、候选和输入输出存于一份具名配方" → "存于推导；模板是泛化视图"。

### 6.11 `10-roadmap.md`

- 阶段 2 改为"推导复用与缺口"；通过条件改为：
  - 存一条 3 节点推导，换边界复用，边界不满足时返回 `interface_mismatch`；
  - 模板发布需 1 条实例 + 1 条反例；
  - 空库返回 gap，不返回 `no_applicable_method`。
- 评测记录："同一配方的改名副本" → "同一推导的改名副本 / 同一模板的实例"。
- 保留真实工具验收；不需要新增实验。

### 6.12 `11-risks-open-questions.md`

- 风险表：把"配方"改为"推导/模板"。
- 新增两条风险：
  - **模板误适用**：模板的 side conditions 不充分，实例化后失败。缓解：发布需实例 + 反例；实例化后强制重检；`derived: true` 标记。
  - **默认值当契约**：4 KiB/10 万/k=60 被下游当硬约束。缓解：集中到 `config/defaults`，文档标注可调。
- "验证资源和优先顺序"：保留；补一句"本文修改是设计层重写，不需要先跑实验"。

### 6.13 `12-appendix-tooling-and-fit.md`

- 0.205% 改为 "solution verification"。
- 补一句"没有实验 validation；真实设备主张需要实验与不确定度"。
- 如果文中出现"配方"，改为"推导/模板"。

---

## 7. 数字与措辞

### 7.1 默认值表（放进 09 或单独的 `config/defaults.md`）

| 参数 | 默认 | 性质 |
|---|---|---|
| `default_report_budget` | 4 KiB | 默认，可配置 |
| `max_cards` | 3 | 默认，可配置 |
| `library_design_load` | 100,000 条 | 设计负载点，非上限 |
| `rrf_k` | 60 | 默认，可调 |
| `max_depth` | 6 或 8 | 默认，按包配置 |
| `max_replans` | 由包声明 | 默认，可配置 |

**硬规则**：这些数字不得出现在 JSON Schema 的 `const`/`maximum` 中；只能出现在文档的"默认值"表与实现配置里。

### 7.2 verification / validation 措辞

- "0.205%" → "数值解与解析解相差 0.205%（solution verification）"。
- "验收" 在指数值比较时 → "验证（verification）"；在指工具链跑通时 → "集成测试（integration test）"；在指实验数据时 → "validation（当前没有）"。
- "两个项目互为留出" → "两个项目族作为留出集；它们共享库、作者与工具，不构成统计独立"。
- "Misra1a 验证跨领域" → "Misra1a 验证统计拟合路径的数值复现；不构成跨领域通用性证明"。

---

## 8. 一致性检查清单

改完后运行以下检查；全部通过才算完成。

```bash
pkg=docs/research/2026-11-23-noema-capability-library-architecture

# 1. 规范性正文不得再出现"配方"作为对象
grep -rn "配方" "$pkg" --include=*.md --include=*.json | \
  grep -v "旧版 recipe 已迁移为 template" | grep -v "本文修改是设计层重写"

# 2. 不得再出现 recipe 作为 kind 或 schema 名
grep -rn '"kind": *"recipe"\|recipe.schema.json\|noema.recipe' "$pkg"

# 3. 不得再出现 slot 节点
grep -rn '节点种类.*slot\|"slot"' "$pkg"

# 4. 动作名只能是七个动词
grep -rn '"action": *"' "$pkg/examples" | \
  grep -vE '"(discover|check|freeze|run|submit|inspect|register)"'

# 5. schema 校验
uv run --script "$pkg/examples/validate_contracts.py"

# 6. 图校验
python3 "$pkg/examples/check_graphs.py"

# 7. 双项目校验
python3 "$pkg/evidence/two_projects/check.py"

# 8. 登记回放
python3 "$pkg/evidence/registration/replay.py"
```

额外人工检查：

- `entry.kind` 只有三个值；
- `template` 的 `status=published` 必须有 `instances`；
- `derivation.id` 与规范化内容摘要一致；
- 所有 examples 的 `$ref` 都能解析；
- 文档中的动作名与 `examples/action_cases.json` 一致；
- 默认值只出现在默认值表与配置，不出现在 schema 的硬约束里。

---

## 9. 不要做的事

1. 不要新增第八个对象种类来"解决"配方问题。
2. 不要把模板塞回 `entry.kind`。
3. 不要保留 `slot` 节点；不要把 gap 做成节点。
4. 不要把 4 KiB / 10 万 / k=60 写成 schema 约束。
5. 不要把 0.205% 写成 validation。
6. 不要删除或改写 `evidence/software/` 的真实实验；只改标签与措辞。
7. 不要重写端口语义（07 的第一节）；它是正确的。
8. 不要在本次修改中引入新实验；验收只用静态检查。

---

## 10. 一句话交付标准

改完后，读者应当能回答：

- 复用的单位是什么？→ **推导**。
- 模板是什么？→ **推导的泛化，必须有实例与反例，永远只产生候选**。
- 外部 AI 提交的局部图是什么？→ **候选子图，检查通过后成为推导**。
- 库里有哪些 kind？→ **capability / content / adapter**；method 单独；package 是分发；goal template 是目标。
- 协议有几个动词？→ **七个**；其余是 mode/projection。
- 哪些数字是契约？→ **没有**；4 KiB、10 万、k=60 都是默认值或负载点。
- 现在的证据到哪一步？→ **verification 与 integration；没有 validation**。
