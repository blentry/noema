---
status: accepted
date: 2026-11-10
---

# ADR-0005：本地研究核心与 MMT 运行时

目标以 Python 3.12 本地研究核心提供结构化 CLI，以 SQLite 与内容快照保存研究状态和实际依据，以本地文件管理可编辑知识。MMT v27.0.0 在每次推进启动的新 JVM Worker 中提供公共结构和指定判断能力；Worker 仅加载本次显式提供的 source/query closure，通过 JSON-RPC 2.0 over stdio 协作。

选择基于专业方法生态、本地研究持久化责任及 MMT 官方 Java／Scala 装配事实。目录和运行缓存可重建；研究结果由核心完整保存，知识创作直接在本地进行。进程或求解失败不构成科学否定。

首批 LF meta-theory 采用 MathHub `MMT/urtheories` 中 `lf.mmt` 的固定 commit；该 archive 未声明与 MMT v27 兼容。cvc5 1.4.2、SymPy 1.14.0 只在阶段二声明的受限能力内参与方法判断。旧 SQLite v2 数据与已生成研究报告保留为只读文件，不自动导入新研究记录。

此决定固定目标依赖及调用契约，不表示本项目已有 Worker、已完成联调或验证 archive 兼容。首批语义和协议依据见[阶段二研究](../../research/stage2-semantic-foundation-evidence.md)，协议及保存边界见[Interface 契约](../interfaces/stage2-contract.md)。
