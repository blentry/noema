# 05 Component 运行、交接与恢复

## 工程目录和项目状态

`run` 固定本次读到的源码、材料和参考。每次路线尝试记录参数、连接、固定依赖、逐项判断、产物及注册组件的执行引用。纯计算可以按固定的实现、参数、材料和依赖复用。项目的三个预算分别限制搜索与执行记账、可尝试路线数和用时。在 `inspect(projection=project)` 检查剩余预算，可通过 `resume` 为同一项目追加预算。

`discover(mode=waiting)` 可在重启后找回待处理项目。一项外部写操作已启动但未能确认结果时，检查它的动作键。实现声明幂等时可以按同一动作键恢复；已有观测结果时，`resume` 可以携带这些产物的摘要供核对。提交的步骤或检查还会写回原项目目录的 project.json，下一次开始同一工程时即可使用。补充步骤的源码路径相对原工程目录。[项目协议](08-protocol-api.md)

## 组件调用

执行从冻结的 Goal、Snapshot 和 Component 调用开始。一个 Component 可直接运行。composite realization 展开其固定 children，并递归记录每层调用。

## Execution trace

每个 Execution 节点记录 Component ID、version、digest、realization kind、输入摘要、参数、子调用、输出、检查器、资源和状态。根调用和子调用都可通过 `inspect(projection=trace)` 查询。Component 定义不保存最近一次结果。

## 生命周期

预检检查 Component 版本、children、端口、contract、输入和预算。调用直接使用本机环境。检查器解析输出并产生 Judgment。提交时先持久化字节，再写入 SQLite 事务。恢复时已提交节点按输入摘要和版本核对后复用。

## 外部交接

交接项是一个 Component 输入或 subgoal。外部 AI 提交 Component 草案或产物，必须带输入格式、输出端口和验收条件。检查通过后才能进入当前 Execution。失败候选留在项目上下文，返回反例和 Gap。

## 子引用失效

Component 的 child withdrawn、版本缺失或 contract 不再兼容时，父调用暂停并报告 environment、interface_mismatch 或 guarantee_shortfall。父定义和旧 Execution 保留可读性。修复必须生成新 Component 版本。

软件结果记录实现版本、输入摘要和计算参数。许可证分别记录工具、模型、资料和输出的范围。[工具验证](12-appendix-tooling-and-fit.md)
