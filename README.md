# Noema

在工程目录打开 Codex，说出“用 Noema”和你想解决的问题。你可以从一个模糊的目标开始，比如“用 Noema，帮我看看这套装置为什么抖”。Codex 会读工程和相关任务笔记，查已有组件，先完成有依据的工作。涉及设计取舍时，它会与你商定判据。

## 首次接入

在 Noema 仓库目录运行下面的命令。需要 Python 3.12、uv 和 Java 17。

```bash
uv sync --locked
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

然后在你的工程目录启动新的 Codex 会话。工程身份与任务笔记放在工程的 `.noema/`，跟着目录一起移动。多个工程共用个人工作区与组件文件库。工作区保存计划、执行和证据。组件由作者提供，文件库可以从空清单开始，也可以使用已有目录。

## 三项内核职责

| 职责 | 作者能用它回答什么 |
| --- | --- |
| **知识工作区** | 库里已有哪份组件能满足需求？检索、预览并记录作者的复用或发布决定，按版本和文件摘要保存主张、实现、来源及适用边界。 |
| **核查路线** | 这些具体修订能按给定顺序完成目标吗？`propose` 找候选，`check-plan` 核查作者或外部 AI 选择的调用及端口绑定；需要时另查给定范围内的最优性。 |
| **执行与证据** | 这次实际执行了什么，又能支持哪项主张？`run` 执行已核查计划并保存检查、产物和回执；`assess` 用固定用例评估指定范围。结果及其依据可以打成离线包移交。 |

作者或外部 AI 负责把实际需求写成目标，选择组件的边界并提供领域判据。机器可以查图中的类型、单位、端口、资源和检查记录。证据不足时，已核查的可行路线可以用于探索；结果的 `unverified` 保留具体缺口。[组件作者指南](docs/architecture/knowledge-and-reuse.md) · [路线核查](docs/architecture/planning-and-composition.md)

## 本机开发

```bash
uv run --locked python -m tests
```

[架构总览](docs/architecture/README.md) · [本机 MCP 接口](docs/architecture/local-interfaces.md) · [组件文件库规范](docs/architecture/file-library.md) · [领域术语](CONTEXT.md) · [测试组织与运行](tests/README.md)
