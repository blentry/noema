# 13 Component 组合与复用原理

## 一个对象覆盖三种实现

Component 是对外可检索和可组合的统一对象。`data` 提供有类型资料，`bound` 绑定代码或工具，`composite` 引用子 Component。它们共享 interface、contract、effects、provenance 和生命周期。

## 组合契约

composite Component 的父契约由子契约、typed edges、资源规则和系统级义务推出。父 Component 不能声明超出子 Component 可推出范围的输出、保证或效果。一个 Component 版本允许多个 realization，规划器根据 Goal 和环境选择实现。

## 组合与拆分

Component 的 children 使用固定版本与摘要。子 Component 的内部变化不会悄悄改变父 Component。父概念保持同一 ID，拆分后的内部结构发布新版本。父版本的 Execution 和 Judgment 继续引用原版本。

## 使用结果

Component 定义表达潜在能力。Execution 记录一次递归调用，包含每层 Component、版本、realization、输入、输出和资源。Judgment 记录该次用途的 Claim、Evidence、Checker 和 Scope。换对象、工况、参数、子版本或根 Goal 时产生新的 Judgment。

## 检索与展开

检索使用目标产物、分类、输入材料和词语命中排序。规划器按端口、契约和可用输入核对能否组合。根 Component 卡片默认折叠 children。AI 可在发现覆盖不足、需要局部替换或用户请求时展开子 Component。叶 Component 仍可直接通过输出和端口搜索。
