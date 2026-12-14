# 开放研究与有限工况

同一问题可以包含几份局部计划。作者可以把已检查的工作提炼成普通组件，重新选择一部分方法，也可以对几个具名方案逐一求解，核对它们能否覆盖指定工况。两种用途都经过原有的目标、计划、执行和证据接口。

## 从已核查的计划提炼

`draft-component` 接受 `spec`、`from_receipt` 或 `from_plan` 中的一项。`from_plan` 可以是一份计划 IRI，也可以是按执行依赖排列的计划 IRI 数组。`from_receipt` 核对回执中的 `plans` 与 `records.rounds` 后，读取每份 `ready` 计划的 `selectedRoute`。各轮步骤按计划顺序连续编号，从 0 开始。只有明确的 `execution`、`key` 引用才能连接不同计划的材料。

例如，一次研究先据 `urn:lab:input` 取得模型，再根据模型和固定校准值出报告。作者希望换模型方法和输入，保留报告算法与校准值。以下示例省略各工具共用的 `project_root`，回执 IRI 由第一次 `advance` 返回。

```json
{
  "from_receipt": "urn:noema:graph:receipt:example",
  "component": "urn:lab:produce-report",
  "version": "1",
  "open_facts": ["urn:lab:input"],
  "open_methods": [0]
}
```

| 参数 | 使用时要重新核查的内容 |
| --- | --- |
| `open_facts` | 按位置 IRI 重新供给。默认固定原始实值，组件内部的固定输入用内容寻址材料保存。 |
| `open_methods` | 按输出需要展开同一契约下的其他方法。仍须满足原来的实参关系、检查责任和约束。 |
| `open_implementations` | 固定组件及其声明修订，重新选择实现。所覆盖的逻辑责任仍要逐项匹配。 |
| `open_steps` | 显式移去指定步骤，将保留流程的输入边界交给调用者。单独使用这个选项时开放边界上的全部输入。不能移去必做活动或证明依赖。 |

检查草稿的 `plans`、`fixed`、`recheck`、`blocked` 和 `document`。提炼器会阻止同一位置被同时移除和重绑。跨计划结果重名时应分别具名。无法直接恢复的边界转换、未成立的资格前提等会列入 `blocked`，这类草稿没有执行入口。原执行只记录提炼来源。适用范围、组合结果的独立检验和在新工况的资格仍需审查。

`publish(kind="knowledge", document=...)` 后，其他组件可以按输出概念使用它。明确选择某个研究时，在目标对应交付上写 `requiredComponent` 和 `requiredGraph`。也可以在更大目标的 `adopt` 中明确采用研究修订，让其固定要求随目标展开。方法有多种可用选择时，按提案给出的真实调用选择并核查。

```json
{
  "request": "new-reading",
  "given": {"urn:lab:input": 8},
  "want": [{
    "concept": "urn:lab:report",
    "requiredComponent": "urn:lab:produce-report",
    "requiredGraph": "urn:lab:produce-report:1",
    "requireActivity": true
  }]
}
```

[提炼器](../../src/noema/extraction.py) 用组件的 `n:study` 保存开放位置、来源和固定责任，`n:derivedPlan` 记录原计划。固定部分使用普通 `Invoke`、`Data` 和连接。需重选的方法及其上游、必做活动、证明方法和联合实现留给本次规划器。检查计划时，沿实际连接反查来源，并把指定活动的交付派生要求绑定到本次执行键。整体实现可在一次调用内承担多项逻辑责任，计划和回执只记实际发生的调用。若一个既有流程需要特定假设或检查，隐式使用它的目标也必须满足这些要求。

## 有限工况

`explore` 可预览问题，`advance` 接受同一份 `study`。下例假设工程中已有一个经核查的纯模型，输入为预选控制参数和负载，输出含单位为 K 的误差。`meter` 是选择时获准观察到的读数。`load` 是求值所需的工况事实。

```json
{
  "request": "two-loads",
  "want": ["urn:lab:performance"],
  "study": {
    "choice": "urn:lab:controller",
    "scenarios": [
      {"name": "urn:lab:low", "given": {"urn:lab:load": 1, "urn:lab:meter": 1}, "available": ["urn:lab:meter"]},
      {"name": "urn:lab:high", "given": {"urn:lab:load": 4, "urn:lab:meter": 4}, "available": ["urn:lab:meter"]}
    ],
    "options": [
      {"name": "urn:lab:first", "given": {"urn:lab:controller": 1}},
      {"name": "urn:lab:second", "given": {"urn:lab:controller": 4}}
    ],
    "depends_on": ["urn:lab:meter"],
    "metrics": [{"name": "urn:lab:error", "output": "urn:lab:performance", "pointer": "/error", "unitCode": "K", "max": 1}]
  }
}
```

`options` 中每项都绑定同一个具名位置，可以给实值，或引用已检查的 `execution` 和 `key`。同一方案只声明一次。公共 `given`、工况事实和方案位置互不覆盖。默认最多比较三个方案，`study.limit` 可显式调整。各题共享整个请求的搜索、步数、动作和时间预算。

[工况展开](../../src/noema/studies.py) 按声明顺序逐工况、逐方案生成普通单题。每份目标的 `n:study` 固定方案、工况和实参摘要。度量的 `output` 指目标位置，`pointer` 选取数值，空指针表示输出本身。计划核查单位，并沿实际连接确认度量使用了指定方案。自动对照只运行可独立核查的纯计算。`min` 和 `max` 均包含端点。没有给定上下限时保留各项结果，`verdict` 为 `null`，不作排名。

| 返回字段 | 判定范围 |
| --- | --- |
| `shared` | 存在一个固定方案同时覆盖所有指定工况。 |
| `per_scenario` | 每个工况至少有一个合格方案，允许分别选取。 |
| `adjustable` | 同一可观察信息下的工况必须共用合格方案，按信息组分别求交集。 |

`depends_on` 只能引用各工况都列入 `available` 的具名实值，缺省为空。信息组按这些位置上的实值区分。即使工况不同，同一读数也不能用事后标签分开。顶层 `study.verdict` 使用 `adjustable` 的结论。未运行、检查失败、证据有条件或数值缺失的行保留 `unknown`，`remaining` 给出未核实行号。`accepted=true` 表示比较已得到充分核验，包括明确反驳共有方案存在性的情况。

`inspect(receipt=..., view="records")` 可核对 `request`、`rounds` 及 `study`。每行保留实际计划、执行、指标数值、单位和限值核对结果。同一请求重试取回原回执。比较结论只适用于列出的工况和方案。

## 热泵复验

在组件仓运行下列命令，`NOEMA_RUNTIME` 指向已安装建筑仿真环境的目录。

```sh
../noema/.venv/bin/python -B tools/compare_policies.py /tmp/policy-comparison --library /path/to/library
```

不传 `--library` 时只在新工程登记作者草稿。脚本先固定 IFC 内容，核对两个策略的源码摘要、各自的案例资格、求解所用实现和轨迹。受控读取及资格材料导出在 `preparations/evidence/`。四个纯计算子题以原 `execution` 和 `key` 取得仿真轨迹，独立按 900 秒步长重算电耗和占用时段的舒适度积分。比较证据在 `comparison/policies/evidence/`，摘要在 `comparison.json`。

| 工况 | 比例策略，kWh / K·h | 阈值策略，kWh / K·h | 同时满足 38.5 kWh 与 18 K·h 上限 |
| --- | --- | --- | --- |
| 正常反馈 | 31.355 / 20.069 | 38.016 / 12.846 | 阈值 |
| 时钟故障 | 35.780 / 17.227 | 38.922 / 12.846 | 比例 |

由此可知这两种策略各自在一个工况合格，没有一种能同时覆盖两种工况。允许按工况选取的结论以事前已知工况为前提。模拟使用固定天气和单日时窗，未证明真实设备能预知故障或在其他天气下也合格。
