# 外部 AI 对照试验 · 2026-12-09

**建议把 OntoURL 用作产品外的模型回归题库，把 LLM4BFO 用作作者可选的定义起草方法。** 四个全新独立 Codex 线程都使用日常模型 `gpt-6.2-sol` 和 `xhigh`。每对线程收到同一份题目或术语材料，答题线程只获发题干、共同资料及本组操作说明，调用回执可复查它们访问了哪些文件。答题后分别用固定答案与原始 IAO 图离线评分。[预先固定的协议](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/PROTOCOL.txt) · [线程、提示、调用与耗时](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/runs.json)

## OntoURL 能否区分直接回答与查本体回答？

从 OntoURL v1.1 的 CIDOC CRM 7.1.3 分层按题目 ID 的固定哈希顺序抽样。每类两题。工具组作答前，组织者用 Noema 发布了独立取得的 386 节点英文结构图，随后由答题线程发起三次真实 inspect 调用。图只含原本体的标签、直接父类、定义域和值域。例如查询 E35 返回 E33 和 E41 两个父类。[题干](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/inputs/ontourl.json) · [来源、版本和许可](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/SOURCES.md) · [发布回执](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/publish.json) · [三次读数](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/inspect.jsonl)

| 任务 | 指标 | 直接回答 | 可查 Noema |
| --- | --- | ---: | ---: |
| U2 类关系理解 | 选择题准确率 | 2/2 | 2/2 |
| L3 类层级构建 | 逐题累计的三元组 micro-F1 | 1.00（25/25） | 1.00（25/25） |
| L4 属性关系构建 | 同上 | 1.00（24/24） | 1.00（24/24） |
| L5 约束构建 | 同上 | 1.00（35/35） | 1.00（35/35） |

两组的误报、漏报和弃答均为零。两个选择题的参考选项碰巧都是 A。八题只覆盖一个本体，一次全对使这个样本无法估计工具带来的准确率增益。建议保留这批题作为回归冒烟测试；比较模型或决定是否启用检索时，再从其他本体预先抽取更难的留出题，分别报告每类分数、弃答和查表时间。比较工具本身的作用还需给对照组等价的原始本体查询条件。[固定答案](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/reference/ontourl.json) · [逐类评分](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/scores.json)

## LLM4BFO 是否适合直接生成领域层级？

用 IAO 的九个真实术语检验直接起草和 LLM4BFO v1.0.1 的公开提示方法。两组都收到原文定义、逐行来源和三个可复用术语的 IRI。方法组读取固定版本函数生成的提示，保留它的 BFO 决策规则、属加种差定义和单父类限制。实验用现有 Codex 会话作答，上游 GUI、云端 SDK 和 API 密钥都不是本地评分或复用该提示的前提。[输入](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/inputs/bfo.json) · [固定方法](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/inputs/bfo-method.txt) · [直接草稿](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/outputs/bfo-direct.ttl) · [方法草稿](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/outputs/bfo-method.ttl)

| 与固定 IAO 的核对项 | 直接起草 | LLM4BFO 方法 |
| --- | ---: | ---: |
| 直接父类边，正确 / 多余 / 遗漏 | 10 / 0 / 0 | 7 / 2 / 3 |
| 直接父类 F1 | 1.000 | 0.737 |
| 期刊文章的两个直接父类 | 2/2 | 1/2 |
| 最近 BFO 上位类正确 | 9/9 | 9/9 |
| 来源链接和原文定义同时匹配 | 9/9 | 9/9 |
| 已有术语 IRI 复用 | 3/3 | 3/3 |
| 对齐参考所需直接边编辑 | 0 | 5 |

两份 Turtle 均可解析。方法组保留了期刊文章的 report 父类，遗漏 publication；另将 document 和 measurement datum 直接连到更远的祖先。两组都保留源许可 URI。方法组沿用模板里的 dc:license。为尊重 IAO 许可，共用输出要求将模板默认 CC0 替换为 CC BY 4.0，并保留逐行来源和术语映射。方法组还承担生成额外定义的工作；此结果适用于该提示配置和刻意包含双父类的样本。[参考边](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/reference/bfo.json) · [多余及遗漏的边](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/scores.json)

建议让日常外部 AI 使用其中的定义起草提示，将草稿以 RDF 交回作者。发布前逐条核实父类、术语 IRI、源定义和许可，保留来源支持的每条直接父类边。SHACL 预览和 OWL 分类可发现结构问题或逻辑冲突；一个漏了父类的图仍可能一致。在获得其他领域的修订成本实测前，将单父类生成留作可选择的实验条件。

## 团队、版本与公开采用

**OntoURL。** Xiao Zhang、Huiyuan Lai、Qianru Meng 和 Johan Bos 于 2025-05-16 提交首版预印本。期刊版收录于 2026 年 12 月的 Journal of Web Semantics。上游于 2026-05-28 提交 v1.1，次日的修订解释了 43 个源本体与 38 个数据标签的区别，本试验固定该次修订。作者交付了 15 类任务的题库、评分器和独立的构题代码，这些产物可以逐版本验证。[作者预印本](https://arxiv.org/abs/2505.11031) · [期刊论文](https://doi.org/10.1016/j.websem.2026.100886) · [v1.1 发布提交](https://github.com/LastDance500/OntoURL/commit/86c04de48f42cd40e2d00ce95cdd47404b9e7427) · [本试验的数据提交](https://github.com/LastDance500/OntoURL/commit/571eb2c6770f339b7c4522f4c25e186ae9994abd)

截至 2026-12-09，OntoURL 主仓为 10 个星标、0 个 fork。独立项目 OntologyExtender 在 2026-04-07 的 README 已说明使用 OntoURL 对照公开基线；它引用的是早期约 58K 题版本。这个下游记录证明了具体采用，v1.1 的独立完整复现仍未知。[GitHub 主仓统计](https://api.github.com/repos/LastDance500/OntoURL) · [下游固定提交](https://github.com/DataScienceLabFHSWF/OntologyExtender/blob/41a8b7f718a906856d74e27d025108059e07e0d5/README.md)

**LLM4BFO。** 软件署名 Hossein Beygi Nasrabadi 和 Farzaneh Mahdavi。论文另有 Jörg Waitelonis 和 Harald Sack，机构包括 FIZ Karlsruhe、达姆施塔特工业大学和 KIT。v1.0.1 发布于 2026-05-29。2026-10-25 的 SeMatS 研讨会论文用煮蛋和拉伸试验两份结构化资料对照人工本体，为材料领域的对齐方法提供了公开案例。截至 2026-12-09，主仓为 1 个星标、2 个 fork，最后推送日期为 2026-06-11。公开记录足以核查方法和作者实验，生产使用规模未知。[软件署名](https://github.com/ISE-FIZKarlsruhe/LLM4BFO/blob/9d7b0576cd5077ec2e29d061beb8108200958307/CITATION.cff) · [正式发行](https://github.com/ISE-FIZKarlsruhe/LLM4BFO/releases/tag/LLM4BFO_V1.0.1) · [研讨会目录](https://ceur-ws.org/Vol-4299/) · [作者论文](https://ceur-ws.org/Vol-4299/paper3.pdf) · [主仓统计](https://api.github.com/repos/ISE-FIZKarlsruhe/LLM4BFO)

## 实际预算、未知项和离线复算

| 条件 | 墙钟秒数 | 输入 token | 输出 token | 整题弃答或未放置术语 |
| --- | ---: | ---: | ---: | ---: |
| OntoURL 直接 | 371.077 | 80,445 | 10,796 | 0/8 |
| OntoURL + Noema | 180.724 | 73,775 | 2,637 | 0/8 |
| IAO 直接 | 150.159 | 78,990 | 1,861 | 0/9 |
| IAO + LLM4BFO | 341.154 | 151,509 | 9,936 | 0/9 |

每个线程一次作答，软上限为 480 秒和 22,000 字节最终文本。Noema 组最多查询四次，实际三次并行查询各用 0.87、1.31、1.71 秒。墙钟时间包括调度和生成，输入 token 含系统上下文及缓存。单次运行的时间差无法归因于工具或方法。硬 token 限制、采样温度、权重修订、训练集重叠、费用与人工修订时间未知。对已知参考的内存集合应用预先算出的编辑实测耗时 452 ns 和 2,996 ns，只计零次和五次边编辑。[线程回执](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/runs.json) · [计时评分回执](https://github.com/blentry/noema/blob/28232b2f77fd2735edbfb5bb6ef968e65e97b78e/docs/research/2026-12-09-external-ai/receipts/scored-run.json)

### 离线复核

在包含固定提交的完整 Git 仓库根目录运行下面的 Bash。命令将当时的协议、输入、输出、代码清单和回执原样解包到临时目录，并用项目的 Python 环境复算分数。

```bash
python_bin="$PWD/.venv/bin/python"
pilot_dir=$(mktemp -d)
git archive 28232b2f77fd2735edbfb5bb6ef968e65e97b78e docs/research/2026-12-09-external-ai | tar -x -C "$pilot_dir"
cd "$pilot_dir/docs/research/2026-12-09-external-ai"
sha256sum -c receipts/freeze.sha256
"$python_bin" score.py | cmp - receipts/scores.json
```

固定提交中的冻结清单有 13 条，其中 12 条相符。`inputs/bfo-method.txt` 在清单中的摘要为 `36d3c3e377f7be1d747caebab1633dc7cbadb5fb66ff80d13c8be0e436234fd5`，存档字节的摘要为 `a9f410ec9e8d4290fda8f3261e70b603f1e8e066909dc95d59bd265dcf1f442a`。这一项会令第一条校验返回失败。对已保存答案的离线评分仍与评分回执逐字节相符。
