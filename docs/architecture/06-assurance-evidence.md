# 一次执行究竟证明了什么

参考文件示例的结论是“按这条计划读取固定文件，得到的数值等于 100”。查清它怎样成立，可以从 `inspect` 导出的执行图沿以下关系回看。[示例材料与检查](03-library-authoring-retrieval.md)

| 从哪里开始 | 沿哪条关系找 | 会看到什么 |
| --- | --- | --- |
| 本次 `WorkflowRun` | `n:executesPlan`、`n:usesGraph` | 计划及固定的依赖图。 |
| 本次执行 | `n:event` → `n:state` | 这一步执行哪个状态，事件的序号和动作键。 |
| 动作事件 | `prov:used`、`prov:generated` | 它使用的输入或源文件，以及生成的制品。通过 `n:artifactBinding` 的 `portName` 与 `artifact` 可追到具名端口及字节摘要。 |
| 执行 | `n:judgment` → `n:evidence` | 判定引用的 `CheckEvidence`。其中有检查状态、`outcome`，也可能有主张、检查器和参考来源。 |
| 判定 | `n:accepted`、`n:missingCheck` | 实际是否通过、哪一项必须做却没有通过记录。 |

`Check` 可以核对键值，或调用检查器。检查器返回 `True`、`False`、`None` 分别落为 `pass`、`fail`、`unknown`。后两者使本次运行终止为 `rejected`；必过检查即使因分支没有执行，也会影响最终判定。没有任何检查的流程可以走到终点，协议返回 `accepted: null`。独立调用的子组件也要在该次调用中满足其检查。于是“流程走完”“当前检查认可产物”和“结论适用于另一次实验”有各自的依据。[执行与判定](../../src/kernal/workflow.py) · [跳检和重放测试](../../tests/test_graph_workflow.py)

## 资格用例如何使用独立参考

`assess` 接受固定的 `QualificationCase`。工作区查找唯一的用例定义图、组件修订以及声明的资料与依赖，从本地取回输入、参考材料和检查器。检查涵盖用例声明的端口条件、对象、单位、输入边界及参考来源。符合接口后，用同一运行器执行组件和用例检查，保存评估图、判断和实际执行引用。[资格评估](../../src/kernal/assessment.py) · [评估用例](../../tests/test_graph_assessment.py)

用例可以期望成功，也可以期望在指定阶段以指定原因拒绝错误输入。读取报告时应把 `status`、`positive`、`stage`、`code` 和 `scope` 放在一起。一个负例按预期被拒绝可以使该用例 `passed`，其 `positive` 仍为假。独立参考与被测代码同源、输入与参考共享采集来源、所需测量依据不足等情况，会影响证据资格。发布图上的历史检查也有自己的范围。[评估语义](../../src/kernal/assessment.py)

对实物准确度的主张，要能追到具体测量对象、单位、采集、仪器、校准及不确定度，并与输出的同一坐标比较。设差值绝对值为 d、参考绝对误差界为 u、允许偏差为 t；当 d + u ≤ t，整个误差区间都在容差内；当 d − u > t，整个区间都在界外；与边界交叠时，结论为未知。[测量判据](../../src/kernal/assessment.py) · [原始数值与工程实验](../research/2026-11-23-noema-capability-library-architecture/evidence/software/README.md)

目标可以用 `n:requiresEvidence` 声明复用证据的前提。它固定组件修订、实现、主张、证据种类、评估维度与适用范围。规划器要能找到覆盖所需范围的实际判断，只有用例定义时会记录证据缺口。有范围证书时，仿射区间按已验证边界使用；有限总体抽样还需保留抽样前提和原始结果，条件性结论需由目标显式接受。
