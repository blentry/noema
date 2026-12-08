# BFO 在 Noema 中怎样参与规划

电子秤、一次称量和保存读数的文件各有一个身份。秤是一件物体，称量是发生过的过程，读数文件承载关于这次称量的信息。Noema 用 BFO 的类描述物体、性质和过程，用 IAO 描述信息内容。这些区分进入规划前的本体检查，也让作者能分别追问“文件描述谁”和“文件从哪次活动产生”。[ISO 21838-2 电子附件][iso] · [BFO 官方定义][bfo-text] · [IAO 发布件][iao]

## 组件、计划和运行各指什么

| 对象 | 核心图中的声明 | 对一次称量的含义 |
| --- | --- | --- |
| 组件、契约和端口 | `Component`、`Contract`、`Port` 属于 IAO 的信息内容实体 | “读取称量值”是一份可以复用的说明。端口描述它接收或交付的记录。 |
| 目标和计划 | `Goal` 属于 IAO 的目标规格，`Plan` 属于计划规格 | “要取得读数”和“按哪些步骤取得读数”都可以在实验前写下。 |
| 工作流执行 | `WorkflowRun` 同时属于 BFO 的过程和 PROV 的活动 | 同一计划执行两次会产生两次活动，各自记录实际输入和产物。 |
| 判定 | `Judgment` 属于 IAO 的信息内容实体和 PROV 的实体 | “这次检查通过”是一条能引用检查证据的结论。 |

领域作者可以给某台秤、某次采集和某份读数分别指定 IRI，用 IAO 的“关于”关系指明读数描述谁，用 PROV 的使用和生成关系追到读数怎样产生。模拟读数也可以有完整的来源链，沿链追到的是仿真运行。[Noema 核心图](../../src/kernal/datasets/ontology/noema-core.ttl) · [实验室扩展示例](../architecture/07-interfaces-and-packs.md) · [PROV-O](https://www.w3.org/TR/2013/REC-prov-o-20130430/)

## 规划使用哪些本体

工作区本地固定 BFO 2020、IAO `2022-11-07`、IOF Core `202603` 及其注解词表，另有 PROV-O、QUDT 选集、UCUM 和 Noema 核心图。IOF Core 的两条 OWL 导入分别指向 BFO 2020 和同一 IOF 发布版的 Annotation Vocabulary。加载器按锁文件校验源文件的 SHA-256、外部 OWL 文件声明的本体和版本 IRI，以及导入关系。[本地版本、图名和来源](../../src/kernal/datasets/ontology/lock.json) · [BFO 的 OWL 公理][bfo-owl] · [BFO 的 RDF/XML 文件][bfo-rdf] · [IOF Core 发布说明][iof]

1. **发布时查结构。** 新图进入工作区前接受 SHACL 检查。例如一个声明为目标的节点要给出至少一个 IRI 形式的所需产物。通过该检查的图仍可能与另一张本体图里的公理冲突。[本地形状](../../src/kernal/datasets/ontology/shapes.ttl) · [发布验证](../../src/kernal/validation.py)
2. **规划前查一致性。** 规划默认把目标图、除 SHACL 形状外的全部固定模块和可用的扩展本体一起分类。请求可用 `ontology_graphs` 选择扩展修订，固定模块仍参与检查。分类器核对所选图的导入，再将本地公理交给 HermiT。逻辑矛盾得到 `inconsistent`，缺失导入或超时得到 `unknown`。这两种结果都停止本次选路。[规划入口](../../src/kernal/api.py) · [离线分类](../../src/kernal/reasoning.py)
3. **选路时使用推导。** 分类一致后，规划器可使用命名类的子类、等价类和命名个体的类型，连同知识图、模型图一起寻找产物。例如扩展声明“质量参考记录”是“参考记录”的子类，前者就可以参加需要后者的候选匹配。计划的 `n:semanticBasis` 指向本次推理结果，可由此找到输入图、摘要和证据图。[计划与见证](../../src/kernal/route.py) · [结果字段](../../src/kernal/datasets/ontology/README.md)

## 哪些结论还需要别的依据

**互斥需要具体前提。** 若同一个体既被声明为持续体，又被声明为过程，把观测图和 BFO 图一起交给 HermiT，会得到不一致。仅选择观测图时，两个类名本身没有带入 BFO 的互斥公理。一个类也可能被定义得无法拥有任何实例，而整个本体仍一致；断言它有实例才会引出矛盾。[BFO 公理][bfo-owl] · [范围与互斥测试](../../tests/test_reasoning.py)

**漏填可以与公理相容。** OWL 采用开放世界语义。一份未写采集日期的读数可以和本体一致。交付必须有日期时，作者需要为该记录定义必填形状，或在工作流中设置检查。要查观测与 BFO 有无冲突，还须把观测图和相关本体一起交给 `classify`。[W3C OWL 2 Primer][owl] · [SHACL 推荐标准](https://www.w3.org/TR/shacl/)

**类型匹配之后还要核对工程条件。** 同一水样的初温 10 °C 对应 283.15 K，升温 10 °C 对应温差 10 K。接到初温端口时，还要检查量种、点值或差值角色、单位和对象身份。核对文件里的数值能证明这次读取符合预期；判断秤的准确度还需要独立测量、校准和误差界。[端口与路线](../architecture/04-planning-gaps-composition.md) · [检查与实物证据](../architecture/06-assurance-evidence.md)

[iso]: https://standards.iso.org/iso-iec/21838/-2/ed-1/en/
[bfo-text]: https://raw.githubusercontent.com/BFO-ontology/BFO-2020/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/BFO-2020-text.pdf
[bfo-owl]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.ofn
[bfo-rdf]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.owl
[iao]: https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl
[iof]: https://github.com/iofoundry/ontology/blob/Release_202603/core/README.md
[owl]: https://www.w3.org/TR/2012/REC-owl2-primer-20121211/
