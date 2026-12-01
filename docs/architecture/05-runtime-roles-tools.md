# 05 Component 运行、交接与恢复

## 工程目录和项目状态

`run` 固定项目修订、组件库、源文件和材料。规划器给每个调用分配实例名，按参数、输入对象与成本比较路线。先比较纯计算候选，再选择有外部效果的交付。寻找最低成本时，任何成本达到已有合格交付成本的路线均可剪枝。一份实现可同时处理多个探头。SQLite 分条保存候选、调用结果、动作与尝试，产物字节按内容摘要保存。`inspect(projection=project)` 给出当前修订的交付和逐次尝试摘要。每条尝试的 `revision_ref` 标明当时的验收依据，`delivery_ref` 可用于查看原始产物及依赖。

开发检查可比较候选。选定路线、输入、参数和产物后，最终检查才领取留出样本。样本和本次选择之间的关系先持久化，再交给检查器。不同选择需要新的独立样本。验收条件使用 `accept_conditional` 明确允许附条件交付。

`expansions` 限制搜索和计算次数，`trials` 限制候选尝试数，`wall_ms` 控制还可启动多少工作。已经开始的步骤做完后保存结果。`timing` 报告累计执行时间、获准预算和超出量。工程需要按时交付时，在清单里声明 `deadline_ms`，报告会按从运行建立到交付的实际经过时间核对时限。可以用 `resume` 追加预算。

含外部动作的项目会先选定一条路线，再记录动作意图。项目可通过 `effect_trials` 声明容许产生外部效果的候选路线数，默认值为 1。一次路线可包含多个独立的既定动作。动作返回的回执与后置检查分别保留。重启时先核对回执，结果不明的幂等动作可用原动作键重试。对其他结果不明的动作，`resume` 接受 `observed_action`，其 `outputs` 按原端口名称提供已经存入工作区的文件摘要。JSON 和二进制材料均按原端口的编码核验。

`submit` 可为已有交付补交或修订判据，更正后进入 `ready`，`resume` 用原产物复验。验收修订固定清单、判据实现和求证规则。依赖组件资格的工程还固定当前证据版本。证据版本变化时，待办列出需要重新判断的交付。项目显示当前修订的判断，先前判断留在各自尝试里。可以用 `discover(mode=waiting)` 找回待补件、待恢复及已补件的项目。提交的声明会写回项目目录，相对源码路径以该目录为准。[项目协议](08-protocol-api.md)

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
