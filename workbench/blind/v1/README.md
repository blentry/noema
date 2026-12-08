# 工程盲测

每个参与者领取一份题面和材料。水浴有慢采样和电荷不平衡两个负例。称重任务用零点和 900 g 标定，另有反接桥路负例。几何、载荷、采样时钟、离子组成以及评分程序保存在本目录。

```sh
.venv/bin/python -m workbench.blind.v1.session prepare /tmp/blind --model '模型和版本'
echo '{"action":"discover","output":"urn:noema:type:water_loop_report"}' |
  .venv/bin/python -m workbench.blind.v1.session call /tmp/blind water-loop
```

准备程序为每题建立一个工作区，保存 `starting-catalog.json` 和单独的准备记录。参与者通过 `session call` 向 CLI 发送请求，也可在同一工作区使用 MCP，把每次调用的完整 `request`、`response` 保存到该题的 `calls.jsonl`。每个变体使用独立的执行 IRI。执行初始数据以输入概念 IRI 为键；题面的材料名与 IRI 对照见对应 scenario.json 的 `input_concepts`。

补料流程需要在调用整机前放置一个 `External` 状态，`resultKey` 填题目要求保留的材料名。用 `publish` 发布包含该状态、整机 `Invoke` 和所用组件版本 `usesGraph` 的知识图，再发布并规划目标。`run` 返回等待请求的 IRI。以同一个 `plan`、`execution` 和 `answer={"request":"…","value":…}` 调用 `resume`。每份答复、输入内容和最终判断均可从执行图复核。参与者自建的组件应声明输入输出概念和状态的端口绑定，供评分器追溯产物。

```sh
.venv/bin/python -m workbench.blind.v1.score /tmp/blind
```

评分器把调用与执行图核对，按固定材料的 JSON 值识别正常和故障工况，报告材料原文件的 SHA-256。它从实际发生的状态事件和固定版本依赖追踪输出，独立复算温度、能量、石膏饱和度或梁挠度、桥路电压、ADC 标定。两题都结束后还报告实际采用的共享测量组件。空会话保留为未测，缺失或不一致的证据会产生不完整结果。水浴独立复算需要本地 CoolProp 和 PHREEQC。

[水浴题面](water-loop/brief.md) · [电子秤题面](beam-scale/brief.md)
