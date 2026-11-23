# 03 能力库、成果入库与检索

外部 AI 提交目标后，Noema 在当前权限允许的库快照内搜索能力、资料、转换及派生模板，按可访问的引用检查推导能否嵌入。作者说明能力的输入、输出、契约、效果和适用域。检索用于发现候选，连接检查与判断状态决定能否使用。[对外协议](08-protocol-api.md) · [规划和复用](04-planning-gaps-composition.md)

## 条目种类和内容身份

所有 entry 使用统一信封，entry.kind 仅为 capability、content、adapter。Goal、Method、Derivation、Template 和 Package 使用各自的语义命名空间，不参与 entry.kind 枚举。Template 是推导的派生视图。schema 与 payload 的机器契约见 [entry.schema.json](schemas/entry.schema.json)。

| kind | 可复用对象 |
|---|---|
| capability | 叶算子。输入输出端口、契约、绑定、效果、确定性、检查器及验收证据。 |
| content | 数据集、工程文件、器件资料、模型、来源修订、有效域、媒体类型和摘要。 |
| adapter | 有方向的端口转换、转换实现、适用条件与一致性测试。 |

检索卡片从条目与判断生成，不手工维护成第二份真值。能力与资料可以有描述、已审核同义词、领域分类、输入/输出签名、适用限制、许可证、分发规则、实例与引用。用户看见的相似性不能代替结构匹配。

entry ID 是概念身份，version 表示发行，digest 标识规范化内容。数值和单位使用规范表示。快照固定可见条目的版本、摘要、包与检索策略。相同 ID、version 若对应不同内容，注册返回版本冲突。新快照不改写旧报告。

Package 固定一组条目摘要和集成检查，领域词表、规划方法及检查器随包版本安装。目标可在 goal 命名空间保存为 Goal，或用 noema.goal.template/1 包装可复用的目标声明。它只供目标命名空间按标识读取，并在使用时生成独立的 Goal。[目标模板示例](examples/goal_template/tracking.valid.json)

Method 单独索引，只在 discover 的 methods 模式返回，不混入能力卡片列表。[Method Schema](schemas/method.schema.json) · [Package Schema](schemas/package.schema.json)

## 推导和模板的形成

项目产物、库条目、Derivation 和新用途 Judgment 分开保存。单次电路板文件可以登记为 Content。一个通过检查的布局候选子图产生可引用的 Derivation；作者可以从一个或多个实例推导出 Template。模板提供可能的参数化做法，不是可执行能力，也不直接给新用途提供判断。

发布模板时需能追溯其实例推导、参数替换、side conditions 和检查证据。发布门槛见 [Template Schema](schemas/template.schema.json)。模板发布时至少有一条实例 Derivation，且每项适用条件有检查器证明，或有至少三条不同的有效实例；counterexamples 列表中不可留未处理反例，并须有作者签署。每次实例化都要绑定当前输入、能力版本和验收，并创建本次推导；不继承模板、来源推导或旧项目的保证。

注册流程先将不可变原始字节写入内容仓并持久化，再由 SQLite 单事务写入条目、来源、依赖、许可、判断引用、发布范围、快照事件和幂等响应。相同 request_key 与请求体重试返回同一响应，异体冲突；相同 ID/version 的不同内容报冲突。只有新快照中的新用途检查通过，才记录该用途缺口的关闭。[登记实验](evidence/registration/README.md)

可见范围是 project、personal、curated。项目成果经过用户选择沉淀到个人库后，下一次授权项目可以发现。策展发布需作者签名审核。检索命中表示允许考虑为候选，不代表有读取字节的权限；每次获取原件和绑定都重新核对权限、许可证及用途条件。

## 检索通道

SQLite 保存可重建的关系索引和 FTS5 英文词法索引。分类采用多父层级，本地 id 加名称与审核别名。能力输出类型和输入依赖保存在结构化索引。方法命名空间支持按 goal pattern 单独 discover。分类建议与非权威排序信号不能排除跨类检索。

默认按结构约束后进行英文词法搜索。可选向量使用固定模型快照，单独保存模型、tokenizer、预处理及库快照摘要。通道排名以 Reciprocal Rank Fusion 汇总，参数 rrf_k 取自部署配置。任何检索通道只安排下一批候选；有限的绑定与缺口判定通过独立规划器。

按默认值表中的小型、设计及扩展三档负载，记录建索引、增量更新、冷/热查询、内存和端到端召回。可选向量须在预先分隔的项目族留出集上将 recall@10 较词法与结构基线提高至少 10 个百分点，同时假缺口保持为零，才启用。真实任务质量由路线图评测定义。[检索基准](evidence/search-baseline.json) · [SQLite FTS5](https://www.sqlite.org/fts5.html) · [英文模型快照](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)

## 报告和搜索预算

展示预算和搜索预算分别配置。首轮投影显示可复用步骤和下一步，超出展示预算的内容通过报告引用展开。[参数默认值](09-alternatives-decisions.md#默认值)
