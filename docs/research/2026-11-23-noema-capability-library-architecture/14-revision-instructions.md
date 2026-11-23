# 14 对象、Schema 与静态验收规范

原始交接文件已逐字冻结在 Git 提交 `dd71491`，可用 `git show dd71491:docs/research/2026-11-23-noema-capability-library-architecture/14-revision-instructions.md` 读取。第 13 章原稿也保存在同一提交。

本章给出架构包的当前数据契约和完成标准。实现以本章与各领域契约为准。对象边界、协议动作、默认值及证据范围在对应章节有完整定义。

## 当前对象与存放位置

| 对象 | 身份和位置 |
|---|---|
| Goal | 目标空间；记录 target、outputs、acceptance、constraints 和 parent_goal_ref。 |
| Capability | noema.entry/2，Entry kind capability。 |
| Content | noema.entry/2，Entry kind content。 |
| Adapter | noema.entry/2，Entry kind adapter。 |
| Derivation | noema.derivation/1，内容寻址账本记录。 |
| Template | noema.template/1，由 Derivation 泛化出的候选视图。 |
| Method | noema.method/1，独立方法命名空间。 |

Package 和 Snapshot 是分发与冻结单位。目标模板保存在 goal 命名空间。

模板实例化与候选规划均需重新检查。候选检查通过前不能作为 Derivation 发布。

## 静态契约检查

仓库维护下列 JSON Schema 和英语正负样例：

- Goal、Port、Entry、Candidate、Derivation、Template、Method、Package、Protocol、Assurance。
- Entry kind 只有 capability、content、adapter。
- Derivation 内容摘要由不含 id 的规范 JSON 计算，id 必须等于所得 SHA-256。
- Template 状态为 published 时须至少有一条实例；side conditions 须有证明或至少三条不同实例；须有作者签署且没有未处置的已知反例。
- 引用必须在本地 Schema Registry 中解析，示例必须通过目标 Schema；专用验证脚本校验跨字段内容寻址及 Template 发布约束。
- 候选调用图仅由 capability 与 subgoal 节点组成。未绑定端口逐项派生 Gap。依赖环拒绝，除非使用声明了终止条件和上限的迭代构造或封装在有界软件能力内。
- 七个对外动词及其 mode/projection 的所有样例遵循同一 protocol schema。首轮报告预算和卡片数是默认设置，不是 Schema 最大值。

## 必须保留的协议语义

每个搜索报告固定目标与快照，scope 记录可检查的范围和 stop_reason。只有 scope 内搜索完整且耗尽，才能对该范围发 missing_capability。目标变更产生新版本。错误码、request_key、报告引用、搜索续查、权限及分布式不可重复的事实必须在应用层检查。

首轮报告字节预算、卡片数、库设计负载点和 RRF 参数统一见[默认值表](09-alternatives-decisions.md#默认值)。部署配置可以覆盖这些值。

## 静态验收命令

从仓库根目录运行：

```sh
pkg=docs/research/2026-11-23-noema-capability-library-architecture
uv run --script "$pkg/examples/validate_contracts.py"
python3 "$pkg/examples/check_graphs.py"
python3 "$pkg/evidence/two_projects/check.py"
python3 "$pkg/evidence/registration/replay.py"
```

再执行一致性搜索，检查产品规范和样例中无被移除的对象、kind、节点和协议动作；检查 Entry kind 正好三种；检查中文引用完整和所有相对 Markdown 链接可解析；搜索默认数字是否出现在 Schema 的 maximum/const 约束。静态验收证明的只是 Schema、引用、固定夹具和一致性，不证明完整服务运行质量。

## 实施工件与负对照

| 要交接的约定 | 机器可读的参照 |
|---|---|
| 原生条目由 kind 分派 payload，信封版本为 2 | [Entry Schema](schemas/entry.schema.json) |
| 推导含边界、快照、Goal 引用、绑定节点、数据边、假设与判断；对移除 id 的内容取 RFC 8785 UTF-8 字节的 SHA-256 | [三节点推导](examples/derivation/lqr.derivation.json) · [摘要不符](examples/derivation/id-mismatch.invalid.json) |
| Template 包含参数域、side conditions、实例替换、反例、证据和作者签署；实例化只生成候选 | [布局模板](examples/template/pcb-layout.template.json) · [缺实例的拒绝样例](examples/template/published-no-instance.invalid.json) |
| 分解规则只影响搜索；目标模板保存在目标空间，Package 固定分发内容 | [方法](schemas/method.schema.json) · [目标模板](examples/goal_template/tracking.valid.json) · [分发包](schemas/package.schema.json) |
| 计划节点为 capability 或 subgoal；边表示数据依赖。未绑定输入逐个派生缺口，保留履行方式；逻辑反馈由有界迭代或能力内部处理 | [局部候选图](examples/candidate/feedback.valid.json) · [图校验](examples/check_graphs.py) |
| 保持幂等键、报告引用、范围和停止原因；目标改版显式引用父目标，运行结果只返回执行引用 | [十五项接口映射](08-protocol-api.md) · [协议样例](examples/action_cases.json) |

验收同时覆盖正例与拒绝样例。对发布门槛，违反适用条件的测试输入应当被拒绝；如果在声明域内出现真实反例，模板不能发布。工程软件的原始输入与输出作为已有记录引用。本轮检查仅解析这些记录与局部夹具。
