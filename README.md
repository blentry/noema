# Noema 本地研发内核

给 Noema 一份结构化目标，说明要得到什么、手头有什么、怎样算通过。Noema 查找有相应输入、输出和适用条件的组件，生成研发路线，并在本机执行。遇到需要人或外部 AI 判断的问题，路线可以暂停，等答复后继续。一个组件既能执行计算，也能调用其他组件，组成可复用的研发流程。

例如，两个模型都需要温度。一个接受摄氏温度点，另一个接受温差。Noema 可以通过共同术语找到两者，再用端口的单位、温标角色、对象和字段决定能否接线。一次仿真得到的结果、执行仿真的过程和对结果的判断各有自己的记录。[组件库](library/README.md) · [术语](CONTEXT.md)

## 从本机试用

从仓库根目录安装锁定的 Python 3.12 环境。OWL 分类需要本机 Java 17。依赖安装好后，组件、语义模块和检查所需的数据均可从本机读取。以下命令检索组件并生成路线，默认工作区在 `.kernal/`。

```bash
uv sync --locked
uv run kernal discover <<<'{"output":"urn:noema:type:nonlinear_fit_report"}'
uv run kernal publish <<<'{"kind":"goal","file":"examples/science/misra1a.goal.json"}'
goal=$(python3 -c 'import json; print(json.load(open("examples/science/misra1a.goal.json"))["@id"])')
uv run kernal plan <<<"{\"goal\":\"$goal\"}"
```

`plan` 的结果给出候选、匹配依据和缺口。可执行的方案返回 `ready` 和 `plan_graph`。如有多个可选方案，使用同一目标和返回的候选 IRI 再次调用 `plan`，将该 IRI 放在 `choice`。调用 `run` 时提供计划 IRI 和本次执行的 IRI；之后可以通过 `inspect` 导出执行图。[从编写目标到得到判断的完整示例](docs/architecture/08-protocol-api.md)

## 数据和本体

工作区的 `dataset/` 保存 Oxigraph RDF 数据集。知识版本、目标、计划、执行与判断可以用稳定的 IRI 关联。JSON-LD 1.1 是知识的交换格式。Noema 对 RDF 做 RDFC-1.0 规范化，再计算 SHA-256。源码、参考文件和仿真产物按原始字节摘要保存在 `objects/`。同一 IRI 的已发表图具有固定内容。

BFO 描述过程、物体和性质等共同概念。IAO 表达模型、规格和信息内容，IOF Core 提供工程术语，PROV-O 串起来源，QUDT 与 UCUM 提供量和单位。SHACL 检查提交的结构。HermiT 对指定图的 OWL 公理作分类和一致性检查，并保留这次判断的范围、来源和证据。[本体锁与许可](src/kernal/datasets/ontology/README.md) · [工程架构](docs/architecture/README.md)

CLI 与本地 MCP 服务共用同一个入口。启动服务可使用 `uv run kernal-mcp --workspace /path/to/workspace`。SysML 2.0 / KerML 1.0 的 JSON 元素记录可以通过 `import-model` 导入，返回逐项的未映射内容与未解析引用。

## 验证

```bash
uv run python scripts/test.py unit
uv run python scripts/verify_distribution.py
```

工程工作台的材料、独立判据和运行说明见[工作台](workbench/README.md)。
