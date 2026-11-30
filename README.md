# noema · Noema 本地研发内核

外部 AI 将需求整理成有输入、产物和验收条件的 Goal。kernal 在本机库中查找 Component，检查它们能否组合，执行计算，并记录这次结论适用的范围。一个组件可以提供数据、运行一段本机代码，也可以引用多个子组件。

例如倒立摆和巡线小车都需要知道传感器的正方向。两个项目共享同一份标定组件，各自使用自己的动力学模型和验收条件。运行缺少标定时会停下来等文件；收到文件后可从已完成的调用继续。

## 第一次运行

在 Python 3.12 环境中安装依赖。首次调用会在指定目录建立 SQLite 库、材料目录和完整的组件目录。省略 `--workspace` 时使用当前目录下的 `.kernal/`。

```sh
uv sync --locked
echo '{"mode":"describe","payload":{}}' | uv run kernal --workspace /tmp/noema-demo discover
echo '{"mode":"search","payload":{"output_type":"urn:noema:type:cartpole_report"}}' | uv run kernal --workspace /tmp/noema-demo discover
```

调用方可以先按目标产物查找，再按返回的 `ref` 展开组件或分页。命令行通过标准输入或 `--input 文件.json` 读取请求。执行 `uv run kernal-mcp --workspace /tmp/noema-demo` 可在同一工作区启动 MCP stdio 服务。CLI 的子命令和 MCP 的工具名相同。

## 找到或添加组件

作者在顶层 `library/` 维护一项能力的实现、规格、材料和检查器。名称与分类由组件声明，工程包显式固定成员。搜索使用登记后的索引，工作台通过同一套公开接口使用组件。[组件库作者入口](library/README.md)

## 从目标到结果

| 动作 | 何时使用 |
|---|---|
| `discover` | 浏览分类、按产物或词语查找、读组件全文、找回最近的运行 |
| `check` | 校验目标或组件草案，生成计划和缺口、修订目标或运行包的资格验收 |
| `freeze` | 固定这次选用的版本、输入和计算预算 |
| `run` | 开始或继续一次运行，取得运行引用 |
| `submit` | 导入本地文件，或把材料交给等待中的步骤 |
| `inspect` | 读状态、轨迹、判断、产物、资格依据、变更影响和实际用途 |
| `register` | 把检查过的组件登记到个人库，登记领域包，或撤回版本 |

写请求的 `request_key` 使用 `sha256:` 加 64 位十六进制。发起新的操作时生成新键，重发同一次操作时沿用原键。正式协议提供每个动作的请求和响应结构。[协议说明](docs/architecture/08-protocol-api.md) · [机器可读契约](src/kernal/schemas/protocol.schema.json)

首次打开会登记组件定义、材料和验收用例。检索卡片展示检查状态以及可运行的 `qualification.package_refs`。向 `check(mode=qualify)` 提交包引用后，内核才运行该包的验收。普通规划按本次输入核对资格，试用其他工况时可显式探索。[组件库治理](docs/architecture/10-library-governance.md)

## 验收与证据

| 目的 | 命令 |
|---|---|
| 快速检查协议、数值运算和适用域 | `uv run python scripts/test.py fast` |
| 内核回归以及 CLI、MCP 的端到端使用 | `uv run python scripts/test.py core` |
| 完整工程测试、工具自检和双项目复用 | `uv run --group lab python scripts/test.py engineering` |
| 代码检查和模块依赖检查 | `uv run ruff check .` 和 `uv run lint-imports` |
| 从仓库外安装 wheel、运行 CLI 与 MCP，再从源码发行包自检工作台 | `uv run python scripts/verify_distribution.py` |

工程测试和发行物检查需要下节的本机工具与资料。测试入口会列出缺失条件，并把跳过必需用例视为未完成。

验收脚本通过 CLI 和 MCP 分别从空库运行倒立摆、巡线小车和 NIST Misra1a。它在两个项目中核对共享组件的版本，提交标定后继续运行，并检查反转传感方向时能否检出失败。控制仿真说明模型在给定初值和参数下的行为。Misra1a 检查指定数据集的数值复现。实物性能需要测量证据。[示例目标和材料](examples/science/) · [架构](docs/architecture/README.md) · [工程实验与调研原件](docs/research/2026-11-23-noema-capability-library-architecture/evidence/README.md)


## 纯软件工程工作台

从源码仓库或解压的源码发行包根目录运行 `python3 scripts/setup-workbench.py install`。这会安装 WSL 中的工具并准备锁定的 Python 工具链。`fetch` 下载带摘要和来源的专业参考数据；`doctor` 对工具链和基准运行已知答案的检查；`run` 经正式 CLI 和 MCP 执行恒温循环水装置、悬臂梁电子秤、材料交接、反例和组件复用场景。报告与各传输工作区保存在`.workbench-runs/` 的独立运行目录下，也可用 `--output` 指定目录。组件源码、场景和题库清单维护在本仓库，大型第三方原件存入本机缓存。

```sh
python3 scripts/setup-workbench.py install
python3 scripts/setup-workbench.py fetch
python3 scripts/setup-workbench.py doctor
python3 scripts/setup-workbench.py run --transport both
```

工作台的场景、软件位置和报告结构见[运行指南](workbench/README.md)。题库来源、许可与独立判分方式见 [workbench/benchmarks](workbench/benchmarks/README.md)。两份留出任务附独立评分器，真实 AI 盲测等待实际调用记录。[盲测任务包](workbench/blind/v1/README.md)
