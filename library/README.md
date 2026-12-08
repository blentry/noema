# 组件知识库

每个发布版本是一份本机可读的 JSON-LD 1.1 文档。要查一个组件，可以先打开它的版本文件，再沿图中的链接找到输入、承诺、源码和能检验这项承诺的用例。整个目录可以离线读取。[发布目录](kernal_library/knowledge/)

| 要查看的内容 | 入口 |
|---|---|
| 有限区间内的整数求解、形式检查和标定 | [整数组件](kernal_library/knowledge/math-solve_integer-1.0.0.jsonld) · [数学包](kernal_library/knowledge/package-math-1.0.0.jsonld) |
| NIST Misra1a 数据、拟合及其组合 | [统计包](kernal_library/knowledge/package-statistics-1.0.0.jsonld) · [原始数据](kernal_library/misra/Misra1a.dat) |
| 倒立摆、巡线和共享的传感器标定 | [机电包](kernal_library/knowledge/package-mechatronics-1.1.0.jsonld) · [反馈控制研发复核方法](kernal_library/knowledge/method-feedback-control-review-1.0.0.jsonld) |
| 温度点、温差、溶液质量基准和设备时钟转换 | [转换包](kernal_library/knowledge/package-transforms-1.0.0.jsonld) |
| 恒温水浴、电子秤及其电压采样链 | [循环水](kernal_library/knowledge/workbench-systems-water-1.0.0.jsonld) · [电子秤](kernal_library/knowledge/workbench-systems-scale-1.0.0.jsonld) · [共用电压采样](kernal_library/knowledge/workbench-mechatronics-measurement-1.0.0.jsonld) |
| 泵站排程、校舍供暖、废水中和和 LED 散热 | [四个工程资产](kernal_library/engineering_assets/README.md) |

## 修改或增加组件

保留组件原有 IRI，例如 `ncap://local.noema/water/pump_shift_dispatch`。每份文档的顶层 `@id` 固定一个命名图；水泵 1.0.2 的图名为 `ncap://local.noema/water/pump_shift_dispatch/version/1.0.2`。修改已经发布的知识时，为新版本分配新的图 IRI。下表的 `n:` 表示 `https://w3id.org/noema/`。

| 图上的关系 | 作者维护的内容 |
|---|---|
| `n:requires`、`n:provides` | 输入和输出概念的原始 IRI。`n:inputPort` 和 `n:outputPort` 规定函数参数名、量种、单位、角色、对象和字段。例如两个温度转换都读 `temperature`，其中的温度点与温差由端口分别声明。 |
| `n:version`、`n:scope` | 当前版本以及适用范围。范围列出固定材料或固定值、额外的模型假设及已知应拒绝的输入范围。 |
| `n:contract`、`n:requiresCheck` | 每条后置条件引用它的检查器，组件入口的控制流到达相应的检查状态。 |
| `n:entry`、`n:usesGraph` | 初始状态与固定的依赖图。组合中的 `n:Invoke` 命名子组件，各输入和输出分别绑定到本次调用的数据键。 |
| `n:evidence` | 逐个链接版本化的验收用例。每例保存目标、验证层级、固定输入、参考材料、独立检查器和预期结果。拒绝用例还记录失败阶段和代码。 |
| `prov:wasDerivedFrom`、`n:source` | 来源或可执行字节的 SHA-256 IRI。发布清单给出包内路径和校验和。 |

`n:FixedMaterialScope` 固定材料身份。`n:FixedValueScope` 固定相同端口描述下的 JSON 值。验证材料中的 `n:port` 描述实际交付的数据；它可以和组件要求的单位或角色不同，这种差异是规划期拒绝用例的一部分。四个工程资产的输入、独立参考与许可均随包分发。

## 加载及验证

工作区通过 `kernal_library.catalog.documents()` 取得 `(图 IRI, JSON-LD 字节)`，通过 `blobs()` 取得 `(urn:noema:blob:sha256:… , 原始字节)`。后者会核对 SHA-256。源码、相对导入的模块、执行参数和第三方包版本均由具体绑定声明；数据读取、子组件调用和检查也有各自的状态。[加载入口](kernal_library/catalog.py) · [文件清单](kernal_library/knowledge/resources-1.0.1.jsonld)

工作区的 `assess` 操作会读取固定输入和参考值，调用目标组件，再用独立检查器验证本次输出。预期在规划阶段拒绝的用例保留材料和端口条件，供规划器检验。可以在仓库根目录运行以下回归，它也会改变一份独立参考值，核对求解成功但参考不符时的判定。

```sh
uv run python -m unittest discover -s tests -p test_graph_library.py
```

## 计划的端口

计划按概念 IRI 接收输入和返回输出。单步骤和多步骤都用 `n:Invoke` 将这个键映射到 Python 函数的本地端口名。候选需要选择时，把返回的候选 IRI 作为 `plan(..., choice=候选IRI)` 提交，沿用同一份目标图。

在目标上用 `n:availablePort` 描述已有材料，用 `n:requiredPort` 描述所需产物。每个端口给出 `n:concept`、`n:portName` 和工程条件。已有的材料端口也可以直接通过 IRI 引用，在目标的 `n:usesGraph` 中固定它所在的版本图。例如温差用例保存了单位、温差角色、样品身份，以及 `/value` 的字段类型。若使用方限定了 `n:min` 和 `n:max`，供给端的范围必须落在这些界限内。[摄氏温差用例](kernal_library/knowledge/transforms-celsius_difference_to_kelvin-1.0.0.jsonld)

## 用同一个方法复核不同的反馈模型

搜索“反馈控制研发复核”可发现组件 `ncap://local.noema/mechatronics/method/feedback_control_review`。它接收传感器标定，交付经过检查的结果。流程先读取模型，再标定观测方向、计算轨迹、测量响应。每一步都要通过相应判据，最后再检查模型的响应是否满足验收条件。[共享流程](kernal_library/knowledge/workflow-feedback-control-review-1.0.0.jsonld)

下面是倒立摆复核目标的主体，使用发布文档中的 `@context`。将范围中的 `cartpole` 改为 `line_follower` 即可选择巡线模型。实际运行的输入按概念 IRI 传入，例如 `{"urn:noema:type:sensor_calibration":{"sign":1}}`。每个绑定分别固定模型资料、四个调用的组件版本和五项判据。[倒立摆绑定](kernal_library/knowledge/implementation-feedback-control-review-cartpole-1.0.0.jsonld) · [巡线绑定](kernal_library/knowledge/implementation-feedback-control-review-line-follower-1.0.0.jsonld)

```json
{
  "@id": "urn:example:review-pendulum",
  "@type": "Goal",
  "requires": {"@id": "urn:noema:type:reviewed_result"},
  "available": {"@id": "urn:noema:type:sensor_calibration"},
  "scope": {"@id": "ncap://local.noema/mechatronics/method/feedback_control_review/implementation/cartpole/version/1.0.0#scope"}
}
```

新增模型时，发布一份 `n:Implementation`，用 `n:componentGraph` 固定方法契约，用 `n:entry` 指向共享流程的 `#plant`。在绑定图中为四个调用状态填写 `n:invokes` 和 `n:usesGraph`，为各子目标声明产物端口，为五条 `n:Claim` 指定检查器。用模型专属的 `n:scope` 关联原始资料。测试中的第三种合成模型通过公开接口完成了发布、选取、成功交付和最终判据拒绝。[第三种模型示例](../tests/test_method_graph.py)
