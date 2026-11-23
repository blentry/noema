# 09 对象、复用与协议决策

每项决策说明当前选择、替代方案和不选理由。数值默认值可以按部署和评测改变，不属于对象身份或协议不变量。[对象定义](02-domain-model.md) · [接口规范](08-protocol-api.md)

| 决策 | 选择 | 替代方案及不选理由 |
|---|---|---|
| 库对象 | entry.kind 只描述 capability、content、adapter；Goal、Method、Derivation、Template、Package 分别归属适当命名空间或账本。 | 将所有项目概念塞入一张条目枚举，会混淆叶算子、目标、检查结果和发行包，令检索、权限和正确性规则不一致。 |
| 复用单位 | 以有边界、绑定、假设、判断和快照的 Derivation 为可复用子图。 | 单独定义静态工作流格式没有足够的执行判断，无法说明哪些实际结果能迁移到新目标。 |
| 泛化 | Template 是一个或多个 Derivation 的派生参数化视图，每次实例化产生新的 Candidate 并重新检查。 | 让模板直接继承证明或结果会把训练实例的证据套到未验证输入。 |
| 分解规则 | Method 是独立命名空间的规划知识，产生可检查子目标，不参与 capability 结果集。 | 将抽象分解规则包装成叶算子会混淆规划建议和实际能力；把它作为 entry kind 也会扩大核心注册枚举。 |
| 计划图 | 只有 Capability invocation 与 subgoal 节点。未绑定端口直接产生 gap。 | 把尚无生产者的输入做成节点，需要另一套节点语义与展开算法，并掩盖真正缺少的对象。 |
| 对外协议 | 七个 versioned verbs，由 mode 或 projection 细化职责。 | 对每个展示、校验、执行状态或证据字段建新动词会重复错误与权限契约。 |
| 输入语义 | 以 typed port、subject/property、reference frame、effect 与 claim scope 表达；相似词仅排序。 | 以关键词或向量相似度决定相容，会把“同名”当作“同对象、同单位和同用途”。 |
| 负结论 | 闭合范围搜索并保存检查见证后，才可报告当前范围无生产者。 | Top-N、分页或超时失败不能推出完整能力边界。 |
| 状态与证据 | 计划状态、范围状态和 Judgment verdict 分开记录。verification、validation、uncertainty、integration 用不同证据语义。 | 一个总状态或总分抹掉了推导是否存在、实际执行是否完成、模型是否代表现实等差别。 |
| 默认值 | 用配置声明默认报告字节数、卡片数、设计负载、RRF 常数、深度与重规划限制。 | 将起始参数固化成 Schema const/maximum 会无理由限制部署与后续标定。 |
| 存储 | 本地 SQLite 事务、SHA-256 内容仓、不可变快照和追加判断记录。 | 远端图数据库会引入不必要的服务依赖；单个 JSON 文件也难以保持事务、权限、索引和并发查询一致。 |
| 检查器 | cvc5 处理声明的有界整数/有理数与有限片段；其他领域由注册检查器在其适用范围内签发判断。Lean 可按需检查形式义务。 | 任意程序行为不可一般判定。把 solver unknown、仿真和有限测试解释成普遍形式证明越过检查器范围。 |
| 搜索 | SQLite 关系索引与 FTS5 为基线。向量须以独立项目族留出集证实净收益后启用。 | v1 默认向量或独立服务增加内存、构建和调参成本，但没有真实查询召回证据支撑默认依赖。 |

## 发布门槛

- Candidate 是检查请求内容，不可检索、不可入库，也不继承能力或来源判断。
- Derivation 的内容摘要对规范化 JSON 计算 SHA-256。使用和重放时按边界、假设、Judgment 与当前 snapshot 检查。
- 已发布 Template 至少含实例 Derivation 和作者签署。side conditions 必须有适用的检查证明，或者至少三条不同且有效的实例。不得存在未处理的已知反例。
- Template 卡片标明派生来源和适用条件；实例化总是重新创建并检查本次 Candidate。
- Package 保存固定条目摘要与集成检查；goal template 保存可复用目标定义；两者均不可与能力检索池混淆。

## 默认值

以下为配置起点，不是 Schema 合同。

| 配置 | 默认值 | 可变范围 |
|---|---:|---|
| default_report_budget | 4 KiB | CLI/MCP 部署策略 |
| max_cards | 3 | 客户端上下文预算 |
| library_design_load | 100,000 entries | 设计负载点；小型、设计、扩展三档分别为 10,000 / 100,000 / 500,000 条，可调整 |
| rrf_k | 60 | 可由留出集调参 |
| max_depth | 6 nodes | Goal/包/请求预算 |
| max_replans | package policy | 每个领域包设置 |

任何 JSON Schema 不得把这些默认写为 const 或 maximum。搜索预算必须在每份 scope 中返回，以确保同一报告能解释或续查。
