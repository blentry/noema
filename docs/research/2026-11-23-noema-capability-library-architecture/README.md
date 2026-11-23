# Noema 能力库架构

外部 AI 提交目标，Noema 在本地库中搜索可复用的能力和配方，检查输入输出能否接在一起，并返回已经做到哪一步、还缺什么。AI 可以根据短报告自主决定是接受方案、继续搜索、补材料，还是提出另一种拆法。

**本包是六项设计的实施规范。** 产品按十万条英文条目设计。首轮规划答复默认最多三张简卡，合计 4 KiB。机电包用软件工具和模型验收；统计拟合案例独立检验通用核心。各项实现的验收门槛见[实施路线](10-roadmap.md)，已运行的实验见[证据入口](evidence/README.md)。

## 从一次真实交互读起

假设库中做过倒立摆。另一个项目提交循迹目标，手上有灰度传感器和底盘。Noema 自行搜索电机驱动检查、固件构建和仿真步骤。若已有轨迹偏差估计器但缺少标定，报告列出所缺材料；预算耗尽时可以继续查。只有在声明的范围内查完相关生产者与转换后，才可报告该范围缺能力。外部 AI 可以交一段局部配方，让机器保留已绑定的独立部分并重新检查受影响步骤。[交互协议与英文示例](08-protocol-api.md) · [双项目验收输入和预期](evidence/two_projects/README.md)

## 实施导航

| 要解决的问题 | 规范及验收入口 |
|---|---|
| 如何提交目标、控制首轮阅读量、主动续查 | [产品边界](01-vision-scope-principles.md) · [协议与报告](08-protocol-api.md) |
| 如何在十万条库里找配方和模块、判断漏查 | [内容库与检索](03-library-authoring-retrieval.md) · [搜索范围与缺口](04-planning-gaps-composition.md) |
| 怎样保存模块引用、留槽、补局部配方并冻结 | [图模型与对象](02-domain-model.md) · [组合规则](04-planning-gaps-composition.md) |
| 怎样防止同单位接错对象、检查整机要求 | [接口与领域包](07-interfaces-and-packs.md) · [用途与证据](06-assurance-evidence.md) |
| 怎样把项目产物沉淀到个人库并在下次重验 | [条目与原子发布](03-library-authoring-retrieval.md) · [执行与交接](05-runtime-roles-tools.md) |
| 采用哪些开源技术，真实工具能做到哪里 | [技术选择](09-alternatives-decisions.md) · [工程工具与数值实验](12-appendix-tooling-and-fit.md) |
| 怎样知道整个产品达标 | [实施顺序](10-roadmap.md) · [风险与反例](11-risks-open-questions.md) |

## 已运行的软件链

倒立摆与循迹软件模型均通过正常工况并拒绝反馈方向反接的对照。KiCad 原理图导出的网表在 ngspice 中生成波形。参数化悬臂梁从 STEP 经两层 Gmsh 网格进入 CalculiX，细网格位移与解析值相差 **0.205%**。跨项目发现和局部配方重验有独立的验收样例，完整 CLI/MCP 项目级回放属于产品实施验收。[软件结果和复现方法](evidence/software/README.md)

## 重放契约

在仓库根目录执行以下命令。第一条使用 `uv` 的隔离脚本环境；具备 Python 3.12 及 `jsonschema==4.23.0` 的环境也可直接运行。Schema 之间的引用从本地解析。有效样例必须接受，无效样例必须拒绝。协议校验覆盖 15 个动作；另用结构合法但超出字节预算的响应检查首轮阅读量。图结构与两项目规则还要做语义校验。实际工具依赖和数值命令在[证据入口](evidence/README.md)。

```bash
pkg=docs/research/2026-11-23-noema-capability-library-architecture
uv run --script "$pkg/examples/validate_contracts.py"
python3 "$pkg/examples/check_graphs.py"
python3 "$pkg/evidence/two_projects/check.py"
python3 "$pkg/evidence/registration/replay.py"
```

规范包含[目标](schemas/goal.schema.json)、[端口](schemas/port.schema.json)、[配方](schemas/recipe.schema.json)、[条目](schemas/entry.schema.json)、[协议](schemas/protocol.schema.json)及[证据](schemas/assurance.schema.json)六份 JSON Schema。合法形状、可解析的引用、图的语义、真实工具的结果是四个分别可检查的条件。
