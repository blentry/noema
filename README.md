# Noema 本地研发内核

把想交付的结果、手头的材料和验收条件写进一个项目目录。Noema 从个人库和项目源码里找能产出这些结果的步骤，尝试接线与参数，并保存每条结论的依据。缺少能力时，它会指出哪个输入需要补齐。你或外部 AI 可以交一份本机代码，接着同一次任务做下去。

例如，冷链记录器把摄氏度与开尔文统一起来，再把设备 tick 换成 UTC 秒。给定的记录能证明第 20 秒当时已越温，中间缺少三次采样，连续越温 45 秒仍然未知。为下一趟运输选择采样周期则有另一套验收条件，包括时钟最慢速度、丢包、报警延迟和成本。[完整题面与留出评测](examples/cold-chain/README.md)

## 第一次运行

从仓库根目录使用 Python 3.12，安装依赖并运行冷链项目。验收程序为 CLI 和 MCP 各复制一份项目，完成补件、恢复、检查和普通 Python 对照。它会打印含完整报告的本机路径。

```sh
uv sync --locked
uv run python scripts/accept_projects.py --transport both
```

项目目录中，`project.json` 声明目标产物、材料、候选步骤、参数、判据和预算。文件路径相对项目目录解释。项目局部源码可以直接使用，库内组件按接口查找，也可以在步骤里给出稳定 ID。首次打开工作区会登记内置组件。第一条命令预览计划，会指出缺少断采检测的位置。第二条命令列出库中已发布的组件。

```sh
echo '{"payload":{"project":"examples/cold-chain"}}' | uv run kernal --workspace /tmp/noema-demo plan
echo '{"mode":"list","payload":{}}' | uv run kernal --workspace /tmp/noema-demo discover
```

使用 `--input request.json` 时，请求中项目目录的相对路径从该请求文件所在目录起算。省略 `--workspace` 时使用当前目录的 `.kernal/`。用 `uv run kernal-mcp --workspace /tmp/noema-demo` 启动同一套工具的 MCP stdio 服务。

## 从项目到结果

| 动作 | 用途 |
|---|---|
| `plan`、`run` | 预览路线和缺口，或启动一次项目执行并取得 `project_ref` |
| `submit`、`resume` | 补交具名材料、步骤或检查并写回工程目录，继续同一次执行，必要时增加预算 |
| `inspect` | 用 `projection=project` 查看已尝试的路线、产物、剩余预算与逐项判断，用 `artifact` 读取产物字节 |
| `discover` | 用 `waiting` 找回待处理任务，用 `list` 或 `search` 浏览、分页或按产物查组件 |
| `register` | 发布可复用定义和工程包，检验包内组件资格 |

写请求使用 `request_key`，格式为 `sha256:` 加 64 位十六进制。同一请求重试沿用原键，每个新操作使用新键。登记到库中的版本供以后的项目发现。局部步骤可以先在本项目中使用。科研结论按产物记录，`conditional` 带所需前提，`unknown` 给出还需补什么证据。[项目清单](src/kernal/schemas/project.schema.json) · [操作与输入输出](docs/architecture/08-protocol-api.md) · [组件作者入口](library/README.md)

## 验收与证据

| 目的 | 命令 |
|---|---|
| 快速检查协议、数值运算和适用域 | `uv run python scripts/test.py fast` |
| 内核回归以及 CLI、MCP 的端到端使用 | `uv run python scripts/test.py core` |
| 工程领域的项目验收、工具自检和跨项目复用 | `uv run --group lab python scripts/test.py engineering` |
| 代码检查和模块依赖检查 | `uv run ruff check .` 和 `uv run lint-imports` |
| 从仓库外安装 wheel、运行 CLI 与 MCP，再从源码发行包自检工作台 | `uv run python scripts/verify_distribution.py` |

工程测试和发行物检查需要下节的本机工具与资料。单独运行 `uv run --group lab python scripts/accept_library_projects.py` 可从全库翻页发现组件，核对数学、标定、数值复现、控制、水浴和电子秤项目的独立参考。测试入口会列出缺失条件，并把跳过必需用例视为未完成。

验收脚本通过 CLI 和 MCP 分别从空库运行倒立摆、巡线小车和 NIST Misra1a。它在两个项目中核对共享组件的版本，提交标定后继续运行，并检查反转传感方向时能否检出失败。控制仿真说明模型在给定初值和参数下的行为。Misra1a 检查指定数据集的数值复现。实物性能需要测量证据。[示例目标和材料](examples/science/) · [架构](docs/architecture/README.md) · [工程实验与调研原件](docs/research/2026-11-23-noema-capability-library-architecture/evidence/README.md)


## 纯软件工程工作台

从源码仓库或解压的源码发行包根目录运行 `python3 scripts/setup-workbench.py install`。这会安装 WSL 中的工具并准备锁定的 Python 工具链。`fetch` 下载带摘要和来源的专业参考数据；`doctor` 对工具链和基准运行已知答案的检查；`run` 经正式 CLI 和 MCP 执行恒温循环水装置、悬臂梁电子秤、材料交接、反例和组件复用场景。报告与各传输工作区保存在 `.workbench-runs/` 的独立运行目录下，也可用 `--output` 指定目录。组件源码、场景和题库清单维护在本仓库，大型第三方原件存入本机缓存。

```sh
python3 scripts/setup-workbench.py install
python3 scripts/setup-workbench.py fetch
python3 scripts/setup-workbench.py doctor
python3 scripts/setup-workbench.py run --transport both
```

工作台的场景、软件位置和报告结构见[运行指南](workbench/README.md)。题库来源、许可与独立判分方式见 [workbench/benchmarks](workbench/benchmarks/README.md)。两份留出任务附独立评分器，真实 AI 盲测等待实际调用记录。[盲测任务包](workbench/blind/v1/README.md)
