# 03 能力库、成果入库与检索

外部 AI 提交目标后，Noema 在本地十万条英文条目中寻找适用的整份配方，也查找能补足目标的独立模块。作者只需说明条目做什么、需要什么、能交付什么。新项目可以按这些事实找到它。[交互契约](08-protocol-api.md) · [组合与否定的范围](04-planning-gaps-composition.md)

## 条目与身份

条目信封使用英文。所有发布项共享 `id`、`version`、`kind`、`title`、`summary`、`scope`、`provenance_ref`、`license`、`redistribution`、`judgment_refs` 和 `payload`。固定 `schema = noema.entry/1`。作用域写明 `applies_to` 并列出可检查的 `conditions`。引用均指向具体版本或不可变内容。产品的来源、许可和审核结果可按引用展开。[条目 Schema](schemas/entry.schema.json)

| kind | payload 与可复用对象 |
|---|---|
| `content` | 已有文件、元器件表或测量数据。引用原件 `blob_ref`、媒体类型、来源修订和可查找的输出端口。 |
| `capability` | 可执行模块。声明输入、输出、前置与后置检查、执行器及其摘要、效果、确定性和验收样例。一个 PCB 文件只能支持相应文件用途。布局生成程序还要有可调用入口和测试。 |
| `adapter` | 有方向的输入、输出、转换实现摘要及适用性验收。 |
| `recipe` | 可引用的配方图。把通用槽、固定节点、数据依赖和整体验收保存在同一份图中。 |
| `bundle` | 一组固定的条目摘要和集成检查。领域模板、词表、求解器及规则来自显式安装的包。 |
| `requirement` | 可重复使用的结构化目标，采用目标 Schema。项目可以直接提交新的目标。 |

概念身份采用 `ncap://namespace/domain/name`，发布使用三段 SemVer。磁盘上的原始字节以 SHA-256 寻址。条目内容采用 RFC 8785 规范 JSON，对 UTF-8 字节计算 `SHA256("noema.entry.v1" || JCS(entry))`，摘要在条目外记录。物理量精确数值采用规范字符串。注册时对同版本异内容返回 `version_conflict`。解析依赖时选满足声明条件的最低允许版本，无法同时满足则报告冲突。冻结快照固化全部版本和摘要。收窄输入、放宽承诺、增加必填端口或扩大执行权限须升主版本。声明兼容性须以接口检查和相应样例为依据。[JCS](https://www.rfc-editor.org/rfc/rfc8785) · [SemVer](https://semver.org/)

## 从项目交付到下次复用

**项目产物、库条目和新用途判断分别存储。** 例如把一次设计出的电机驱动板登记为 `content`，它的来源指向该次执行与检查。另一块板可复用的布局流程登记为 `recipe`，由独立的适用条件和样例约束。把板文件直接标为可执行能力会被 Schema 拒绝。[有效板文件](examples/entry/board-artifact.valid.json) · [错误能力条目](examples/entry/board-file-as-capability.invalid.json)

`visibility` 是发布记录上的值。原始材料默认在 `project`。用户明确选择沉淀后登记为 `personal`，有权访问该个人库的项目就能发现候选。作者根据基线测试、来源、分发权、已知反例和独立检查结果决定是否发布到 `curated`。角色、可见性、可分发权和对某项主张的证据强度各自记录。查找条目以及读取原件、证据、引用详情均须按请求者权限检查。共享包只导出获准分发的传递依赖。规则按具体软件、数据表与模型文件的许可判断。[SPDX 许可标识](https://spdx.dev/learn/handling-license-info/) · [KiCad 分项许可](https://www.kicad.org/about/licenses/) · [W3C PROV](https://www.w3.org/TR/prov-dm/)

1. 作者从受限的 `missing_capability` 见证生成条目草稿，补写输入、输出、适用条件和验收样例。只有数据缺失时，可以直接向当前项目提交材料。
2. 本地单写者将原始字节写入同一文件系统的临时文件，计算摘要，刷新并原子重命名，刷新父目录后开始 SQLite 事务。已有相同摘要时核对长度和内容。
3. 单次事务验证全部引用可读、必需样例和许可，插入条目及其依赖、作用域、证据、发布范围、来源缺口和幂等响应。使用 `UNIQUE(id,version)` 和 `UNIQUE(caller,request_key)`。同一键同一请求体重试返回原响应，同键换请求体返回 `key_conflict`。发布产生不可变快照。结构索引与 FTS5 更新随事务提交。后台向量索引另有就绪的快照号。
4. 崩溃若发生在事务前，只留下可在离线维护时回收的无引用字节。事务提交后，重试读取持久化结果。对新快照重新规划并执行缺口所需检查，通过后追加关闭事件。原快照与原报告可读。新用途一律重绑和重验。示例包括同一驱动板在 12 V 项目可用，在 24 V 项目返回电压范围差异。[SQLite 原子提交](https://www.sqlite.org/atomiccommit.html)

## 十万条英文库的发现与检索

库的事实由 SQLite 关系表与不可变字节保存。为每份可查询快照记录可见条目及输入、输出、源材料、转换关系。生产者 B-tree 以输出类型及适用对象为首要键，另外索引消费者和依赖。规范术语、英文名称和开发者维护的英文别名按概念 ID 关联。多父分类保存 child/parent 边，发布检查环，浏览按稳定 ID 去重与分页。分类只描述使用方向。库在未知产品名下仍可按所需产物查到模块。[SKOS 概念与层次](https://www.w3.org/TR/skos-reference/)

| 通道 | 技术路线与使用规则 |
|---|---|
| 结构发现 | 从目标输出查生产者、转换与已登记配方，再查每个输入的来源。确认冲突的用户硬约束和可见范围可排除候选。描述缺字段时保留待确认条件。分类猜测和低相似度只影响先后次序。 |
| 英文词法 | 建立 FTS5 索引，字段为标题、英文别名、用途、端口摘要。使用 `porter unicode61` 和 BM25。标识符、缩写、连字符技术名称同时保留规范化精确键。多父类别用作导航与排名提示。每路固定窗口取前 100 条，稳定条目 ID 消歧。 |
| 可选语义 | 采用 BGE-small-en-v1.5 固定发布提交的 ONNX 权重与 tokenizer，ONNX Runtime CPU 离线编码。按模型卡处理查询和文档，CLS pooling、L2 归一化、384 维 float32，批量 32。条目摘要变化时重算相应向量。NumPy 分块精确内积取前 100，十万向量约 146.5 MiB。索引元数据固化模型、分词器、预处理摘要和库快照。启用策略要求向量索引已就绪。尚在构建时报告本次使用的词法和结构通道。 |
| 汇总 | 每路候选用 reciprocal rank fusion，条目分数为出现的各路 `1/(60+rank)` 之和，名次从 1 起，同分按条目 ID、版本与摘要排序。结构约束、证据裁决、有限全量搜索都独立于这份排名。 |

依据见 [SQLite FTS5](https://www.sqlite.org/fts5.html)、[BGE 固定模型及许可证](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)、[ONNX Runtime CPU](https://onnxruntime.ai/docs/execution-providers/CPU-ExecutionProvider.html) 与 [RRF 公式](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion)。

默认使用结构与英文词法。正式启用向量的门槛是独立留出集的 `recall@10` 比词法与结构基线至少提高 10 个百分点，已知有见证的可行项被判定为能力缺失的次数保持零。按项目家族分训练、开发及留出，固定快照、查询、相关项真值、干扰项和工作量预算。分别报告排名召回、可行组合命中、自动阶段与 AI 参与后的任务成功率、假缺口、首轮字节数、模型实际 token、轮次、冷/热 P50/P95 和峰值内存。记录模型建库速度与查询编码耗时。随机向量扫描只是单项成本。

## 短报告与完整库的边界

首轮默认最多三个候选，含文字和结构的报告最多 4 KiB。AI 可按引用展开某条路线、一个节点或完整扫描范围。注册十万条条目时，MCP 仍只公布稳定的动作。用户可以跳过浏览直接提交目标。[紧凑报告规则](08-protocol-api.md)

在候选第十一条恰好可行的验收中，前十条失败只能产生这些候选的失败记录。要签发 `missing_capability`，规划器必须独立检查该快照、权限、材料、规则、深度和可判定片段内涉及的全部生产者、配方及已声明的转换，并保存阻塞见证。排名窗口、超时、未解条件等会保留未完成状态。新增可见能力后使用新快照重新查询，原报告的结论仍只覆盖其原范围。[搜索契约](04-planning-gaps-composition.md)
