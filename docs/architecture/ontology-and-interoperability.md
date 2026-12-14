# 本体与互操作

“砝码”“称量”和“读数”回答三个问题。砝码可以放在秤上，称量发生在某个时刻，读数可以写进文件。为三者分别分配标识，可以表达“这份记录描述了哪一次称量”。组件提供的 `MassReferenceRecord` 是一类可传递的记录。

## 一份实验室扩展

下面是完整的 `lab-ontology.jsonld`。作者选择图名、术语和依据，使用者用 `publish` 以 `ontology` 发布。图 IRI 标识工作区内这个修订，`owl:Ontology` 的 IRI 标识领域本体，`owl:versionIRI` 标识该本体版本。这里的本体仅定义领域词，因此在没有称量数据时也能发布。

```json
{
  "@context": {
    "lab":"urn:lab:", "obo":"http://purl.obolibrary.org/obo/",
    "owl":"http://www.w3.org/2002/07/owl#", "rdfs":"http://www.w3.org/2000/01/rdf-schema#"
  },
  "@id":"urn:lab:ontology-graph:v1",
  "@graph":[
    {"@id":"lab:ontology","@type":"owl:Ontology",
     "owl:versionIRI":{"@id":"urn:lab:ontology:1"},
     "owl:imports":[
       {"@id":"http://purl.obolibrary.org/obo/bfo/2020/bfo.owl"},
       {"@id":"http://purl.obolibrary.org/obo/iao/2022-11-07/iao.owl"}]},
    {"@id":"lab:ReferenceWeight","@type":"owl:Class",
     "rdfs:label":"参考砝码","rdfs:subClassOf":{"@id":"obo:BFO_0000040"}},
    {"@id":"lab:Weighing","@type":"owl:Class",
     "rdfs:label":"称量过程","rdfs:subClassOf":{"@id":"obo:BFO_0000015"}},
    {"@id":"lab:MassReferenceRecord","@type":"owl:Class",
     "rdfs:label":"质量参考记录","rdfs:subClassOf":{"@id":"obo:IAO_0000030"}}
  ]
}
```

记录一次实物实验时，可为具体砝码和称量事件各建一个实例，再把称量记录的 `obo:IAO_0000136`（关于）指向它描述的对象或事件。称量记录属于信息制品，砝码本身的质量可以用 BFO 的性质建模。关联仪器、单位、原始文件、采集标识和校准依据后，读数可进入某次实际判断。模拟或说明书中提到的对象保留相应来源和描述身份。[核心类](../../src/noema/datasets/ontology/noema-core.ttl) · [带来源报告的模型导入](../../src/noema/sysml.py)

选关系前可以核对它表达的实体身份。把“称量记录”声明为“称量过程”的子类，会把这类文件归为过程。记录描述其主题时，用“关于”关系。记录由某次活动产生时，用 PROV 的生成或派生关系。组件需要更具体文件时，可用该记录类到所需记录类的有向子类关系。规划器沿类型见证匹配接口。数值换算、时钟对准和证书有效期分别由专门实现或检查处理。[规划的类型见证](planning-and-composition.md) · [BFO 的分类依据与边界](../research/2026-12-02-bfo-component-semantics.md)

## 当来图进入工作区

1. 发布器按发布用途检查图身份、摘要、组件版本和必需字段。随后把已声明的目标形状应用于来图。例如端口形状要求唯一的概念和非空名称。SHACL 在来图上运行，关闭本体推理。发布器的结构检查负责图名、摘要和版本身份。[发布实现](../../src/noema/graph_workspace.py) · [SHACL 验证器](../../src/noema/validation.py)
2. 提案与计划核查使用 BFO、IAO、PROV-O 和 Noema 核心作为共同公理，加上所选领域修订、目标或组件声明的导入闭包、判断所需的知识与模型事实。IOF 工程对齐、QUDT 和 UCUM 可经本地导入或显式选择 ontology_graphs 启用。SHACL 形状用于来图结构检查。每次 OWL 分类保存实际输入图、摘要及推导来源。[分类实现](../../src/noema/reasoning.py)
3. 分类器在本地解析每条导入。缺图、导入无法解析或 Java 运行超时时，结果保存为可重试的 `unknown`。逻辑矛盾时返回 `inconsistent`。两种结论都能追溯到输入图。一致和不一致结果均可复用缓存。结果图给出输入摘要、范围和推理器身份。前提图保留导入声明，分类结果另有推导图。推导内容包括命名类的层次、等价类和命名个体类型。[结果与缓存](../../src/noema/reasoning.py) · [正例、反例与超时测试](../../tests/semantics/test_reasoning.py)

一次导入可以用一个反例验明范围。给同一个实例同时断言“是参考砝码”和“是称量过程”，将该观测图、本实验室扩展及其固定依赖一起分类，应得到 `inconsistent`。分类结果依赖本次实际加载的定义和公理。漏填采集日期通常仍与逻辑相容。必填日期通过覆盖该记录的形状或显式检查表达。

本体的逻辑 IRI、版本 IRI 和工作区发布图 IRI 可以不同。推理和撤回影响分析使用相同的本地解析结果。同一导入 IRI 若对应多个已发布修订，分类会返回 `unknown`。将导入改为唯一 `versionIRI` 并发布相应来源图修订后，即可重新分类。独立的 `classify` 可通过 `graphs` 检查指定范围及其本地依赖。

## 目标决定范围

`propose` 从要求的交付、活动和已采用的判定方法反向找提供者。每个方法的 `premises` 可以继续引入方法和所需输入。规划器查找组件的独立实现，沿所需输入继续查找上游。`n:usesGraph`、`n:componentGraph`、`n:implementationGraph` 等固定引用和 `owl:imports` 带入完整来源图。引用另一组件的一份材料，不会自动要求再解一次那个组件能独立解决的问题。`knowledge_graphs` 限定用于检索的候选知识，显式列出的模型事实参与本题判断。普通查询不会同时采用库中描述其他情境的模型。

假设仪器交付 `lab:Measurement`，而目标需要 `lab:Report`。另一份独立修订写了 `lab:Measurement rdfs:subClassOf lab:Report`。检索可在 `mapping_opportunities` 中给出这条边的方向和图名。使用者可以在目标中 `adopt` 该修订，也可以用 `n:usesGraph` 固定它。若这条边属于领域本体，可以通过 `ontology_graphs` 纳入。已经随提供者固定的定义进入相应闭包。精确单位换算同时检查方向、量种和角色，独立规则同样需要纳入依据。术语相似和可用的映射提示都不能授权接线。

具名类、等价关系和实例类型能通过索引定位。交集、并集、枚举和属性定义域等提供进一步的检索线索。是否满足复杂表达式交给完整范围内的 OWL 分类和端口核查。检索遇到无法完整展开的限制或未解决的语义分歧，可在 `unresolved` 中说明并置 `incomplete`。此时无法据搜索失败断定无路线，也不能据此自动选择最优路线。

`check-plan` 重新从提交的有序调用、目标、已采用图和继承的端口来源构造依据。空调用也执行核查。要求最优性时才扩展比较候选。若合并候选出现矛盾或未知，先单独核查必需图和各候选的完整依赖，剔除单独失败的候选。仅合并时发生冲突则保留分歧，避免任意选边。目标或显式采用的模型自身矛盾会阻断本题。`semantic_check` 中的 `selected_graphs` 和 `pins` 合起来是本次实际分类的 `source_graphs`，`bridges` 列出已纳入的连接依据，`conflicts` 和 `unresolved` 保留相应的结果引用。只有候选实际使用的接线才有本次的端口见证。

## 分类缓存

原始命名图及图名共同决定 `input_digest`、本次结果和前提证据身份。分类缓存另按规范化的逻辑输入、固定模块摘要、推理器和转换规则版本寻址。解析和检查导入先于查缓存，未知结果不当作成功缓存。`semantic_check.cache` 给出 `key` 和本次是否 `hit`。推导重新绑定本次目标，旧题的前提和推导记录保留原来的标识。

例如对同一份工厂订单只改可用工时，`n:inputValues` 的注解值随题保存，可沿用相同逻辑结构的分类结果。首次从原题进入修订会增加 `n:revises` 和 `n:inherit`，需要重新分类。仅作为当前目标和直接前题标识的 IRI 可以一致改名。若标识还用作其他实体或参与额外引用，则保留原名。单位、对象、端口约束、属性事实、匿名限制和 RDF 列表的变化仍参与分类摘要。复用分类后仍执行本题的接线、材料和证据核查。

[检索与映射](../../src/noema/semantic_index.py) · [范围与冲突](../../src/noema/planning_scope.py) · [规划反例](../../tests/planning/test_planning_scope.py)

## 固定的来源

| 来源 | 工作区采用的内容 |
| --- | --- |
| BFO 2020 | 上层分类与公理。固定 BFO 官方 OWL 文件。过程和持续体的互斥可揭示把同一个体同时归入两类的建模错误。 |
| IAO | 文件声明的版本是 `2022-11-07`。提供信息内容实体、“关于”等概念与关系。 |
| IOF Core | 发布标识 `202603`，经导入或显式选择启用。Core 导入 BFO 2020 及同版 Annotation Vocabulary，两份文件都随包提供。 |
| PROV-O | 2013-04-30 推荐版本。运行事件可据此记录使用和生成的制品。 |
| QUDT 与 UCUM | 按需选择的 QUDT 3.5.4 术语，以及 UCUM 2.2 的离线单位与前缀资料。量种、单位、读数及其所指对象分别表达。 |
| Noema | 核心图声明组件、目标、计划、执行和判断等。独立形状图用于发布检查。 |

每个固定模块的来源、实际标识、图名、文件和 SHA-256 可以在包内核对。加载器校验文件和工作区中已安装的图。规划的 `semantic_check.source_graphs` 给出本次实际选用的图，适合与 `input_digest` 一起保存。[离线锁](../../src/noema/datasets/ontology/lock.json) · [来源和许可](../../src/noema/datasets/ontology/README.md) · [加载器](../../src/noema/ontology.py)

领域作者可以把 SHACL 形状发表成带版本的本体图。以温度记录为例，可定义每次读数必须给出单位。随后在待发布命名图内，用图自身的 IRI 作主语，以 `n:shapesGraph` 指向这份形状图。发布和预览都会运行该形状，并在违反条件时报告具体路径。形状图的发布 IRI 和内容摘要标识此次使用的规则。
