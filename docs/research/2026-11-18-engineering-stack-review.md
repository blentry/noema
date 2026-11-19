# 工程路线附记：执行恢复与研究依据的可追溯性

调研组 D，2026-11-18（Asia/Shanghai）。按单人、本地 CLI、已有研究需要长期回读的约束，建议保留 SQLite 和按方法步骤发布的编排。最值得先验证的是**数据库与材料一起恢复**：即使旧研究仍能查到结果引用，丢失一份最终评价材料，也会使该结果失去可复核的依据。PROV 适合做对外交换视图。需要跨进程等待外部计算时，AiiDA 才有值得引入的执行能力。[本地运行时决策 ADR-0005](../architecture/decisions/0005-local-runtime.md)

## 谁能确认什么

| 层 | 本工程的权威记录或判断 | 重开进程时从哪里继续 |
|---|---|---|
| 状态与材料 | `studies.current_revision` 指向已发布状态。对象以 `(id, revision)` 标识，成员、问题进展、贡献及尝试随版本保存。材料行约束引用，原始字节另存在 `materials/`。 | `inspect` 以 SQLite 只读连接打开。写入口取得工作区锁、检查格式并清理孤儿。v1/v2 工作区会在清理前被拒绝，需要用原格式读取。见 [ResearchCore 初始化、_publish、inspect](../../src/kernal/state.py) 和 [表及外键](../../src/kernal/migrations.py)。 |
| 编排 | 策略从当前问题和能力选方法，`handle` 产生提议。`_incorporate` 校验结果、条件和任务，核心才发布尝试、证据、贡献及新状态。完成一个评价任务可以产生反例，根问题仍可开放。 | `run` 每步重读当前版本。下一次 CLI 调用凭已提交的任务、continuation 和尝试索引重新选择，由调用者给出本轮预算。见 [advance 与 _incorporate](../../src/kernal/orchestration.py)、[run](../../src/kernal/routes.py) 和 [阶段七根目标验收](stage7-acceptance-2026-11-13.md)。 |
| MMT 与传输 | JVM 内的 MMT Controller 在显式源码闭包上执行所请求的结构或 LF 判断。RPC 应答说明这次调用的结果，方法另行解释结果、证据和适用范围。 | 可从冻结字节恢复临时工作目录、核对摘要并重新调用。Scala 拒绝隐式补取缺失依赖；Python 记录请求与应答。进程和协议故障可以留下 `failed / inconclusive` 的尝试。见 [WorkerMain.main](../../src/kernal/worker/src/main/scala/noema/WorkerMain.scala)、[SemanticSession](../../src/kernal/semantic_session.py) 和 [TaskMethod.handle](../../src/kernal/revision_methods.py)。 |
| setup | 固定下载摘要、Worker 源码摘要、构建产物摘要与真实判断自检共同说明当前安装可用。`runtime.json` 给出本机路径和版本，研究记录另存所用输入与运行时标识。 | 安装缓存可按固定输入重建。可编辑知识目录、历史研究与本机缓存各有生命周期，迁机要分别处理。见 [setup_runtime 与 load_runtime](../../src/kernal/mmt_runtime.py) 和 [CLI 的数据、知识目录入口](../../src/kernal/cli.py)。 |

## 从一次保存失败看 SQLite 的边界

SQLite 允许多个并行读事务、同一时刻一个写事务。`BEGIN IMMEDIATE` 在事务开始时争取写入资格，遇到别的写者可能返回 `SQLITE_BUSY`。本工程还让一个可写 `ResearchCore` 在整个打开期间持有非阻塞独占 `flock`，涵盖事务外的计算。实际写者竞争首先可能表现为 CLI 拒绝第二个写者。源码在写连接上开启外键，没有显式选择 WAL 或 synchronous 级别。WAL 可让读取与写入并行，仍只有一个写者，长读事务还会推迟 checkpoint。直接打开 WAL 无法解除应用锁，是否改善读取要靠并发负载测量。[SQLite 事务 §2.1–2.2](https://www.sqlite.org/lang_transaction.html#read_transactions_versus_write_transactions) · [WAL §2.2–2.3](https://www.sqlite.org/wal.html#concurrency) · [ResearchCore.__init__、_transaction](../../src/kernal/state.py)

在一次发布里，核心把材料复制到 `.staging`，刷新并 `fsync` 文件，若声明了预期 SHA-256 就校验，然后 `os.replace` 到最终路径，再插入材料行。新版本的成员、进展、尝试索引与当前指针在同一 SQL 事务中提交。SQLite 对多个 **ATTACH 的数据库**尚且要求主库在磁盘且日志模式非 WAL 才提供跨库提交的崩溃原子性。应用自行改名的普通文件不参加该协议。[SQLite ATTACH 末段](https://www.sqlite.org/lang_attach.html) · [Atomic Commit §5.2，super-journal 及目录同步](https://www.sqlite.org/atomiccommit.html#_the_super_journal_file) · [_material、_publish](../../src/kernal/state.py)

| 中断点 | 预计可见状态与现有证据 |
|---|---|
| 复制中、校验失败，或改名后 SQL 发布失败 | 捕获异常会回滚、删除本次创建的文件并清理暂存区。若进程直接终止，下一次写打开会按库内已知路径删除多出的 `content` 和暂存项。已有测试构造了发布异常及重开时的孤儿，验证保留已引用材料。[状态契约测试的 missing_file、reopen_cleans 两例](../../tests/test_state_contract.py) |
| SQL 已提交，CLI 回应到达前进程退出 | 已提交尝试和状态可以按 study 引用查回。方法选择可按已提交的输入键去重。新建研究的首次 `submit` 没有同样的调用者请求键，丢失回执后盲重发可能另建研究。[_attempt_key 与 advance](../../src/kernal/orchestration.py) · [submit、_publish](../../src/kernal/state.py) |
| 掉电、介质损坏，或恢复了不同时间点的数据库和材料 | 通用保存路径同步了文件内容，未显式同步改名后的目录及新建父目录。Linux 文件 `fsync` 不保证目录项已落盘；启动清理能删多余文件，不能补回缺失字节。通用 `material_files` 仅存格式和相对路径，`inspect` 返回路径。阶段七的批次描述额外保存摘要，任务使用时会重验。这里有明确的故障窗口，发生率与特定文件系统下的断电表现待验。[Linux fsync(2)，DESCRIPTION](https://man7.org/linux/man-pages/man2/fsync.2.html) · [_cleanup_orphans、_material_path、inspect](../../src/kernal/state.py) · [批次冻结](../../src/kernal/revision_input.py) · [任务读取与摘要核对](../../src/kernal/revision_methods.py) |

**足以改变实现的条件**是工作区要作为唯一档案迁机、备份或承载不可再取的材料。优先做一次静止工作区恢复演练：关闭写者，保存数据库的一致快照与该版本引用的字节，在空目录恢复，逐项核对成员、材料存在性和已有摘要，重读一个历史判断的依据。SQLite Online Backup API 提供数据库快照。AiiDA 的备份同样按后端处理配置、库及文件库，并建议在 profile 空闲时备份。若现行材料无法逐项核验，可先统一保存材料摘要、在提交前同步相关目录，并在恢复时报告缺失与损坏。小型材料也可评估放入同库 BLOB，让元数据和字节共享事务；大材料则应把备份体积和恢复用时计入选择。[SQLite Online Backup §1](https://www.sqlite.org/backup.html#using_the_sqlite_online_backup_api) · [AiiDA，Backing up your data](https://aiida.readthedocs.io/projects/aiida-core/en/stable/howto/installation.html#backing-up-your-data)

## 步骤恢复与对外溯源

**本地恢复的最小单位是一次已发布的方法贡献。** 通用尝试键对问题版本、输入和条件引用、方法标识及版本、预算等做规范化哈希，部分方法族还加入语料、搜索或前次进展。数据库以 `input_key` 为主键。若方法已经计算完而发布尚未提交，重开可能重算该步。若失败本身已发布，则相同条件可能被跳过，变更预算或补充材料后再按对应策略判断。已有阶段七测试分别检验了注入 Worker 故障后增加预算再推进，以及保存失败后任务仍开放、可重新提交。RPC 的请求号只在当前会话配对应答。将来若要提交外部作业，须处理“外部已接受、研究库尚未记下”这一窗口，例如让远端接受稳定作业键并能按键查询后接回。[尝试键与发布](../../src/kernal/orchestration.py) · [attempt_index](../../src/kernal/migrations.py) · [阶段七故障与重开测试](../../tests/test_model_revision.py) · [JSON-RPC 2.0 §4–5](https://www.jsonrpc.org/specification#request_object)

AiiDA 给出了可直接比较的恢复粒度。WorkChain 每个 outline 步骤后保存状态，`self.ctx` 在步骤间及 daemon 重启后可恢复，提交的子过程可用 process node 跟踪。工作函数在内部简单串接调用时没有这一级检查点。AiiDA 还区分 calculation 的 **create**、workflow 的 **return** 和调用子过程的 **call**，可以表达“此次流程采用了此前生成的数据”。对 Noema，短时纯计算的步骤重做成本有限；需要等待数小时的远程作业、恢复已完成的昂贵子任务时，这些机制才直接节省人工查找与重算。[AiiDA，Work chains](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/workflows/concepts.html#work-chains) · [Context](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/workflows/usage.html#context) · [Nodes and links](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/provenance/concepts.html#nodes-and-links)

**PROV 可从已提交的研究版本单向导出。** 建议用一个具体问题验收导出器：“哪次估计使用了哪一版开发批次，哪次独立评价又使用了哪一版最终批次？”下面是拟议映射，当前依据仍可从任务记录、材料使用关系和方法贡献查回。[阶段七材料使用声明](../../src/kernal/revision_input.py) · [任务输入、输出与材料使用记录](../../src/kernal/revision_methods.py)

| 已记录的事实 | 导出含义 |
|---|---|
| 材料、候选、判断或证据的精确版本 | 每个版本各给一个稳定的 Entity 标识。确有修订关系时可用 `wasRevisionOf`；两个用途引用同一版材料时复用其标识。[PROV-DM §5.1.1、§5.2.2](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-revision) |
| 一次方法执行、实际读取的批次、本次新建的候选 | 执行实例映射为 Activity，尝试记录本身可另作 Entity。对实际使用的批次记 `used` 并标明开发或最终评价角色，对新生成的候选记 `wasGeneratedBy`。复用历史候选时保留首次生成活动。失败尝试也能生成诊断记录。[PROV-DM §5.1.2–5.1.4](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-Activity) · [PROV-O，qualifiedUsage](https://www.w3.org/TR/2013/REC-prov-o-20130430/#qualifiedUsage) |
| 方法实现版本、执行责任、科学判断 | 有记录支持时将负有执行责任的软件表示为 Agent，用 association 连接执行活动；源码、jar 摘要指向具体实现实体。方法的可见输入可能多于实际使用的输入。缺失的操作者身份或时间留空，条件、反例、证据角色和根问题是否获答沿用领域字段。这样接收方可区分“产生一份判断”和“该判断支持哪个主张”。[PROV-DM §5.3.1、§5.3.3](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-Association) · [PROV-DM §5.7.2.3，role](https://www.w3.org/TR/2013/REC-prov-dm-20130430/#term-attribute-role) |

## Worker 传输与 setup 的可靠性

Python 对同一 JVM 顺序发送逐行 JSON-RPC，核对应答版本、ID 以及 `result` 与 `error` 互斥。Scala 将普通输出转到 stderr，把原 stdout 留给协议。客户端按单调时钟等待读取，关闭时尝试 shutdown，必要时 terminate、kill 并回收子进程。故障测试用替身进程制造错 ID、超时、坏 JSON 和双字段，阶段三另有真实 Worker 的闭包检查、进程终止及相同 URI 更换内容的记录。这些证据支持短生命周期隔离。仍有两个具体的可用性边界：同步写 stdin 发生在响应读超时开始前；排空 stderr 的队列没有容量上限。遇到停读或日志洪峰，应先复现阻塞或内存增长，再评估覆盖读写的总期限和有界诊断缓冲。[JSON-RPC §1、§5](https://www.jsonrpc.org/specification#response_object) · [MMTWorkerClient.request、_read_response、close](../../src/kernal/mmt_worker.py) · [传输测试](../../tests/test_worker_transport.py) · [阶段三真实运行与注入范围](stage3-acceptance-2026-11-11.md)

setup 固定 MMT v27.0.0、sbt launcher 1.9.3 及指定提交的 LF 文件，校验下载内容，可从 `.part` 按 Range 续传。构建目录按 Worker 源码摘要区分；Java 17 启动真实 Worker，依次检查闭包装载、文档和负大整数的类型判断，成功后才经临时文件、`fsync` 和改名发布 `runtime.json`。后续加载重验 Worker、MMT、LF 及本地 Worker 源码摘要。上游发布元数据列出的 `mmt.jar` 大小为 83,109,509 字节，与代码常量相符。阶段三记录了有缓存环境下的离线构建与自检。[MMT 官方 release API 的 tag_name、assets](https://api.github.com/repos/UniFormal/MMT/releases/tags/v27.0.0) · [_fetch_verified、setup_runtime、load_runtime](../../src/kernal/mmt_runtime.py) · [阶段三运行环境](stage3-acceptance-2026-11-11.md)

单个清单原子替换只覆盖发布最后一步。下载临时名和同源码的构建目录由多个 setup 共享，源码中没有覆盖整个安装过程的锁；classpath 记录本机路径，加载时没有逐项校验其传递依赖。干净机器的 sbt 启动及依赖缓存、JDK patch 和仓库可达性都会影响重建。若交付要求另一台断网机器独立复现，值得先制作带逐文件摘要的运行时包，验收还原后运行同一冻结输入、得到相同判断。若出现并发安装冲突，可先串行化缓存发布。引入工作流服务也仍需维护这些 Java/Scala 依赖。[Worker 构建依赖和 classpath](../../src/kernal/worker/build.sbt) · [缓存发布和加载](../../src/kernal/mmt_runtime.py) · [下载校验测试](../../tests/test_mmt_runtime.py)

## 哪些性能数字可以用于决策

下表直接取自 2026-11-13 阶段七原始报告的 `cases.<场景>.run.budget_used`。计时器在 `routes.run` 内部启动，覆盖该轮选择、方法执行及状态推进。每行是合成材料的一次历史执行，缺少分段计时和同负载重复样本。[原始 report.json](../../.kernal/stage7-acceptance-2026-11-13-final/report.json) · [计时位置](../../src/kernal/routes.py) · [验收脚本](../../scripts/run_stage7_acceptance.py)

| 场景键 | 已记录的方法调用数 | elapsed_ms | 根状态 |
|---|---:|---:|---|
| `existing_model_revision` | 17 | 23,189 | answered |
| `residual_research` | 17 | 22,559 | answered |
| `historical_nominal_reuse` | 3 | 7,866 | answered |
| `missing_development` | 1 | 105 | open |

AiiDA 1.0 作者测的是另一项工作：向 daemon 提交 400 条短算术 WorkChain，每条对应三个过程，机器是 Xeon E5-2623 v3、64 GB RAM。优化配置使用 12 个 worker、本机连接无额外等待，论文报告约 **35,000 个过程/小时**。这个单位和并行负载适合说明事件驱动调度的用途。Noema 表中衡量的是单个研究达到特定状态的历时，两组数没有可直接计算的加速比。阶段七的 315 项回归共 965.861 秒也只描述该轮测试总历时。[AiiDA 1.0 作者论文，Performance，图 8](https://www.nature.com/articles/s41597-020-00638-4#Sec19) · [阶段七完整回归](stage7-acceptance-2026-11-13.md)

## 单人维护下，何时适配或替换

| 触发条件 | 最小可行改变与判断依据 |
|---|---|
| 需要对外交换可追溯结果 | 从一项已提交研究导出 PROV，验证第三方能沿稳定版本找到开发、最终评价及旧反例。单向导出只需维护映射；把图数据库变成主库还要迁移状态修订、条件校验与历史查询，当前没有对应需求。 |
| 日常使用反复触及方法预算，或资料增长后读写明显变慢 | 在相同冻结输入、同版本和机器上重复测冷、热缓存，分别计时依赖校验、JVM 启动、闭包装载、RPC、计算及发布，记录材料字节、数据库增长、锁等待与尾部延迟。代码中每次发布复制成员、部分任务重复保存源码，均是可测的成本。若重复源码主导空间，先按内容摘要去重并验证旧记录可回读；若 JVM 启动主导延迟，再试按闭包复用，验收相同 URI 不同字节以及故障后重启的隔离性。见 [状态发布](../../src/kernal/state.py)、[源码记录](../../src/kernal/revision_methods.py) 和 [会话装载](../../src/kernal/semantic_session.py)。 |
| 一项外部计算需要离线等待、排队或跨机器恢复 | 先让一个 ResearchMethod 适配 AiiDA CalcJob/WorkChain，保存稳定外部过程标识、冻结输入和取回产物摘要，按原规则校验后发布。用“提交后断连、取回后发布失败、重开接回同一作业”验收。AiiDA 快速安装支持 SQLite；无 broker 的 profile 只能同步 run，后台 submit、daemon 及暂停恢复等控制需要相应服务。单人运维需承担 broker、worker、profile 备份及升级。[AiiDA 快速安装的 Message broker、PostgreSQL 限制](https://aiida.readthedocs.io/projects/aiida-core/en/stable/installation/guide_quick.html#message-broker) · [WorkChain 的步骤保存](https://aiida.readthedocs.io/projects/aiida-core/en/stable/topics/workflows/concepts.html#work-chains) |
| 多个独立写者或一批长期在途作业成为常态 | 先记录第二写者拒绝次数、排队时长、丢失工作的重算与人工接回成本。若长期高于维护服务的成本，再评估替换执行调度或存储，并用一项旧研究演练迁移和回退。验收应保有精确版本引用、原材料、条件和判断；调度交给框架后，科学贡献仍由领域校验决定是否发布。 |

**查阅范围。** 本轮通过 HTTPS 获取并阅读上列一手页面，所引正文最终均返回 HTTP 200。AiiDA 快速安装页首次 TLS 握手失败，重试后读到正文；其 `stable` 文档当次标示 2.9.4，论文基准属于 1.0。MMT 本轮读取 release 元数据，未重新下载 jar 或解析全部 sbt 依赖。项目性能与验收数值均取自既有记录；本轮工作限于联网阅读、源码核对和读取报告，未执行新的基准、安装、掉电试验或跨机恢复。
