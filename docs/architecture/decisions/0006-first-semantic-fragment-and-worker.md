---
status: accepted
date: 2026-11-10
---

# ADR-0006：首批整数语义片段与隔离 Worker

首批 MMT 对象理论以 canonical `urtheories?LF` 为 meta-theory，分为 `QF_Syntax` 和导入它的 `Ints_Core`。Bool 与 Int 采用 SMT-LIB Core/Ints 的标准模型语义；自动函数性质判断限 QF-LIA。方法能力分别限定为 MMT LF 结构／指定判断、cvc5 QF-LIA 与受限函数合成，以及 SymPy 单变量线性整数方程。

核心语义与作者知识分别用标准本地 MMT Archive 组织。MMT v27.0.0 通过每次研究推进启动的新本地 JVM Worker 提供服务。Worker 仅接收显式 source/query closure，以 JSON-RPC 2.0 over stdio 提供 load、parse、结构检查、指定 LF 类型／等式判断、白名单 QMT 查询和受限 QF-LIA 翻译。Python 研究核心保存请求、实际输入字节、方法结果、条件和依据；求解器结果不冒称 MMT proof。

这一边界把 MMT 共享结构、对象逻辑语义、可判定方法片段和项目研究状态分别处理。源文件变化、结构检查成功或运行过程成功都不会自行建立科学支持。单人本地约束下只保存单项研究所需内容闭包，不建设发布或复杂版本治理。

MMT v27.0.0 与 `urtheories` 固定 commit 的运行兼容、闭包隔离和具体理论加载仍须由阶段三实现核实；这不改变此处依据标准与理论分析确定的设计。依据、字段和验收契约见[阶段二研究记录](../../research/stage2-semantic-foundation-evidence.md)与[Interface 契约](../interfaces/stage2-contract.md)。
