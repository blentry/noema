# 验证记录与研究材料

下表按实验实际检查的对象解释结果。接口的结构校验、有限示例的预期结果、独立工具的执行和完整产品的跨项目调用各自有验收入口。

| 记录 | 它能回答的问题 |
|---|---|
| [英文检索基准](search-baseline.json) 与[重放程序](benchmark_search.py) | 本机 SQLite、NumPy 在固定十万条英文合成条目上的单项成本。另构造前十项失败且第十一项在两步内可行的有限搜索实例。 |
| [双项目预期结果](two_projects/README.md) | 同一合成库中，两个不同名字的目标可以共享哪些步骤；增加一个估计器、提供标定或增加搜索预算时答案如何变化。 |
| [入库事务实验](registration/README.md) | 在固定数据库快照检查中断、重复登记、版本冲突、发现权限和缺口关闭的可观察结果。 |
| [软件实验说明](../12-appendix-tooling-and-fit.md) | 真实软件调用的版本、输入、断言、输出及重放方法。 |
| [Schema 与语义样例](../README.md) | 本地离线完成正负样例校验，并分别核验图结构、电压和对象关系。 |

## 十万条英文基准

在仓库根目录执行下列命令。NumPy 取自项目虚拟环境，SQLite 取自 Python 标准库。设置单个 BLAS 线程可重放向量基准；不下载词向量模型。每次执行直接输出完整的 JSON 结果，时延随负载变化。

```bash
pkg=docs/research/2026-11-23-noema-capability-library-architecture
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python "$pkg/evidence/benchmark_search.py"
```

固定英文生成种子 20261123。FTS5 对选择性短语和常用短语分别预热 8 次、测量 200 次，按相关度取前十。精确内积在 100,000 × 384 个单位化随机 float32 向量上预热 5 次、测量 80 次。数值涵盖点积和选前十，索引基准只计热查询。真实模型编码、自然查询的召回和完整规划时延使用[项目级评测](../10-roadmap.md)衡量。

## 一手来源

| 范围 | 参考 |
|---|---|
| 英文检索与模型 | [SQLite FTS5](https://www.sqlite.org/fts5.html) · [BGE 固定快照](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) · [RRF](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion) |
| 协议与定义 | [MCP](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [JSON Schema 2020-12](https://json-schema.org/draft/2020-12) · [CWL Workflow](https://www.commonwl.org/v1.2/Workflow.html) |
| 端口、求解与来源 | [SOSA/SSN](https://www.w3.org/TR/2017/REC-vocab-ssn-20171019/) · [UCUM](https://ucum.org/ucum) · [QUDT](https://www.qudt.org/) · [SMT-LIB](https://smt-lib.org/logics.shtml) · [PROV-DM](https://www.w3.org/TR/prov-dm/) |
| 统计参考与原子提交 | [Misra1a 原件](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat) · [SQLite 原子提交](https://www.sqlite.org/atomiccommit.html) |

四份输入调研原件记录来源、推论和当时提出的选项，可用于复核论据。正式接口以[架构正文与 Schema](../README.md)为准。[规划与缺口原件](research-01-planning-gaps.json) · [接口与量纲原件](research-02-interfaces-dimensions.json) · [内容库原件](research-03-libraries-precedents.json) · [证据与信任原件](research-04-assurance-trust.json)
