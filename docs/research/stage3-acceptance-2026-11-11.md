# 阶段三 MMT 原生研究：执行记录

日期：2026-11-11（Asia/Shanghai）。本记录区分真实工具执行和故障注入，不作为架构选型排名。

## 真实运行

Python 3.12.3、Java 17、MMT v27.0.0、Scala 2.13.4、sbt 1.9.3、cvc5 1.4.2、SymPy 1.14.0。运行中使用的精确 Java patch、Worker 摘要与适配器源码随每项研究保存；环境重启后 Java patch 从 17.0.20.1 变为 17.0.21.0.3。

`kernal setup --offline` 使用固定缓存完成 Worker 编译、canonical LF 闭包加载、核心理论检查和负大整数类型判断。闭包为固定提交的 `meta.mmt`、`module-expressions.mmt`、`lf.mmt` 及上游 manifest。上游 manifest 的 group dependency 不等于本次 query 的理论依赖；当前 LF 运行路径不加载整个 sTeX/MathHub。缺少语义 URI 由 MMT 报告，Backend 禁止隐式补载。

脚本为 [run_stage3_acceptance.py](../../scripts/run_stage3_acceptance.py)，每次必须指定新目录。报告保存输入、CLI 请求结果、StudyRecord、候选、inspect 回读及运行依赖。最终报告目录见根 README。

| 路径 | 实际行为 |
|---|---|
| MMT clamp 构造 | cvc5 SyGuS 构造纯整数函数；MMT Lambda 与最终 Python AST 往返；非空域 sat，最终源码反例查询 unsat |
| MMT 单变量方程 | 求解 h+3=10 得到唯一整数 7，并作精确回代 |
| MMT 参数组织 | 四次推进：生成函数/方程子问题及 continuation、检查函数、求解方程、回接评价；源前提与最终产物分别检查 |
| MMT 条件恒等函数 | 初始保留两个条件；分两批请求补证，最终支持同一候选身份/源码，不创建替代候选 |

## 阶段二场景的实现检查

| 场景 | 验证入口 |
|---|---|
| 1、2：canonical LF、缺依赖、解析/结构失败 | `tests/test_mmt_worker.py`：真实 Worker、坏 MMT 源、未知 URI、外部路径 |
| 3：指定 LF 判断、部分解和未知 | `test_judgment_does_not_turn_search_failure_into_no`；v27 无法区分不成立与搜索失败的情形返回 unknown；保留 solver errors、remaining constraints |
| 4：sat/unsat/unknown | 原生方法真实反例/支持；unknown 经注入验证，未伪称正例产生 unknown |
| 5：空域与源码对应 | `test_empty_domain_and_unconfirmed_interpretation_remain_open`、`test_python_tampering_does_not_inherit_mmt_support` |
| 6、14：线性整数方程状态 | 空集/全整数集真实求解；超时/错误候选/未完成集合通过注入检查；非线性拒绝 |
| 7：相同 URI、不同内容、新 Worker | `test_frozen_source_survives_author_edit_and_same_uri_changes_input`，每次推进新 JVM |
| 8：进程/协议/保存失败 | `tests/test_worker_transport.py`、终止真实 Worker、原生事务回滚测试 |
| 9：旧数据库拒绝 | `test_schema_v2_archive_is_rejected_before_material_cleanup`；CLI acceptance 比较已有数据库 SHA-256 |
| 10：大整数/负数/绑定/身份 | `test_signed_large_literals_and_alpha_equivalence`、同名不同 URI 拒绝 |
| 11：QF-LIA 边界 | `test_fragment_support_is_bounded_and_typed`；非常数乘法与未知操作拒绝 |
| 12：目标义务 | 模糊目标、额外限制、不同输入域、独立证明要求不能由方法完成状态自动回答 |
| 13：命名定义、Python 往返 | 命名函数经 MMT 替换展开，α 核对基于原定义；拒绝 Python 未解析调用、赋值、浮点 |

## 实现边界

源码和方法结果保存完整输入范围，不宣称独立证明器验证。结构检查和 LF 类型/等式判断不证明对象算术性质；算术支持来自受限 solver 方法。没有通用自然语言操作化、跨研究自动发现或跨基础自动映射。

首批原生目标操作化处理显式 formal_target/formal_domain 的精确对应；没有这些依据时保存候选和 unknown 义务。Archive 的源文件列表是阶段三的显式 query 输入，系统核对实际读入字节和缺依赖，不自动发现作者未提供的依赖。已有源内容支持自动展开定义；目录检索仅返回候选，不建立判断。

源快照以完整原始字节的 Base64 和 SHA-256 随 SQLite 记录保存；临时目录销毁后仍可恢复。新 CLI 仅装配原生方法。旧 Python 原型模块继续承担内部状态与方法回归，旧 JSON 数学输入不再是公开 CLI 契约。旧 v2 数据只读归档，不迁移。


完整回归：175 项通过。自动化故障注入用于校验失败处理，实际 CLI 正例调用 MMT、cvc5 和 SymPy。wheel 已成功构建，并包含三个 Scala 源文件、build.sbt、固定 sbt 配置及核心 MMT Archive。
