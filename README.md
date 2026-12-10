# Noema

Noema 是供个人在本机使用的研发工作内核。安装包名为 `kernal`。作者或外部 AI 提供目标、领域知识、材料和具体实现，Noema 按固定版本组织候选路线、核查所选路线、执行并记录依据。

## 三项内核职责

| 职责 | 作者能用它回答什么 |
| --- | --- |
| **知识工作区** | 库里已有哪份组件能满足需求？检索、预览并记录作者的复用或发布决定，按版本和文件摘要保存主张、实现、来源及适用边界。 |
| **核查路线** | 这些具体修订能按给定顺序完成目标吗？`propose` 找候选，`check-plan` 核查作者或外部 AI 选择的调用及端口绑定；需要时另查给定范围内的最优性。 |
| **执行与证据** | 这次实际执行了什么，又能支持哪项主张？`run` 执行已核查计划并保存检查、产物和回执；`assess` 用固定用例评估指定范围。结果及其依据可以打成离线包移交。 |

例如，报告要引用一份质量参考文件。作者可以从空工作区生成材料和组件，核查读取路线，在本机读出 100 g，再到另一工作区按摘要取回原件。若要评估秤的准确度，还要提供独立测量和校准依据。[可运行的本机示例](docs/architecture/local-interfaces.md)

作者或外部 AI 负责把实际需求写成目标，选择组件的边界并提供领域判据。机器可以查图中的类型、单位、端口、资源和检查记录。证据不足时，已核查的可行路线可以用于探索；结果的 `unverified` 保留具体缺口。[组件作者指南](docs/architecture/knowledge-and-reuse.md) · [路线核查](docs/architecture/planning-and-composition.md)

## 本机开发

项目使用锁定的 Python 3.12 环境。OWL 分类需要 Java 17。

```bash
uv sync --locked
uv run kernal inspect <<< '{}'
uv run kernal discover <<< '{}'
uv run python scripts/test.py unit
uv run python scripts/test.py wheel
```

架构入口在[架构总览](docs/architecture/README.md)，领域术语在[上下文词汇](CONTEXT.md)。
