<p align="center"><img src="../../docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>核心</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.zh-CN.md">组件库</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.zh-CN.md">终端查看器</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="../../docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="../../docs/i18n/README.ja.md">日本語</a> · <a href="../../docs/i18n/README.ko.md">한국어</a><br>
  <a href="../../docs/i18n/README.es.md">Español</a> · <a href="../../docs/i18n/README.fr.md">Français</a> · <a href="../../docs/i18n/README.de.md">Deutsch</a> · <a href="../../docs/i18n/README.pt-BR.md">Português</a> · <a href="../../docs/i18n/README.ru.md">Русский</a>
</p>

---

**让工程问题形成可执行、可复查的研发计划。**

Noema 是一套在本机运行的工程方法架构，通过模型上下文协议（MCP）提供服务。你和 AI 负责澄清意图、创造方案、确定哪些证据足以验收。Noema 查找能配合使用的方法，组织执行，记录每条结论的依据。

## 快速开始

准备好 Python 3.12、uv、Java 17 和 Codex CLI 后，克隆核心仓并安装锁定版本的依赖。

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

要使用官方组件库，把它克隆到核心仓的同级目录，注册一次服务即可。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>仅使用核心，从自己的知识开始</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

默认的本地库可以为空。用 `draft-component` 起草方法，再用 `publish` 登记到当前工程。

</details>

在你的工程目录开启新的 Codex 会话。接入组件库后，无需先安装领域求解器就可以试着问下面的问题。

> 用 Noema 查找能从加速度求轮周力的模型。小车在行驶中持续卸料，还能用这个模型吗？

这个纵向受力模型假设**质量恒定**。检索阶段就能发现这条边界。正式计算需要相应实现声明的运行环境。 [离线环境](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## 储能真的省钱吗？

> 请比较启用和停用储能时的电费。售电公司更正了结算价格，哪些工作需要重做？

两次运行采用同一个计费点。只改结算价时，Noema 可沿用已核查的两条功率轨迹，重新计算账单。调度价则会影响设备何时充放电，改动后需要重新仿真启用储能的轨迹。 [储能费用对照](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["目标"] --> P["候选路线"]
    K["方法与已有成果"] --> P
    P --> R["已核查的计划"] --> X["执行"] --> E["证据"]
    E -.-> K
```

组件既可独立解决问题，也可成为更大计划中的一步。语义说明知识的含义，关系决定它在当前情境中的角色，目标引导组合，证据限定结论的边界。

## 日常使用

| MCP 工具 | 用途 |
| --- | --- |
| `open-project` · `explore` | 打开工程，查找适用方法，识别还缺哪些输入。 |
| `advance` | 直接请求最终成果。改题时用 `base` 引用原回执，`change` 只给变化的条件。 |
| `inspect` | 追查实际工作、沿用的结果和未决问题。用 `current=true` 复核当前证据。 |
| `draft-goal` · `propose` · `check-plan` | 明确要求、比较路线并核查选定的调用序列。 |
| `run` · `resume` · `assess` | 执行已核查的计划，从检查点恢复，或评估固定案例。 |
| `draft-component` · `publish` · `admit` | 起草可复用知识，登记到工程，再审阅是否收录到共享库。 |

> [!NOTE]
> `completed` 表示运行结束。`accepted` 取决于提问方式。找到更便宜的可行方案，就足以回答“当前方案是否最优”，同时也说明“当前方案必须最优”这一要求未满足。

## 工程与移交

工程目录的 `.noema/` 保存工程身份与任务笔记。工作区按工程 UUID 分别存放图、执行和证据。用 `deliver` 移交实现及其依赖与许可。用 `export-bundle` 和 `import-bundle` 移交研究及其证据。

在核心仓中运行行为测试，并核对源码包、wheel 和安装后的 MCP 服务。

```bash
uv run --locked python -m tests
```

[架构](../../docs/architecture/README.md) · [MCP 接口](../../docs/architecture/local-interfaces.md) · [组件作者指南](../../docs/architecture/knowledge-and-reuse.md) · [证据与判断](../../docs/architecture/evidence-and-assessment.md) · [术语表](../../CONTEXT.md) · [测试](../../tests/README.md)
