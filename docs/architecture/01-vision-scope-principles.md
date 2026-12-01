# 01 产品边界与原则

工程入口接受含 `project.json` 的目录。项目声明交付物、原始材料、候选步骤、参数与约束、逐项检查和预算。Component 层也可接受一份结构化 Goal 来规划单次组合。它从 Component 库中查找、组合和执行可机器完成的部分，并把不可自动完成的步骤交给外部 AI 或用户。

## 参与者

| 角色 | 职责 |
|---|---|
| 用户与外部 AI | 确定对象、验收条件、预算、材料和硬约束，提交 Component 草案或外部交付物。 |
| Noema | 检索 Component、检查端口和契约、组合子 Component、执行本机软件步骤、保存 Execution 和 Judgment。 |
| 作者 | 定义词表、Component 契约、实现、组合约束和发布规则。 |
| 检查器 | 按声明范围检查结构、数值、工具链、证据和适用条件。 |

## Component 原则

1. **一个库对象。** 资料、直接执行实现和组合实现都属于 Component。`realization` 区分 `data`、`bound` 和 `composite`。
2. **契约在顶层。** 每个 Component 都有 interface、contract、effects、provenance、license 和生命周期。realization 提供实现细节。
3. **组合可递归。** composite Component 固定引用子 Component 的版本与摘要，使用 typed edges 连接端口。普通数据图必须是 DAG。
4. **结果按使用记录。** Component 声明可复用能力。Execution 保存一次调用，Judgment 保存该次用途的检查结论、证据和范围。
5. **默认根对象。** 按产物、类别和可用材料发现组件，结合 Goal 的约束和验收条件决定如何复用。首屏显示 Component 卡片和折叠的 children 摘要，按需展开。
6. **范围必须诚实。** 完整性、unknown、interface_mismatch 和 guarantee_shortfall 都带 scope、见证和下一步。

## 首版边界

- 单人本地工作区，安装后可离线使用。
- 首个领域包覆盖机电软件研发。工具实验只支持声明的 solution verification、integration 和数值复现范围。
- 真实设备主张需要单独的 validation、测量和不确定度证据。
- Component 草案可保存在项目上下文。只有固定子引用、接口、契约、许可和发布判断齐全的版本进入可检索库。
