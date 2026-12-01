# 组件作者入口

在这里维护组件的实现、资料、组合和验收用例。目录名帮助作者找到源码。组件的稳定 ID、语义类别、端口和包成员由定义明确声明。搜索使用工作区中按这些声明建立的索引。

| 我想修改什么 | 从哪里开始 |
|---|---|
| 温度、浓度或采样时钟的换算 | [数值转换](kernal_library/value_conversion/) |
| 一个给定条件下的整数求解或函数合成 | [整数求解](kernal_library/integer_solver/) · [整数程序](kernal_library/integer_programs/) |
| 传感器标定、控制仿真或参考数据拟合 | [仿射标定](kernal_library/affine_calibration/) · [反馈控制](kernal_library/sampled_feedback/) · [Misra1a](kernal_library/misra/) |
| 两个设备都使用的测量链 | [电压采样](kernal_library/voltage_sampling/) |
| 设备的整体交付物、固定用例和整机约束 | [恒温循环水](kernal_library/thermostatic_loop/) · [悬臂梁电子秤](kernal_library/beam_scale/) |

## 在项目里使用或试写

项目目录中的 `steps` 可直接引用本机 Python 文件，也可通过 `component` 指定登记 ID。输入和输出按函数端口命名。`map=true` 可将已登记的纯计算逐条应用到同长度的列表，其他输入广播到每次调用。内核也会搜寻快照中可提供所需产物的公开实现。

参与项目计算的已发布实现会在执行时留下组件轨迹。每个项目产物还要通过自己的独立判据。库内按包取得的资格、项目此次的执行结果及真实设备测量各有适用范围。

项目局部计算的函数接收 `(inputs, parameters)` 并返回按输出名组织的字典。项目检查函数收到本次交付物、原始材料、独立参考和所选参数。验收范围用 `conditions` 声明，逐项读取 `supported/conditional/refuted/unknown`。检查器、所用参考和产物均固定到判断。准备跨项目复用时按下一节登记版本。[项目格式](../src/kernal/schemas/project.schema.json) · [冷链步骤与检查器](../examples/cold-chain/)

## 增加一项能力

1. 就近选择维护位置。能单独维护的实现可以放一个文件，共用实现、规格和测试材料的组件可以放在同一目录。
2. 在定义中给出 ID、版本、输入、输出、承诺、分类、来源与许可。资料指向固定字节。可执行组件指定入口函数和实际使用的源码及依赖。组合引用子组件的固定版本。可从 [整数求解定义](kernal_library/integer_solver/definitions.py) 或 [循环水组合](kernal_library/thermostatic_loop/assembly.json) 开始。
3. 需要取得资格时，为具体实现固定输入材料、独立参考值、检查器、适用范围与预期结果。整机还可以有自己的验收。系统会保存本次输入、软件环境和检查器的判断。
4. 在[库目录入口](kernal_library/catalog.py)显式列出定义模块与所属包。安装后的新工作区会按依赖顺序登记。作者也可以在已有工作区通过公开的校验和登记操作发布新的组件版本与包。

## 查找和验收

`discover` 返回相关组件。卡片上的 `qualification.status` 表示在查询条件下是否有依据，`qualification.package_refs` 给出可供检查的包。向 `register` 提交 `mode=qualify`、新的请求键以及选中的 `package_ref`，即可取得逐用例结果。之后可以用实际材料和工程目标规划，或用 `inspect` 读取资格、变更影响和用途。[外部协议](../docs/architecture/08-protocol-api.md) · [治理规则](../docs/architecture/10-library-governance.md)
