# Noema 能力库架构

外部 AI 提交目标，Noema 查找适用的能力、资料、转换和派生模板，并按目标及检查条件组合本次执行图。通过检查的具体调用图及绑定记录为 Derivation。Noema 返回已确认的产物、未满足的输入、证据义务、搜索范围和下一步。AI 可续查、补充材料或提交新的候选子图。

本包是六项设计的实施规范。Goal、Capability、Derivation、Method 分别表达目标、叶操作、带依据的组合和搜索规则；Content、Adapter 和 Template 的位置见下表。英文目录的设计负载点与首轮报告预算见[默认值表](09-alternatives-decisions.md#默认值)。首个领域包支持机电软件研发，Misra1a 拟合提供独立统计数值案例。产品目标、Schema、引用关系和逐层验收入口如下。

## 对象与存储位置

| 名称 | 语义 | 存放与检索 |
|---|---|---|
| Goal | 项目目标、产物、验收条件、约束和父目标 | goal 命名空间，不是 capability 搜索结果 |
| Capability | 叶算子，输入边界到输出产物的契约、效果和执行器 | 唯一三种 entry kind 之一，可检索 |
| Content | 有来源、媒体类型、修订和适用条件的资料 | 唯一三种 entry kind 之一，可检索 |
| Adapter | 有方向且经一致性检查的转换 | 唯一三种 entry kind 之一，可检索 |
| Derivation | 带具体条目版本、绑定、假设、判断和快照的已检查调用图 | 账本对象，不直接目录检索；可作为嵌入或泛化来源 |
| Template | 一个或多个 Derivation 的可参数化泛化，带实例、side conditions、反例和证据 | 派生候选投影；必须标记 derived |
| Method | Goal 模式到 subgoals 的搜索规则 | 独立命名空间，只由 method discovery 返回 |

Package 和 Snapshot 分别承担分发与冻结职责。

Candidate 是尚未检查的目标规划子图，不具有持久库身份。检查完成且绑定、判断、快照齐全后才可保存为 Derivation。[对象契约](02-domain-model.md) · [条目 Schema](schemas/entry.schema.json) · [推导 Schema](schemas/derivation.schema.json)

## 由目标开始的例子

一个项目提交控制目标和现有传感器。Noema 按输入输出与检查条件搜索能力，从授权引用核对已有推导，并检索已发布模板。未绑定输入由端口信息产生 Gap。搜索预算不足则返回未完成范围和续查引用。只有在固定 Scope 内检查完相关生产者、适用 Derivation 和 Adapter 后，才能报告无 Capability 供应者。更改 Goal 则创建新目标版本并重检受影响的判断。[端口与领域包](07-interfaces-and-packs.md) · [搜索范围与 Gap](04-planning-gaps-composition.md) · [协议](08-protocol-api.md)

## 实施导航

| 问题 | 规范入口 |
|---|---|
| Goal、Derivation、Template 和执行记录如何区分 | [领域模型](02-domain-model.md) · [复用与组合原理](13-reuse-and-composition-theory.md) · [Schema 与验收条款](14-revision-instructions.md) |
| 英文目录怎样找能力、资料、转换与泛化模板 | [库和检索](03-library-authoring-retrieval.md) · [工具选择](09-alternatives-decisions.md) |
| 输入如何满足，未满足端口如何产生 Gap | [规划与组合](04-planning-gaps-composition.md) · [接口及词表](07-interfaces-and-packs.md) |
| 外部 AI 怎样续查、冻结、执行和报告 | [协议](08-protocol-api.md) · [运行时](05-runtime-roles-tools.md) |
| 判断怎样绑定证据、用途与检查器 | [Assurance](06-assurance-evidence.md) · [Assurance Schema](schemas/assurance.schema.json) |
| 工程工具能做到哪里 | [工具和软件验证](12-appendix-tooling-and-fit.md) · [重放索引](evidence/README.md) |
| 产品接入需通过什么验收 | [实施路线](10-roadmap.md) · [风险和静态验收](11-risks-open-questions.md) |

## 软件证据的适用范围

悬臂梁细网格数值解与解析解的差异为 0.205%，属于 solution verification。KiCad 到 ngspice 以及 ARM 构建提供工具链 integration 证据。Misra1a 支持单数据集上的数值复现。当前没有实验 validation，真实设备结论还需要测量及不确定度。[证据分类](06-assurance-evidence.md)

## 重放静态验收

从仓库根目录运行。Schema 校验脚本用 uv 加载声明的依赖，并用 OpenSSL 核验发布样例的演示签名。

```sh
pkg=docs/research/2026-11-23-noema-capability-library-architecture
uv run --script "$pkg/examples/validate_contracts.py"
python3 "$pkg/examples/check_graphs.py"
python3 "$pkg/evidence/two_projects/check.py"
python3 "$pkg/evidence/registration/replay.py"
```

静态验收包含 Schema 正负样例、本地引用解析、Entry kind 限定、发布 Template 实例门槛、Derivation 内容摘要、协议动词与模式、Gap 推导和调用图结构。后两项可执行脚本只重放现有固定夹具，不增加软件实验，也不代替产品服务验收。Schema 清单为 Goal、Port、Entry、Candidate、Derivation、Template、Method、Package、Protocol、Assurance。
