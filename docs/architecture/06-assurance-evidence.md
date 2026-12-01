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

现实验证的参考材料用 `measurement_ref`、`uncertainty_ref`、`output_port`、`output_pointer` 与 `absolute_tolerance` 对准模型的一个输出坐标。测量对象的 `kind` 为 `measurement`，并给出 subject、unit、instrument、acquisition_id、method、material_ref 和原始 JSON 的 pointer。绝对误差界的 `kind` 为 `absolute_error_bound`，引用同一个 measurement_ref，给出同一单位的 bound、calibration_ref。校准记录的 kind 为 calibration，给出 unit、instrument、basis_ref。运行和验收保留原始材料、方法与适用范围。若模型与读数差的绝对值为 d、参考硬误差界为 u、容差为 t，d+u≤t 才能通过，d−u>t 才能确认为越界。误差区间与阈值相交时结论为未知。数据是否确实由记录的仪器采得，仍依赖采集过程。

## 用途判断与前提

工程验收项固定检查器、参数和判断轴，可进一步要求证据种类和等级。相同检查器可以用于多项义务。普通组件执行逐项匹配本次输入的资格并记录引用。在探索执行中，数值检查本身能给出计算验证，扩大到其他证据轴需要独立依据。资格用例将运行观测、参考结果、适用域和必要前提记录为可引用的判断。项目使用这些资格时保留实际依据和前提。

绝对温度、温差、量种、性质、测量对象与参考系由测量和输出坐标共同确定。有效反例与另一个判据的失败一起保留。误差区间跨越容差边缘时，测量结果为未知。

项目可以在每项检查上声明 `accept_conditional: true`。这样项目允许带着列明的前提交付，例如“成功抽样的五件产品按事先均匀无放回方案选取”。默认需要得到确定支持。资格证书上的抽样前提随引用进入项目，`inspect(projection=verdict)` 返回每条运行判断的轴、前提与依据引用。

最终检验使用 `holdouts` 中具名的采集，每项写下 `file`、`acquisition_id` 和可选的 `partition`。输入材料同样可以声明采集、分区和 `derived_from`，后者引用本项目的输入材料名。计算所用的原始数据、自其派生的材料、供选路使用的参考资料和实际已用过的样本都参与独立性检查。默认的 `new_acquisition` 要求独立采集。已预先固定、满足抽样假设的同次采集分区可用 `independence: declared_partition` 声明，交付会列出抽样和分区前提。采集信息缺失时也会列明待证前提。
