# 验证记录与静态验收

本目录索引合成检索基准、有限组合/登记夹具和工具软件记录。不同层次的验证结果只支持记录所声明的范围，不外推为产品整体能力。

| 记录 | 适用范围 |
|---|---|
| [检索重放](benchmark_search.py) 与[最近一次基准结果](search-baseline.json) | 合成 100k 条、热缓存 FTS5 查询、结构索引和随机 384 维 float32 精确点积。对排序截断第十一可行项进行有限闭包对照。 |
| [跨项目目标夹具](two_projects/README.md) | 固定模块签名上的倒立摆/循迹共享调用、材料缺口、能力缺口和预算续查。 |
| [入库事务夹具](registration/README.md) | 临时 SQLite 数据库上对失败回滚、权限、幂等和新用途重验作可重复状态检查。 |
| [工具链软件记录](../12-appendix-tooling-and-fit.md) | 静态/仿真软件调用、有限元解与解析基准的 solution verification、工具接通的 integration、单数据集数值复现。 |
| [Schema 与检查脚本](../README.md) | 正负例结构、链接、摘要、方法/模板发布规则及有限图语义。 |

本包的独立软件样例当前没有现实实验 validation。设备结果、实验覆盖、测量误差与不确定度需单独建立证据。[软件实验清单](software/README.md) · [NIST 输入与拟合重放](software/README.md)

## 本机微基准重放

在仓库根目录运行：

```sh
pkg=docs/research/2026-11-23-noema-capability-library-architecture
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python "$pkg/evidence/benchmark_search.py"
```

查询样本和随机矩阵生成固定种子。本基准不代表真实英语领域查询召回、ANN 质量、冷启动或完整 planning 时延。这些属于产品接通后的项目族留出评测。

## 可核对的规范来源

| 范围 | 来源 |
|---|---|
| 本地检索与分类词表 | [SQLite FTS5](https://www.sqlite.org/fts5.html) · [SKOS](https://www.w3.org/TR/skos-reference/) |
| 外部 AI 协议与消息结构 | [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [JSON Schema 2020-12](https://json-schema.org/draft/2020-12) |
| 端口与物理语义 | [SOSA/SSN](https://www.w3.org/TR/2017/REC-vocab-ssn-20171019/) · [UCUM](https://ucum.org/ucum) · [QUDT](https://www.qudt.org/) · [SMT-LIB](https://smt-lib.org/logics.shtml) |
| 工具交换和执行记录 | [CWL](https://www.commonwl.org/v1.2/Workflow.html) · [FMI](https://fmi-standard.org/docs/3.0.2/) · [W3C PROV-DM](https://www.w3.org/TR/prov-dm/) |
| 公开拟合参考数据 | [NIST Misra1a](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat) |

四份调研记录供追溯一手来源和原始推理，现行对象与协议以[架构入口](../README.md)为准。[规划](research-01-planning-gaps.json) · [接口](research-02-interfaces-dimensions.json) · [内容库](research-03-libraries-precedents.json) · [证据](research-04-assurance-trust.json)
