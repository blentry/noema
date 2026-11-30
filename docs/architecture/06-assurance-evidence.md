# 06 Component Claim、Judgment 与 Evidence

Component 定义声明可复用契约。Execution 绑定一次输入、子 Component 版本、realization、参数和输出。Judgment 对这次用途的 Claim 作判断，带 evidence、checker、scope、epoch 和失效条件。

工程包可固定同一组材料、参考值和独立检查器，重跑某个实现的承诺。由一次运行上升为范围结论时，检查器须明确核验该范围。普通工程执行仍会为本次输入输出产生自己的判断。[资格与适用域](10-library-governance.md)

## 判断轴

| axis | 问题 | 证据 |
|---|---|---|
| verification | 算法或数值解是否符合给定模型 | 参考解、反例、误差和收敛记录 |
| validation | 模型是否代表现实对象 | 独立测量、校准和适用域依据 |
| uncertainty | 输入和结果的误差界是多少 | 测量误差、传播、统计假设 |
| integration | 工具和 Component 是否正确交换产物 | 版本、接口报告、执行记录 |

等级只在同一 claim kind、axis 和 evidence kind 内比较。Component 之间组合时，不能继承某次 Execution 的 Judgment。当前用途必须重新绑定输入、子版本、scope 和 Goal。

## 规则

1. 子契约检查通过后，才能推出父 Component 的契约。
2. data realization 只能提供资料证据，不能代替 bound 或 composite 执行。
3. Execution 结果只能产生本次用途 Judgment。
4. 失效、冲突、撤回和 scope 不覆盖都会生成新的待解决义务。
5. verification、integration 和数值复现不构成现实 validation。

当前工程记录包含有限元 solution verification、KiCad 到 ngspice 的 integration、ARM 构建 integration、控制仿真和 Misra1a 数值复现。没有现实设备 validation。
