# 作者通道和检索

Component 声明概念 ID、版本、标题和摘要、带类型的接口、前置和后置条件、效果、来源、许可、语义包依赖、状态以及一种或多种实现。内容摘要由内核计算。组合中的每次调用有自己的 `call_id`；引用固定子组件的 ID、版本、定义摘要和接口摘要，可指定实现 ID。组件可以先在项目上下文试用尚未发布的词汇包。[Component Schema](../../src/kernal/schemas/component.schema.json) · [词汇和端口语义](07-interfaces-and-packs.md)

项目内的本机源码在 project.json 的 steps 或 checks 中声明，由项目执行保存实际使用的摘要。下文说明怎样将实现登记为可由其他项目发现的组件。[工程目录与步骤](../../library/README.md)

## 登记本机代码

1. 用 `submit` 提交源码文件路径、表示类型及输出端口。返回的 `blob_ref` 是源码字节的 SHA-256；`artifact_ref` 是带声明语义的材料引用。
2. 写一个 `status=draft` 的 Component。Python 实现声明 `binding={"type":"python","function":"run"}`，`executor_digest` 填源码的 `blob_ref`。函数签名为 `run(inputs, parameters)`，返回用输出端口名作键的字典。材料按 pinned artifact type 的编码解码为 JSON 值或原始字节。
3. 可用 `discover(mode=terms)` 查词；`plan(mode=validate)` 可单独校验本地词汇 Package、标准来源或 `payload.component`。组件校验会解析并固定需要的语义包、来源、实现字节、固定子引用、端口与组合契约，返回可登记定义。用 `register(mode=package)` 发布词汇包或工程包，用 `register(mode=component)` 发布组件。执行时针对实际输入运行后置条件和目标验收。
4. `plan(mode=component)` 同时接受 Goal 和项目草案，传入 `exploratory=true` 可试跑草案或尚待验收的用途。修改已登记版本的内容时发布新的版本号。同一 ID 和版本的内容冲突会返回 `version_conflict`。撤回版本后，历史快照与运行仍可查看。
5. 要进入普通规划，作者在工程包内固定输入、实现、检查器和参考材料，执行 `register(mode=qualify)`。通过的判断写明每项公开承诺的适用范围。[组件库治理](10-library-governance.md)

组件作者在 [组件库](../../library/README.md) 按实现的维护位置放置源码和固定材料。公开类别由词汇标识声明，工程包用固定引用列出成员。

## 按需查找

`discover(mode=describe)` 返回根分类和最近工作。`discover(mode=terms)` 可按 ID、语言标签、种类和定义检索词汇包中的术语。分类允许有多个父类，显式的 `category` 筛选包含其后代，`category_hints` 用于排序。同一概念的多语言标签合并到一个词卡，同标签的不同概念仍分开。按输出类型、分类或已有材料搜索时，先看能覆盖目标的根组件。FTS5 负责匹配标题、说明和词条别名。卡片给出接口、语义范围、契约检查名、实现类型与子调用摘要；用 `describe` 加 `ref` 可查看完整定义。游标固定快照和查询条件。规划器另行核对端口和契约，得到搜索截断时返回带原因的报告。

版本化定义、输入、源码和运行结果按摘要保存，SQLite 记录版本、包、索引和提交回执。登记失败时回滚可见记录。[检查和执行协议](08-protocol-api.md)
