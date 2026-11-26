# 05 Component 运行、交接与恢复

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
