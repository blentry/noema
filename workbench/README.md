# 本地工程工作台

循环水和电子秤各有一份原始输入、故障材料和 JSON-LD 目标图。两套系统都使用已发布的数字测量组件。目标图通过 `requires` 指定产物概念，通过 `available` 声明输入概念，通过 `requiresCheck` 指定工程检查。实际测量值单独保存在材料文件中。

在源码仓库或解压的源码发行包中，用一个新目录保存准备记录。

```sh
.venv/bin/python scripts/setup-workbench.py plan --scenario water --transport both --output /tmp/water-plans
```

每种传输有独立的工作区和 `calls.jsonl`。记录保留完整请求和响应。结果包含按产物概念检索、按固定措辞检索以及规划结果。检索候选给出组件和版本图的 IRI。规划候选保留输入匹配、证据和依赖图，可以据此比较两个系统选择的测量组件。计划状态只说明能否连接组件，运行判断需要单独的执行记录。

| 场景 | 独立判据和故障材料 |
|---|---|
| 恒温循环水 | 用采样网格、开关轨迹、焓差和元素守恒检查温控与溶液平衡。延长采样周期与不可达设定点用于检验稳态误差。 |
| 悬臂梁电子秤 | 按两档网格、梁挠度、桥路公式和 ADC 码复核克数。反向载荷、反接桥路和过薄的梁分别检验符号、极性和小挠度假设。 |

`scenarios/*/scenario.json` 标明原始文件、补料项、替换文件和预期失败的检查。需要单独重放实验时，用 `scripts/setup-workbench.py run --scenario scale --transport cli`。该入口先请求留出的材料，在同一执行中补齐，再逐一检查故障工况的失败状态和检查 IRI。普通测试读取固定材料验证评分逻辑。第三方工具与参考题库的安装、资料下载和已知答案校验分别使用 `install`、`fetch`、`doctor`。发行验证使用 `.venv/bin/python scripts/test.py wheel`。

[专业基准](benchmarks/README.md) · [独立会话与评分](blind/v1/README.md) · [冷链实验](../examples/cold-chain/README.md)
