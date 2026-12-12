# BFO 在 Noema 中怎样参与规划

电子秤、一次称量和保存读数的文件各有一个身份。秤是一件物体，称量是发生过的过程，读数文件承载关于这次称量的信息。Noema 用 BFO 的类描述物体、性质和过程，用 IAO 描述信息内容。这些区分进入规划前的本体检查，也让作者能分别追问“文件描述谁”和“文件从哪次活动产生”。[ISO 21838-2 电子附件][iso] · [BFO 官方定义][bfo-text] · [IAO 发布件][iao]

## 组件、计划和运行各指什么

| 对象 | 核心图中的声明 | 对一次称量的含义 |
| --- | --- | --- |
| 组件、主张和端口 | `Component`、`Claim`、`Port` 属于 IAO 的信息内容实体 | “读取称量值”是一份可复用的知识贡献。主张说明要支持的陈述，端口描述它接收或交付的记录。 |
| 目标和计划 | `Goal` 属于 IAO 的目标规格，`Plan` 属于计划规格 | “要取得读数”和“按哪些步骤取得读数”都可以在实验前写下。 |
| 工作流执行 | `WorkflowRun` 同时属于 BFO 的过程和 PROV 的活动 | 同一计划执行两次会产生两次活动，各自记录实际输入和产物。 |
| 判断 | `Judgment` 属于 IAO 的信息内容实体和 PROV 的实体 | “这次检查通过”是一条能引用检查证据的结论。 |

领域作者可以给某台秤、某次采集和某份读数分别指定 IRI。IAO 的“关于”关系用于说明读数描述的对象。PROV 的使用和生成关系用于追踪读数的来源。模拟读数也有来源链，沿链可以追到仿真运行。[Noema 核心图](../../src/noema/datasets/ontology/noema-core.ttl) · [领域本体扩展示例](../architecture/ontology-and-interoperability.md) · [PROV-O](https://www.w3.org/TR/2013/REC-prov-o-20130430/)

## 规划使用哪些本体

工作区会安装并校验 BFO 2020、IAO `2022-11-07`、IOF Core `202603` 及其注解词表、PROV-O、QUDT、UCUM 和 Noema 本体文件。安装一个文件不等于每次检查都会使用它。分类的基础范围固定为 BFO、IAO、PROV-O 和 Noema 核心。IOF、Noema 工程词汇、验证器词汇、QUDT 和 UCUM 属于可选领域图，须由调用明确选择，或从已选图的 OWL 导入进入本次范围。IOF Core 的两条 OWL 导入分别指向 BFO 2020 和同一 IOF 发布版的 Annotation Vocabulary。加载器按锁文件校验 SHA-256、本体与版本 IRI 及导入关系。[本地版本、图名和来源](../../src/noema/datasets/ontology/lock.json) · [BFO 的 OWL 公理][bfo-owl] · [BFO 的 RDF/XML 文件][bfo-rdf] · [IOF Core 发布说明][iof]

1. **发布时查结构。** 新图进入工作区前接受 SHACL 检查。例如一个声明为目标的节点要给出至少一个 IRI 形式的所需产物。通过该检查的图仍可能与另一张本体图里的公理冲突。[本地形状](../../src/noema/datasets/ontology/shapes.ttl) · [发布验证](../../src/noema/validation.py)
2. **规划前查一致性。** `ontology.scope(dataset, graph_iris, extensions=())` 从 BFO、IAO、PROV-O 和 Noema 核心开始，再加入明确给出的目标、知识、模型事实图和领域扩展。它继续跟随精确版本的 `n:usesGraph`、`n:componentGraph` 与 OWL 导入。安装模块按本次范围选择加入分类。缺失或多重匹配的导入会作为问题交给分类器，结果为 `unknown`。逻辑矛盾为 `inconsistent`，会停止本次选路。分类为 `unknown` 时，直接声明的连接仍可用于探索，计划和最终判断用 `unverified` 保留未核实的语义依据。[范围构造](../../src/noema/ontology.py) · [规划入口](../../src/noema/api.py) · [离线分类](../../src/noema/reasoning.py)
3. **选路时使用推导。** 分类一致后，规划器可使用所选范围中的命名类子类、等价类和命名个体类型，连同知识图、模型图一起寻找产物。例如明确选择的扩展若声明“质量参考记录”是“参考记录”的子类，前者就可以参加需要后者的候选匹配。计划的 `n:semanticBasis` 指向本次推理结果，可由此找到输入图、摘要和证据图。[计划与见证](../../src/noema/route.py) · [结果字段](../../src/noema/datasets/ontology/README.md)

## 哪些结论还需要别的依据

**互斥需要具体前提。** 若同一个体既被声明为持续体，又被声明为过程，把观测图和 BFO 图一起交给 HermiT，会得到不一致。观测图中的类名结合 BFO 的互斥公理后才能形成这个判断。一个类也可能被定义得无法拥有任何实例，而整个本体仍一致。给该类增加实例断言后会引出矛盾。[BFO 公理][bfo-owl] · [范围与互斥测试](../../tests/semantics/test_reasoning.py)

**漏填可以与公理相容。** OWL 采用开放世界语义。一份未写采集日期的读数可以和本体一致。交付必须有日期时，作者需要为该记录定义必填形状，或在工作流中设置检查。要查观测与 BFO 有无冲突，还须把观测图和相关本体一起交给 `classify`。[W3C OWL 2 Primer][owl] · [SHACL 推荐标准](https://www.w3.org/TR/shacl/)

**类型匹配之后还要核对工程条件。** 同一水样的初温 10 °C 对应 283.15 K，升温 10 °C 对应温差 10 K。接到初温端口时，还要检查量种、点值或差值角色、单位和对象身份。核对文件里的数值能证明这次读取符合预期。判断秤的准确度还需要独立测量、校准和误差界。[端口与路线](../architecture/planning-and-composition.md) · [检查与实物证据](../architecture/evidence-and-assessment.md)

[iso]: https://standards.iso.org/iso-iec/21838/-2/ed-1/en/
[bfo-text]: https://raw.githubusercontent.com/BFO-ontology/BFO-2020/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/BFO-2020-text.pdf
[bfo-owl]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.ofn
[bfo-rdf]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.owl
[iao]: https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl
[iof]: https://github.com/iofoundry/ontology/blob/Release_202603/core/README.md
[owl]: https://www.w3.org/TR/2012/REC-owl2-primer-20121211/
