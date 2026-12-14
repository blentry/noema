<h1 align="center">Noema</h1>

<p align="center"><strong>在本机把工程知识组合成可执行、可复查的研发路线。</strong></p>

<p align="center">
  <strong>核心</strong> ·
  <a href="https://github.com/blentry/noema-components">组件库</a> ·
  <a href="https://github.com/blentry/noema-tui">终端查看器设计</a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#工作方式">工作方式</a> ·
  <a href="docs/architecture/README.md">架构</a> ·
  <a href="docs/architecture/local-interfaces.md">MCP 接口</a> ·
  <a href="tests/README.md">测试</a>
</p>

在工程目录打开 Codex，告诉它你想解决的问题。你和 AI 负责澄清需求、提出方案、决定验收标准。Noema 通过本地 MCP 服务查找可用知识，核查组件能否配合，执行选定的路线，并记录每个结论的依据。

> 用 Noema 比较一下，这套储能装置启用后，电费真的比停用时低吗？先告诉我还缺哪些数据。

这个问题里，调度计划上的功率、逆变器允许的功率和电网实际收到的功率可能不同。要回答电费问题，需要用同一计费点的两条功率轨迹结算。[储能对照案例](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison)展示了这个区别如何改变结论。

> 刚才的运行方式不变，售电公司更正了结算价。需要重新仿真吗？

第一次只要账单。第二次只改结算价，Noema 可以找回已核查的运行轨迹，重新计费。改的是调度价，就还要重新计算启用储能的轨迹。每次推进都返回一份能继续使用的[工程回执](docs/architecture/local-interfaces.md)，记录本次问题、实际采用的依据和仍待决定的事项。

## 快速开始

需要 **Python 3.12**、**uv**、**Java 17** 和 **Codex CLI**。以下命令在 `noema` 仓库根目录执行。

```bash
uv sync --locked
```

选一种方式注册服务。核心可以独立使用，也可以直接读取同级目录中的官方组件库。

**使用官方组件库**

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>仅使用核心，从自己的工程知识开始</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

省略 `--library` 时使用本机默认库。库可以为空。用 `draft-component` 起草知识，`publish` 登记后即可在当前工程中使用。[组件制作指南](docs/architecture/knowledge-and-reuse.md)

</details>

在你的工程目录启动新的 Codex 会话。接入官方库后，可以用下面的问题验证检索，无需先安装领域求解器：

> 用 Noema 找一个能从加速度求轮周力的模型。它需要哪些参数？如果小车行驶中持续卸料，还能用吗？

应能找到纵向受力模型，并看到它要求**质量恒定**。计算需要相应实现声明的运行环境，详见[组件库离线说明](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)。

## 工作方式

```mermaid
flowchart LR
    G[工程目标] --> P[候选路线]
    K[组件与已有成果] --> P
    P -->|选择并核查| R[可执行计划]
    R --> X[运行与检查]
    X --> E[交付物与证据]
    E -->|核对适用范围| K
```

组件是一份带有适用条件和验证责任的知识。它可以独立完成一个目标，也可以成为另一条路线中的一步。多项工作可以交给同一个求解器，但每项主张仍需各自的依据。

同一问题可以经历多轮求证。以次日水价为例，专业方法可能已经证明某方案在价格达到 3 时最优。只问方案是否最优时，确认价格是否达到 3 就够了。要回答实际费用，还需确定具体价格。Noema 保留每条结论引用的条件、材料和检查记录。[持续求解与回执](docs/architecture/local-interfaces.md#工程回执)

| 你关心的问题 | 常用 MCP 工具 | 得到什么 |
| --- | --- | --- |
| 已经有哪些工作可以利用？ | `open-project` · `explore` | 工程笔记、候选方法、输入契约与缺口 |
| 能算到哪里？条件变了怎么办？ | `advance` | 结果、沿用的证据、待答问题和下一次可用的回执 |
| 想检查具体步骤？ | `inspect` · `draft-goal` · `propose` | 当时记录、当前依据和备选路线 |
| 选定方案能否执行？ | `check-plan` · `run` · `resume` | 固定的调用与绑定、运行记录和恢复点 |
| 哪些结论有证据支持？ | `assess` · `inspect` · `impact` | 逐项判断、适用范围、条件和变更影响 |
| 怎样留给下一次使用？ | `draft-component` · `publish` · `admit` | 可编辑的草稿、工程修订和独立的入库决定 |

> [!IMPORTANT]
> `ready` 表示可执行，`completed` 表示已完成，`accepted` 表示本次目标的验收结果。问“是否最优”时，找到一个更便宜的可行方案就是有效答案；要求“必须最优”时，同一反例会使验收失败。查看 `decisions`、`activities` 和 `claim_results` 可分别追查判定、实际工作和逐项凭据。[判定与活动](docs/architecture/inquiry.md)

## 工程与交付

工程目录的 `.noema/` 保存身份和任务笔记。个人工作区按工程 UUID 分别保存知识、计划、执行和证据。共享组件库提供正式收录的修订。

- **移交实现**：`deliver` 按声明还原入口、资源、依赖和许可。拿到文件不代表已经运行或验证。
- **移交研究结果**：`export-bundle` 和 `import-bundle` 传递固定修订、材料与证据，供另一个工程复核。
- **维护核心**：运行 `uv run --locked python -m tests`，检查行为、源代码包、wheel 和安装后的 MCP 服务。

[领域术语](CONTEXT.md) · [组合与选路](docs/architecture/planning-and-composition.md) · [执行与恢复](docs/architecture/execution-and-recovery.md) · [证据与判断](docs/architecture/evidence-and-assessment.md) · [文件库格式](docs/architecture/file-library.md)
