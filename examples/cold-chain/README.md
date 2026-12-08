# 冷链记录器

一次运输的记录窗为 0–60 秒，每 10 个 tick 应有一条记录。原始记录标明模拟探头和设备时钟的 ID，时钟锚点标明同一时钟。每条温度记录还标明其单位，时钟锚点把 0 tick 固定在 UTC 0 秒。传感器绝对误差不超过 0.20 °C。先判断哪些实测时刻能确定真温严格超过 8 °C，列出缺少的 tick，并判断资料能否证明真温连续超温至少 45 秒。

下一趟运输可以选 15、20 或 30 tick 的采样周期，每趟成本依次为 4、3 和 2。每 tick 最长 1.05 秒，最多连续丢失一次采样，成功采样到报警最多 5 秒，记录窗覆盖事件两端。报警条件是测量值减去硬误差后仍严格大于 8 °C。真温严格高于 8.4 °C 并持续至少 45 秒的事件，须在其开始后 50 秒内报警。在这些条件下，选择满足要求的最低成本配置。

从仓库根目录运行准备命令。它将分析代码、转换函数、独立检查器和留出时间线按内容摘要存入工作区，发布 `project.json` 知识图与 `goal.json` 目标图，然后输出计划。

```sh
.venv/bin/python scripts/accept_projects.py /tmp/cold-chain --transport cli
```

计划就绪后，`run` 请求使用返回的 `plan_graph`、一个新的执行 IRI 和 `inputs`。其中 `urn:noema:cold-chain:raw`、`urn:noema:cold-chain:anchor`、`urn:noema:cold-chain:spec` 分别取 readings.json、clock.json、policy.json 的 JSON 内容。流程先等待断采分析。missing.py 提供可复核的计算方法。用 `resume` 传回同一计划和执行 IRI，在 `answer.request` 填入等待请求 IRI，在 `answer.value` 填入缺失 tick 的数组。执行结果的 `data` 中，`urn:noema:cold-chain:history` 和 `urn:noema:cold-chain:configuration` 是交付物，`judgment` 指向执行图内的判断。

配置计算遍历 task.json 的候选周期和成本，保留满足报警条件的候选并取最低成本。独立检查器从原始记录复算历史区间、报警时限和留出事件。留出时间线经 `Data` 状态送给检查器。普通 Python 对照使用 direct.py，分别记录候选和成本。重新验证经调参的规则需要新的独立时间线。

连续越温按包含起点和终点的时间段判定。若每个可容纳该时长的窗内区间都含一次确定安全的采样，历史判断为 `refuted`。其余情况根据现有点测量保留 `unknown`。

## 比较实际作答成本

每轮有首次作答和复用两个阶段。首次作答顺序为 A/Noema、B/Python、A/Python、B/Noema，每轮开始时使用同一模型版本的新会话。首次交付后，同一个会话领取另一变体，沿用刚交付的工程。B 改变记录起点、温度单位分布和事件时限。参与者领取题面、原始材料和相同的库函数，独立留出时间线供评分使用。

```sh
.venv/bin/python examples/cold-chain/crossover.py prepare /tmp/cold-chain-comparison
.venv/bin/python examples/cold-chain/crossover.py score /tmp/cold-chain-comparison
```

例如第 1 轮在 `1/` 填写首次结果，在 `1/reuse/` 填写复用结果。每个阶段交付 `outputs.json`、实际互动的 `transcript.jsonl` 和 `record.json`。把首次交付的可运行文件归档为 `1/solution.tar`，复用时记录所用压缩包的 SHA-256。两个阶段使用相同的参与者和会话标识。独立作答填写 `participation=independent`，参与过实现或知道参考答案的作者填写 `implementation_participant`。

分别记录编写、执行等待、返工以及实际工具调用数。三段时间互斥，无法观测时保留 null。评分表按阶段列出独立判分、用时合计、返工用时、调用数和原始会话摘要。没有会话的阶段保持 `unmeasured`。两阶段的工况和操作起点不同，单个配对的耗时只描述该次操作。

## 作答成本观测

以下是改用原生图协议前的历史观测。2026 年 12 月 1 日的四轮首次独立 AI 会话均通过同一评分器。下表取各会话记录的编写、执行和返工总时长，四舍五入到秒。

| 题目 | Noema | 直接 Python |
|---|---:|---:|
| A | 711 秒 | 128 秒 |
| B | 484 秒 | 63 秒 |

Noema 两轮在探头、时钟和端口的表达上分别花了 508 秒和 293 秒返工。A 题的 Noema 工程缺少项目内独立检查器，内核返回 `partial`，外部评分器验收了产物。表中采用独立重做的会话，预备会话曾接触部分答案。计时包括查资料和部分等待时间，样本只覆盖这两个变体的首次作答。

一次参与实现的 Codex 会话用正式 CLI 在空工作区交付 A，把补件后的工程归档并用于 B。在这次操作中，首次交付调用 6 次，CLI 等待合计 21.985 秒。复用时调用 4 次，等待 7.949 秒。首次补交了一份已写好的断采函数，复用时无需补件。两个产物各自通过四项工程评分。计时只覆盖调用等待及复制、归档等文件操作，全程使用已有源码。独立作者从题面编写实现、理解契约和返工的耗时需要单独采集。
