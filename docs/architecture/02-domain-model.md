# 02 Goal、Component、Execution 与 Judgment

## 对象

| 对象 | 定义 | 存放 |
|---|---|---|
| 项目 | 一个工程目录，含 project.json、材料、步骤源码、验收与参考文件。 | `noema.project/2` |
| 项目运行 | 一次项目尝试的持久记录，聚合候选路线、固定依赖、产物、判断与预算。 | `project_ref`、SQLite 和内容库 |
| 采集与派生 | 采集标识关联同次实验的材料，分区描述预先划定的数据集，派生关系指向已用输入。 | `acquisition_id`、`partition`、`derived_from` |
| 动作回执 | 一次外部动作的意图、结果或待补观测。 | 按动作身份持久化 |
| 交付与修订 | 一组选定的调用、产物和固定依赖，以及当前适用的验收声明。 | `delivery_ref`、`revision_ref` |
| Goal | 目标、产物、验收、约束和父目标引用。 | goal 命名空间 |
| Component | 统一的可组合对象，包含 interface、contract、effects、realization 和发布状态。 | `noema.component/3` |
| Method | Goal 模式到子目标的搜索规则。 | methods 命名空间 |
| Package | 固定词汇依赖、组件引用和对应验收。词汇 Package 可独立登记。 | package 命名空间 |
| Snapshot | 某一时刻的 Component 版本、摘要及生命周期集合。 | 库快照 |
| Execution | 一次 Component 调用的实际输入、子调用、输出、资源和状态。 | 追加账本 |
| Judgment | 对某条 Claim 的检查结论，引用 Execution、证据、检查器和范围。 | 追加账本 |
| Gap | 当前 Goal 下尚未满足的输入、接口、保证、预算或环境条件。 | 报告与账本 |

## Component 结构

一个组件有一个概念 ID 和版本。对外接口说明需要什么、产生什么；契约给出前置条件和输出承诺。端口概念按绝对 IRI 引用，组件固定解释其引用所需的词汇包摘要。每个实现使用自己的局部 ID。组合图中的每次调用也有独立的 `call_id`，同一个子组件可以出现多次。[正式 Schema](../../src/kernal/schemas/component.schema.json)

`data` realization 只能提供有类型资料和来源字节。`bound` realization 绑定工具、代码或查询。`composite` realization 固定子 Component 引用、边、参数和局部约束。一个 Component 版本可以有多个 realization。

## 契约推出

composite Component 的父级 interface、contract 和 effects 由子 Component 契约、typed edges、资源规则和系统级约束检查推出。作者声明的根约束必须能被检查器验证。任何不能推出的承诺都保留为 Gap。

## 生命周期

`draft → published → deprecated → withdrawn`。草案能参与当前项目检查。登记后的实现可以被检索。资格记录决定它能否用于当前用途。deprecated Component 可被固定版本引用并显示警告。withdrawn Component 保留历史 Execution 的可读性，禁止新绑定。

## 版本和拆分

概念 ID 表示同一 Component。拆分内部实现时发布新版本，并固定新的子引用和契约摘要。旧 Execution、Judgment 和 Snapshot 继续引用旧版本。子 Component 失效时，父版本保持可读，但不能发布或执行新的调用。
