# 阶段三实现依据与运行核查

核查日期：2026-11-11（Asia/Shanghai）。本文将上游事实、项目推论和实际运行证据分开记录。静态源码与规范说明机制及其边界；只有阶段三的本地联调和执行记录才说明本项目组合实际可运行。

## 1. 证据与方向决策

| 设计决策 | 一手依据 | 项目推论与限制 |
|---|---|---|
| 以固定发行物运行 MMT | [MMT v27.0.0 release](https://github.com/UniFormal/MMT/releases/tag/v27.0.0)，固定 tag commit `fca5d7e12db5b4e9d6329590f9d25380017981d8`；发行资产 `mmt.jar` SHA-256 `e481c037e5785f3e6da4fa3110b683a98aced3ea9a0a7499f374a7d194565c3d`。 | setup 仅从官方 release 获取该资产并校验摘要；校验失败不进入运行缓存。摘要和来源身份不证明本地 JVM 与扩展联调成功。 |
| 固定构建工具链 | MMT v27 [build.sbt](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/build.sbt) 使用 Scala 2.13.4，[build.properties](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/project/build.properties) 固定 sbt 1.9.3。 | 项目 Worker 按该 Scala 版本编译，并在本地仅依赖固定发行 JAR；不重建完整 MMT。项目构建与 MMT 的二进制兼容仍需编译和运行检查。 |
| MMT 是 Worker 内的共享结构运行时 | [MMT Controller v27 源码](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/frontend/Controller.scala)显示 Controller 独立拥有 Memory、Backend、ExtensionManager、Parser、StructureChecker 和查询器；`globalLookup` 会通过 Backend 动态读取缺失 URI。 | 每次 `advance` 使用新 Worker/Controller 有隔离作用；仍须限定可见 Archive roots 并核对实际加载 Archive。仅新建进程不足以证明闭包受限。 |
| 使用本地标准 MMT Archive | [MMT Archive 规范](https://uniformal.github.io/doc/archives/)定义 `source/`、`META-INF/MANIFEST.MF` 与可重建索引；[URI 文档](https://uniformal.github.io/doc/language/uris.html)区分逻辑 URI 和物理定位。 | 核心 Archive 随项目，作者知识 Archive 位于本地数据区；研究只保存实际采用的源文件和 manifest。标准布局不替代依赖闭包检查。 |
| 固定 canonical LF 来源 | [固定 `urtheories` `lf.mmt`](https://gl.mathhub.info/MMT/urtheories/-/blob/547cbaf1c82ebb9da19ae682c07da00857850ce5/source/lf.mmt)，SHA-256 `ec9a1e8c9d62ae4e542eb330bf6d7ef8d389379842ebfb7af890fca231ccd51d`；对应上游 manifest SHA-256 `0c90b8b364b164b7bb3830b55db005947f590762f416e4fceb80fc418b2c91f9`。 | manifest 声明 `MMT/meta-inf,sTeX/meta-inf`。Worker 必须根据实际 MMT load/check 结果判断本 query 所需闭包；缺少实际依赖应报告，不能按打印名称或文本扫描推断闭包完整。该固定 `urtheories` commit 没有 v27 兼容声明。 |
| 使用 MMT 扩展而不向 Python 暴露 JVM 对象 | [v27 ExtensionManager 源码](https://github.com/UniFormal/MMT/blob/fca5d7e12db5b4e9d6329590f9d25380017981d8/src/mmt-api/src/main/info/kwarc/mmt/api/frontend/ExtensionManager.scala)按类名实例化实现 `Extension` 的扩展，要求无参构造器；[JSON-RPC 2.0 规范](https://www.jsonrpc.org/specification)定义消息与响应结构。 | Worker 的 JSON-RPC/stdio 是项目边界，不是 MMT 自带服务。协议故障和 MMT 操作失败都是执行诊断，不是科学否定。 |
| 分开 MMT 结构检查与算术方法判断 | [SMT-LIB Core](https://smt-lib.org/theories-Core.shtml)、[Ints](https://smt-lib.org/theories-Ints.shtml)、[logics](https://smt-lib.org/logics-all.shtml) 中 `QF_LIA`、[SyGuS-IF 2.1](https://sygus-org.github.io/language/) 与 [cvc5 1.4.2 API](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/solver.html)。 | MMT 结构/type check、cvc5 `sat/unsat/unknown` 与 SymPy 解集属于不同结果类型。QF-LIA 之外输入为 unsupported/unknown；solver 结果不伪装成 MMT proof。 |
| 保存来源及实际输入 | [SQLite atomic commit](https://www.sqlite.org/atomiccommit.html)、[Python `sqlite3` 文档](https://docs.python.org/3/library/sqlite3.html)；本项目阶段二的暂存、文件校验与 SQLite 关联提交契约。 | 文件系统与 SQLite 不共享 ACID；先保存并校验研究文件，再提交研究引用；恢复时只清理由数据库未引用的本工作区产物。PROV 的使用/生成/派生关系可作来源词汇参照，不表示科学有效性。 |

## 2. 初次实现时的运行边界（历史）

- 当前环境提供 Python 3.12.3、OpenJDK 17.0.20.1；没有预装 sbt。`kernal setup` 使用仓库外缓存和固定 sbt launcher，不安装系统 JDK。
- 既有 SQLite v2 工作区是只读归档；新数据使用 `.kernal/current`。只有明确的 v3 workspace 可以执行启动清理。
- 运行验收报告应记录 MMT/JVM/Scala/sbt/cvc5/SymPy 版本、实际 Archive/source 摘要、Worker 请求响应、诊断和目标义务；自动化测试只说明实现契约，不替代科学依据。

## 3. 一手来源与版本

- MMT fixed release: tag `v27.0.0`, commit `fca5d7e12db5b4e9d6329590f9d25380017981d8`。
- MMT/urtheories source: commit `547cbaf1c82ebb9da19ae682c07da00857850ce5`。
- sbt launcher: Maven Central `org.scala-sbt:sbt-launch:1.9.3`, SHA-256 `9f75e6e26dad5d7222377a2fa07e99e3829b3d3d5a6f041b723c56baf1fa11d1`。
- JSON-RPC 2.0 is the protocol specification; newline-delimited stdio is the Noema transport convention.

实际闭包补充：同一固定提交的 meta.mmt（SHA-256 5c1e055b8653e2244f35b94bd150732f143a239cfd850a992f6df37fec1b6466）和 module-expressions.mmt（SHA-256 59b8b0e59c1915a349f3ab2457db90ad084e0563eceb0a08cdf2ddd1d3c709d2）提供 LF 需要的 Errors/mmt/ModExp 声明。MMT v27 Backend 实际识别 META-INF/MANIFEST.MF。当前本地联合加载已经通过，取代本文件第2节实施前所列的未核验状态；实际范围见[阶段三执行记录](stage3-acceptance-2026-11-11.md)。
