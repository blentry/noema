# 从参考文件到可运行的组件

假设实验室给了一份只有三个字节的文件 `100`，约定它表示 100 克参考值。下面把材料、读取它的组件、要求交付参考值的目标分别发布。所有 `urn:lab:…` 都是本例的标识。文件、元数据和代码都可以由工作区外的作者提供。

## 先固定材料

用 `printf %s 100 > reference-g.json` 生成文件，通过 `blob` 放进工作区。所得摘要是 `sha256:ad57366865126e55649ecb23ae1d48887544976efea46a48eb5d85a6eeb4d306`。将下面内容保存为 `material.jsonld`，以 `knowledge` 发布。最外层的 `@id` 是发布图名，里层节点描述这份材料。单独发布原始资料无需声明可执行组件。[字节与图发布](../../src/kernal/graph_workspace.py)

```json
{
  "@context": {"@vocab": "https://w3id.org/noema/"},
  "@id": "urn:lab:reference-material:v1",
  "@graph": [{
    "@id": "urn:lab:mass-reference-100g",
    "@type": "Material",
    "source": {"@id": "urn:noema:blob:sha256:ad57366865126e55649ecb23ae1d48887544976efea46a48eb5d85a6eeb4d306"},
    "mediaType": "application/json",
    "hasUnit": {"@id": "http://qudt.org/vocab/unit/GM"}
  }]
}
```

## 再写读取和检查步骤

将下图保存为 `reader.jsonld`，以 `knowledge` 发布。组件的稳定身份是 `urn:lab:read-reference`。它固定材料图，提供一种称量参考记录，从 `Data` 状态读取已固定的字节。运行数据中的局部键叫 `reading`。必过检查比较解码出的数值和整数 100。读到 99 应当拒绝本次结果。

```json
{
  "@context": {"@vocab": "https://w3id.org/noema/"},
  "@id": "urn:lab:read-reference:v1",
  "@graph": [
    {"@id":"urn:lab:read-reference","@type":"Component","version":"1.0.0",
     "scope":{"@id":"urn:lab:bench"},"contract":{"@id":"urn:lab:reference-contract"},
     "provides":{"@id":"urn:lab:MassReferenceRecord"},"entry":{"@id":"urn:lab:read:v1"},
     "usesGraph":{"@id":"urn:lab:reference-material:v1"},
     "outputPort":{"@id":"urn:lab:out:v1","@type":"Port","portName":"reading",
       "concept":{"@id":"urn:lab:MassReferenceRecord"},"hasUnit":{"@id":"http://qudt.org/vocab/unit/GM"}},
     "requiresCheck":{"@id":"urn:lab:equals-100:v1"}},
    {"@id":"urn:lab:bench","@type":"Scope","description":"本台架以克为单位的参考文件"},
    {"@id":"urn:lab:reference-contract","@type":"Contract","description":"交付固定文件中的数值，以克解释"},
    {"@id":"urn:lab:read:v1","@type":"Data","mediaType":"application/json",
     "source":{"@id":"urn:noema:blob:sha256:ad57366865126e55649ecb23ae1d48887544976efea46a48eb5d85a6eeb4d306"},
     "resultKey":"reading","next":{"@id":"urn:lab:equals-100:v1"}},
    {"@id":"urn:lab:equals-100:v1","@type":"Check","guardKey":"reading","equals":100,
     "next":{"@id":"urn:lab:done:v1"}},
    {"@id":"urn:lab:done:v1","@type":"Final"}
  ]
}
```

复杂组件可以把 `inputPort`、`outputPort` 连到具名 `Port`，用 `portName` 写函数的局部键，用 `concept` 引用可交换的概念。`Bound` 状态的 `source` 指向代码 blob，`function` 指定入口。函数接收输入字典和参数字典；执行器可传入稳定的 `action_key`。普通字典输出按键绑定，二进制输出经摘要校验后保存。独立检查可由 `Check → claim → checker` 引用另一份代码。图中应保留来源、单位、对象、参考材料和适用范围，才能说明检查究竟支持什么。[执行器](../../src/kernal/workflow.py) · [库中带来源和用例的资料组件](../../library/kernal_library/knowledge/statistics-misra1a_data-1.0.0.jsonld)

## 最后交进目标

将下图保存为 `goal.jsonld`，以 `goal` 发布。目标图名是 `plan` 请求的参数。目标需要参考记录，并要求执行指定检查。换一份新材料时应发布新修订，使老计划仍指向当时的事实。

```json
{
  "@context": {"@vocab": "https://w3id.org/noema/"},
  "@id": "urn:lab:goal:v1",
  "@graph": [{
    "@id":"urn:lab:deliver-reference","@type":"Goal",
    "scope":{"@id":"urn:lab:bench"},
    "requires":{"@id":"urn:lab:MassReferenceRecord"},
    "requiresCheck":{"@id":"urn:lab:equals-100:v1"}
  }]
}
```

工作区对新来图运行固定的 SHACL 形状。比如 `Goal` 至少需要一个 IRI 形式的 `requires`；组件的 `version` 必须是一个非空字符串，`scope`、`contract` 指向资源。预览请求用 `preview: true`，返回图身份、摘要和适用的复用候选。正式发布后可用 `discover(output=…)` 查看同类提供者及匹配关系的来源图。[形状](../../src/kernal/datasets/ontology/shapes.ttl) · [发现实现](../../src/kernal/library_graph.py) · [本例运行命令](08-protocol-api.md)

## 给同一承诺增加实现

组件的稳定 IRI 指向它承诺交付的结果。若两个算法满足同一契约，可以分别发表实现图。实现节点用 `n:implements` 指向组件，用 `n:componentGraph` 固定契约所在的修订图，再声明自己的 `n:version` 和 `n:entry`。这样，修改算法可以只发布实现的新修订。计划同时固定契约图和所选实现图，交接和验收沿实际选中的路径进行。也可以把整个待编译模块或联立求解任务交给一个实现，在这次调用内完成联合优化。

新术语可用 `skos:altLabel` 提供别名。作者确认两个类的适用范围确实相同，才声明 `owl:equivalentClass`。先用 `publish` 的 `preview` 检查已有候选及其适用范围，再决定引用现有组件、增加实现或发表不同承诺。
