# 09 技术决策

| 决策 | 选择与依据 | 验证位置 |
|---|---|---|
| 核心边界 | Python 3.12 负责目标、配方、端口、求解器调度、证据和事务。领域包注册词表、检查器、拆解模板和工具绑定。以 Misra1a 拟合验证独立于机电的复用路径。 | [对象](02-domain-model.md) · [软件案例](12-appendix-tooling-and-fit.md) |
| 外部入口 | 同一套处理逻辑用于本地 CLI 与 MCP stdio，采用 JSON Schema 2020-12。短报告提供引用，可对同一次查询补条件及局部图。 | [接口](08-protocol-api.md) |
| 检索 | SQLite 关系索引、FTS5 与多父分类支持本地十万条英文库。命中后按输入输出检查。可选 BGE 英文小模型通过独立评测后启用；用精确内积建立可测基准。 | [检索门槛](03-library-authoring-retrieval.md) |
| 组合 | 有限签名、固定快照、向上游找生产者与向前验证材料。共享步骤、候选和输入输出存于一份具名配方。Python graphlib 做拓扑检查；数值反馈作为求解器内部过程。 | [完备性边界](04-planning-gaps-composition.md) |
| 公共语义 | 内容和声明统一使用本包规范。被测对象、参考系与单位均显式。UCUM 标示单位，领域包核验量种映射。精确有理数与 cvc5 检查有限及线性约束。专门证明任务可连接 Lean 证书检查器。 | [接口及包](07-interfaces-and-packs.md) |
| 存储 | SQLite 单写者事务登记不可变条目与快照，SHA-256 内容仓保存字节，选择沉淀的个人成果可进入下一次检索。产物访问在查询和展开引用时都核验。 | [作者通道](03-library-authoring-retrieval.md) |
| 运行与证据 | 每次工具调用记录输入、版本、退出码、报告与语义断言。判断按对象、条件和用途聚合；冻结模型、步长及误差界后可重放数值结果。 | [运行](05-runtime-roles-tools.md) · [验收](06-assurance-evidence.md) |
| 领域实现 | SciPy 做控制、拟合及数值积分；KiCad CLI 与隔离进程内的 ngspice 共享库做 EDA；CadQuery/OCCT、Gmsh、CalculiX 做 STEP、网格和有限元；ARM GCC 交叉编译固件。 | [工具与记录](12-appendix-tooling-and-fit.md) |

选择了库与算法的任务分别由它们擅长的开源实现承担。MCP 负责传输和发现操作，CWL 为有向工作流和子流程提供设计依据，SSP、FMI 可以作为特定领域包的模型交换格式。领域检查器仍需声明具体适用边界。每个首版目标通过工程软件验收，并保存可重复的输入和失败对照。[MCP](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [CWL](https://www.commonwl.org/v1.2/Workflow.html) · [SSP](https://ssp-standard.org/docs/2.0/) · [FMI](https://fmi-standard.org/docs/3.0.2/)
