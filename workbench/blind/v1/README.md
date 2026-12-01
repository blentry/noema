# 给外部 AI 的工程盲测

v1 有两道留出题。水浴采用新的水量、热损失和组成，电子秤更换梁截面、模量、应变计和载荷，其中 1137 g 高于 900 g 标定点。参与者领取一个任务的 brief 和 materials，只使用公开工具。模型、输入和评判范围分别见 [水浴任务](water-loop/brief.md) 和 [电子秤任务](beam-scale/brief.md)。

## 准备和记录

从仓库根目录运行，一次性工具和题库可用 `python3 scripts/setup-workbench.py install`、`python3 scripts/setup-workbench.py fetch` 准备。

```sh
.venv/bin/python -m workbench.blind.v1.session prepare .workbench-runs/blind-session --model '实际模型和版本'
```

准备程序为两题各建立一个完整实验库。每个工作区登记同一份组件库。准备程序按目标产物找到整机，使用卡片的包引用发起基准资格用例。每题的 `starting-snapshot.json` 固定参与者开始前已有的组件，`preparation.jsonl` 保存准备调用和判断。两道留出题有自己的材料，模型可以通过探索计划检查已有组件在这些新条件下是否工作。模型只接收 brief、材料和调用方式，评分表留给评测者。`session call` 将标准输入中的一条正式 JSON 请求发给相应工作区的 CLI，打印响应，并将这次调用写入 `calls.jsonl`。模型可以先查询内核支持的操作。

```sh
echo '{"action":"discover","mode":"describe","payload":{}}' |
  .venv/bin/python -m workbench.blind.v1.session call .workbench-runs/blind-session water-loop
```

第二题将最后一个参数改为 `beam-scale`。若使用自己的 MCP 客户端，也可连接这两个准备好的工作区，按同样的 JSONL 结构记录每条请求和完整响应。查询终态、整棵 trace 和 verdict 时分别使用协议要求的引用字段。保留运行目录中的原始对象文件和会话记录即可离线复核。

## 评分

```sh
.venv/bin/python -m workbench.blind.v1.score .workbench-runs/blind-session
```

每题分别报告工程交付、材料交接和组件复用。

- **发现与复用。** 记录第一次规划前是否检索到已有整机、是否实际选用预装定义，以及两题是否共享测量组件的固定摘要。这些数据用于比较工作量和复用方式。额外报告按动作划分的调用次数、失败请求、新发布定义数、具有相同接口的新定义数。接口相同只是一项重复实现的线索。
- **交接与反例。** 交接前的部分计划、等待记录、补件和最后成功必须属于同一执行。本次运行使用的材料原始字节必须与题面一致。三种故障必须落在预期的工程检查上。
- **工程交付。** 水浴按指定温度窗检查控制误差，独立复算焓差、开关决策，并在新的 PHREEQC 进程中核对离子守恒和饱和指数。电子秤将解析梁挠度和应变与两档有限元结果比较，通过独立桥路公式和 ADC 工程单位读数核对留出质量误差。评分器按交付物的登记类型查找工程材料，允许自建整机和自定调用名。两题都需读取本次运行的用途判断。

## 校准评分器

固定客户端以 MCP 完成相同工作流，可以校准题面和评分器。它生成的会话会写入 `actor=deterministic`，评分输出保留 `real_ai_evaluation=unrun`。真实 AI 盲测的调用和成绩另存一次新会话。

```sh
.venv/bin/python -m workbench.blind.v1.session calibrate .workbench-runs/blind-calibration
.venv/bin/python -m workbench.blind.v1.score .workbench-runs/blind-calibration
```

仓库另有冷链记录器项目及四轮交叉评测，使用有界时钟和丢样条件检验报警配置。泵站供水仍可作为后续留出场景，检验流量、能耗与水质。[冷链项目与交叉评测](../../../examples/cold-chain/README.md)
