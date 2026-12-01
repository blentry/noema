# 12 工具与 Component realization

工程工具作为 bound Component 或 composite Component 的 realization 接入。每个条目记录输入、输出、版本、执行器、许可、检查器和适用范围。

| 工具链 | realization 结果 |
|---|---|
| KiCad → ngspice | integration，记录网表、模型摘要、波形和检查器 |
| ARM GCC | integration，记录目标 ELF、工具链和构建配置 |
| CadQuery → STEP → Gmsh → CalculiX | solution verification，记录网格、解析解和误差 |
| SciPy 控制仿真 | solution verification，记录模型、采样、初值和负对照 |
| Misra1a | 单数据集数值复现，记录固定数据和模型 |

悬臂梁的 0.205% 是数值解与解析解的差异，属于 solution verification。实物主张仍需设备测量与不确定度证据。内置库包含 SciPy 控制仿真、Misra1a、循环水和悬臂梁电子秤的组件定义。工程工具安装完成后，`scripts/accept_library_projects.py` 使用项目入口调用各领域的登记实现并检查独立参考。工作台还会核对叶步骤的工程判据和反例。[项目验收](../../scripts/accept_library_projects.py) · [工作台](../../workbench/README.md) · [实验与环境](../research/2026-11-23-noema-capability-library-architecture/evidence/software/README.md)
