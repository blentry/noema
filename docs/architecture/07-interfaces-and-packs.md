# 给领域作者的本体指南

“砝码”“称量”和“读数”回答三个问题。砝码可以放在秤上；称量发生在某个时刻；读数可以写进文件。给这三者不同的标识，才能问“这份记录描述了哪一次称量”。组件提供的 `MassReferenceRecord` 就是一类可以传递的记录。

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

记录一次实物实验时，可为具体砝码和称量事件各建一个实例，把称量记录的 `obo:IAO_0000136`（关于）指向它描述的对象或事件。称量记录属于信息制品；砝码本身的质量可以用 BFO 的性质建模。写下仪器、单位、原始文件、采集标识和校准依据，才能把读数用于某次实际判断。模拟或说明书中提到的对象应保留其来源和描述身份。[核心类](../../src/kernal/datasets/ontology/noema-core.ttl) · [带来源报告的模型导入](../../src/kernal/sysml.py)

选关系前可以做一个小检验。如果你写“称量记录是称量过程的子类”，这会使**每一份文件都成为一次过程**。真正想表达的是记录的主题时，用“关于”；想表达文件怎样得到时，用 PROV 的生成或派生关系。要让组件读入一种更具体的文件时，再用该记录类到所需记录类的有向子类关系。软件匹配能沿这条边选类型，数值换算、时钟对准和证书有效期仍要有各自的实现或检查。[规划的类型见证](04-planning-gaps-composition.md) · [BFO 的分类依据与边界](../research/2026-12-02-bfo-component-semantics.md)

## 当来图进入工作区

1. 发布器对这份新图应用固定的 SHACL 形状，按发布用途检查身份、图名和摘要。SHACL 验证关注已写下的结构，例如端口有且只有一个概念引用。它在来图上运行，关闭推理。[发布实现](../../src/kernal/graph_workspace.py) · [验证器](../../src/kernal/validation.py)
2. **规划默认把全部固定模块（形状除外）和所有已发布的扩展本体一起交给 HermiT。** 只有这组前提一致才继续选路。普通材料、目标和执行记录各自保存在原图中。需要检查某批观测与 BFO 是否冲突时，可在 `classify` 中显式传入观测图与相关本体。协议会补齐已固定模块声明的依赖；直接调用 Python 的 `classify(dataset, graphs)` 时，由调用者列出完整范围。[分派与默认范围](../../src/kernal/api.py) · [分类实现](../../src/kernal/reasoning.py)
3. 分类器在本地解析每条导入。图缺失、导入无法解析或 Java 运行超时，结果会保存为可重试的 `unknown`；逻辑矛盾是 `inconsistent`。两个结论都能追溯到输入图。只有已确定的一致或不一致结论可命中后续缓存。结果图给出输入摘要、范围和推理器身份，前提图保留导入声明，确定结果另有推导图。推导内容包括命名类的层次、等价类和命名个体类型。[结果与缓存](../../src/kernal/reasoning.py) · [正例、反例与超时测试](../../tests/test_reasoning.py)

一次导入可以用一个反例验明范围。给同一个实例同时断言“是参考砝码”和“是称量过程”，将该观测图、本实验室扩展及其固定依赖一起分类，应得到 `inconsistent`。如果只在观测图中写下两个领域名，没有带上定义和公理，HermiT 就没有同样的前提。漏填采集日期通常仍可逻辑一致；想要求人人填写日期，需有覆盖该记录的形状或显式检查。

已发布的扩展都会进入默认规划范围。两张图即使有不同发布 IRI，但都声明自己是同一逻辑本体，解析身份仍可能得到 `ambiguous_ontology`。做对照实验时可在独立的本机工作区分别装入两个修订，或用 `classify(graphs=…)` 显式选择其中一个及所需依赖。[导入校验](../../src/kernal/reasoning.py)

## 固定的来源

| 来源 | 工作区采用的内容 |
| --- | --- |
| BFO 2020 | 上层分类与公理。固定 BFO 官方 OWL 文件；例如过程和持续体的互斥可揭示把同一个体同时归入两类的建模错误。 |
| IAO | 文件声明的版本是 `2022-11-07`。提供信息内容实体、“关于”等概念与关系。 |
| IOF Core | 发布标识 `202603`。Core 导入 BFO 2020 及同版 Annotation Vocabulary；两份导入的文件都随包提供。 |
| PROV-O | 2013-04-30 推荐版本。运行事件可据此记录使用和生成的制品。 |
| QUDT 与 UCUM | QUDT 3.5.4 的选定术语；UCUM 2.2 的离线单位与前缀资料。量种、单位、读数及其所指对象应分别表达。 |
| Noema | 核心图声明组件、目标、计划、执行和判断等；独立形状图用于发布检查。 |

每个固定模块的来源、实际标识、图名、文件和 SHA-256 可以在包内核对。加载器校验文件和工作区中已安装的图。规划的 `semantic_check.source_graphs` 给出本次实际选用的图，适合与 `input_digest` 一起保存。[离线锁](../../src/kernal/datasets/ontology/lock.json) · [来源和许可](../../src/kernal/datasets/ontology/README.md) · [加载器](../../src/kernal/ontology.py)

领域作者可以把 SHACL 形状发表成带版本的本体图。以温度记录为例，可定义每次读数必须给出单位。随后在待发布命名图内，用图自身的 IRI 作主语，以 `n:shapesGraph` 指向这份形状图。发布和预览都会运行该形状，并在违反条件时报告具体路径。形状图的发布 IRI 和内容摘要固定此次使用的规则。
