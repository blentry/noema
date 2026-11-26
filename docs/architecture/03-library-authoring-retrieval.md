# 作者通道和检索

Component 声明概念 ID、版本、标题和摘要、带类型的接口、前置和后置条件、效果、来源、许可、状态以及一种或多种实现。内容摘要由内核计算。组合中的每次调用有自己的 `call_id`；引用固定子组件的 ID、版本、定义摘要和接口摘要，可指定实现 ID。[Component Schema](../../src/kernal/schemas/component.schema.json)

## 登记本机代码

1. 用 `submit` 提交源码文件路径、媒体类型及输出端口。返回的 `blob_ref` 是源码字节的 SHA-256；`artifact_ref` 是含类型的材料引用。
2. 写一个 `status=draft` 的 Component。Python 实现声明 `binding={"type":"python","function":"run"}`，`executor_digest` 填源码的 `blob_ref`。函数签名为 `run(inputs, parameters)`，返回用输出端口名作键的字典。JSON 材料作为 Python 值传入，其他材料以字节传入。
3. 将草案交给 `check(mode=validate)` 的 `payload.component`。内核核对来源、实现字节、固定子引用、端口与组合契约，返回带本次发布检查引用的定义。用 `register(mode=component)` 登记这份定义。执行时针对实际输入运行后置条件和目标验收。
4. `check(mode=plan)` 同时接受 Goal 和项目草案，可先检查并运行一项新用途。修改已登记版本的内容时发布新的版本号。同一 ID 和版本的内容冲突会返回 `version_conflict`。撤回版本后，历史快照与运行仍可查看。

## 按需查找

`discover(mode=describe)` 返回根分类和最近工作。按输出类型、分类或已有材料搜索时，先看能覆盖目标的根组件。FTS5 负责匹配标题和说明中的词。卡片给出接口、契约检查名、实现类型与子调用摘要；用 `describe` 加 `ref` 可查看完整定义。游标固定快照和查询条件。规划器另行核对端口和契约，得到搜索截断时返回带原因的报告。

版本化定义、输入、源码和运行结果按摘要保存，SQLite 记录版本、包、索引和提交回执。登记失败时回滚可见记录。[检查和执行协议](08-protocol-api.md)
