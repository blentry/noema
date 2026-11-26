# 给外部 AI 的工程盲测

v1 有两道留出题。水浴采用新的水量、热损失和组成，电子秤更换梁截面、模量、应变计和载荷，其中 1137 g 高于 900 g 标定点。参与者领取一个任务的 brief 和 materials，只使用公开工具。模型、输入和评判范围分别见 [水浴任务](water-loop/brief.md) 和 [电子秤任务](beam-scale/brief.md)。

## 准备和记录

从仓库根目录运行，一次性工具和题库可用 `python3 scripts/setup-workbench.py install`、`python3 scripts/setup-workbench.py fetch` 准备。

```sh
.venv/bin/python workbench/blind/v1/session.py prepare .workbench-runs/blind-session --model '实际模型和版本'
```

准备程序为两题各建立一个完整实验库。它把工具环境写入实验目录，并将运营者登记已有组件的调用保存为每题的 `preparation.jsonl`。模型只接收 brief、材料和调用方式，评分表留给评测者。使用 `session.py call` 可将标准输入的一条正式 JSON 请求发给相应工作区的真实 CLI，打印同一响应，同时在 `calls.jsonl` 中记录请求和响应；执行路径与本机工具环境自动就绪。例如，模型的首个调用可以是：

```sh
echo '{"action":"discover","mode":"describe","payload":{}}' |
  .venv/bin/python workbench/blind/v1/session.py call .workbench-runs/blind-session water-loop
```

第二题将最后一个参数改为 `beam-scale`。若使用自己的 MCP 客户端，也可连接这两个准备好的工作区，按同样的 JSONL 结构记录每条请求和完整响应。查询终态、整棵 trace 和 verdict 时分别使用协议要求的引用字段。保留运行目录中的原始对象文件和会话记录即可离线复核。

## 评分

```sh
.venv/bin/python workbench/blind/v1/score.py .workbench-runs/blind-session
```

每题同时考察三个方面：

- **发现与复用。** 是否在第一次规划前检索到已有整机；是否实际选用预装定义；两题共享测量组件的固定摘要是否一致。额外报告按动作划分的调用次数、失败请求、新发布定义数、具有相同接口的新定义数。接口相同只是一项重复实现的线索。
- **交接与反例。** 交接前的部分计划、等待记录、补件和最后成功必须属于同一执行。本次运行使用的材料原始字节必须与题面一致。三种故障必须落在预期的工程检查上。
- **工程交付。** 水浴按指定温度窗检查控制误差，独立复算焓差、开关决策，并在新的 PHREEQC 进程中核对离子守恒和饱和指数。电子秤将解析梁挠度和应变与两档有限元结果比较，通过独立桥路公式和 ADC 工程单位读数核对留出质量误差。两题都需读取本次运行的用途判断。

## 校准评分器

固定客户端以 MCP 完成相同工作流，可以校准题面和评分器。它生成的会话会写入 `actor=deterministic`，评分输出保留 `real_ai_evaluation=unrun`。真实 AI 盲测的调用和成绩另存一次新会话。

```sh
.venv/bin/python workbench/blind/v1/session.py calibrate .workbench-runs/blind-calibration
.venv/bin/python workbench/blind/v1/score.py .workbench-runs/blind-calibration
```

后续留出场景可以选择冷链记录仪（温度与采样时钟漂移）和泵站供水（流量、能耗与水质），继续检验前两题积累的测量、时间序列和化学物性组件。
