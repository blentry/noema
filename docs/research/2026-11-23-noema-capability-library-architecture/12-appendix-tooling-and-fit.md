# 12 工程工具与软件验证

首个领域包的工具能力记录输入及依赖摘要、参数、effects、输出解析器和检查条件。在隔离工作目录中运行软件，完整保存原始产物和检查报告。以下实证属于软件工具调用和受限数值模型，不代表完成了现实设备试验。[运行环境](05-runtime-roles-tools.md) · [实验重放](evidence/software/README.md)

| 能力 | 工具、输入和输出 | 可重放检查 |
|---|---|---|
| 电路设计规则 | KiCad CLI 10.0.4 从原理图或 PCB 和项目规则输出 ERC/DRC JSON。 | 系统示例 ERC 返回 0。DRC 返回 5，包含两项 copper-edge clearance。正确判断工具执行失败与规则报告存在违规。 |
| 电路瞬态 | KiCad 导出网表；隔离的 Python worker 调 ngspice 42 shared API。 | 整流器输入输出波形时长 10 ms、10,008 个采样点，输入约 ±1 V，输出峰值约 0.399 V。属于软件链集成与数值输出检查。 |
| 控制设计与仿真 | NumPy 2.5.5、SciPy 1.18.1 解 Riccati 方程并积分固定采样保持模型。 | 倒立摆和循迹模型的正常反馈满足规定的软件观测指标，反馈方向反接触发失败指标。逐步收紧求解器容差确认受测指标稳定。 |
| ARM 固件构建 | ARM GCC 13.2.1 以 Cortex-M4/Thumb 编译和链接 C 源码，输出 ELF。 | 检查文件类型、目标架构和入口。只验证产物构建及 ELF 结构，未在 MCU 上运行。 |
| 参数化 CAD 和网格 | CadQuery/OCCT 生成 STEP；Gmsh 标记边界并导出二次实体网格。 | 固定几何、材料、单位、固支面、受载位置和单元类型，对照多层网格。 |
| 静力 FEA | CalculiX 读取材料、单元、边界、载荷及分析步，输出 DAT、FRD。 | 悬臂梁自由端位移与 Euler–Bernoulli 解析值比较，并记录网格细化变化。这是 solution verification。 |
| 非线性拟合 | SciPy 对官方 NIST Misra1a 数据执行拟合并检查参考参数与残差平方和。 | 单一公开数据集上的数值复现；不是跨领域普遍性证明。 |

KiCad 原理图、PCB、模型库和结果的许可分别核对，不因调用工具或子进程方式自动获得资料再分发权。[KiCad CLI](https://docs.kicad.org/10.0/en/cli/cli.html) · [KiCad 许可](https://www.kicad.org/about/licenses/) · [ngspice 手册](https://ngspice.sourceforge.io/docs/ngspice-html-manual/manual.xhtml) · [ngspice shared API](https://raw.githubusercontent.com/ngspice/ngspice/master/src/include/ngspice/sharedspice.h)

## 控制仿真条件

倒立摆是无摩擦小车与点质量摆杆模型，直立定义为零角；控制器按直立线性化模型设计，每 20 ms 使用理想状态更新限幅力。摆杆从 5° 初始偏角开始，五秒计算中第 3 至 5 秒最大偏角约 0.131°，小车全程位移峰值约 0.0844 m。模型门槛分别为 0.5° 和 0.20 m。翻转角度与角速度反馈后，指标越界。[方程和重放](evidence/software/controls.py) · [SciPy Riccati API](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.solve_continuous_are.html)

循迹模型是假设平地、无侧滑、恒速 0.4 m/s 的直线模型。初始横偏 50 mm、航向误差 6°。第 3 至 5 秒最大横偏约 0.718 mm，全程峰值约 54.46 mm，门槛分别为 5 mm 和 70 mm。反转观测方向后，后期横偏约 1.155 m。[采样与积分 API](https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_ivp.html)

两项计算共用采样、积分和指标统计步骤，但对象、观测和根验收不同。正向通过、符号反接失败的对照仅证明该模型软件中的反馈方向和数值检查按预期工作，不说明现实小车或真实倒立摆能达到这些性能。

## 数值 FEM 结果与范围

机械基准为 100 × 10 × 10 mm 悬臂梁，杨氏模量 210,000 MPa，泊松比 0.30，自由端中心承受向下 1 N。独立软件环境实际贯通 CadQuery 2.8.0、Gmsh 4.15.2、CalculiX 2.21，生成 STEP、网格及静力解。

5 mm 网格含 80 个 C3D20 单元，端点位移为 −0.001901508 mm。2.5 mm 网格含 640 个 C3D20 单元，位移为 −0.001908659 mm。Euler–Bernoulli 解析解为 −0.001904762 mm。细网格数值解与解析解相差约 0.205%，两层网格结果相差约 0.375%。这属于有限元数值解的 solution verification，用来检查离散模型与解析基准的一致性；不能据此验证材料模型代表现实结构。[实验代码](evidence/software/beam.py) · [结果](evidence/software/beam.result.json) · [CadQuery](https://cadquery.readthedocs.io/en/latest/importexport.html) · [Gmsh](https://gmsh.info/doc/texinfo/gmsh.html) · [CalculiX](https://www.calculix.de/)

## 精选知识的重建

NIST 原始材料作为内容条目；拟合模型与求解器声明为能力；本次拟合用途是一条 Goal；实测参数与残差平方和成为 scoped Judgment。实验使用官方 Misra1a 数据共 14 个点。每种用途引用同一明确的数据与条件，并由其自身检查器产生判断。数据摘要、输入端口和数值输出可由 [引用检查器](evidence/software/check_misra_refs.py) 重放。[NIST 数据](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat) · [数据条目](examples/entry/misra1a-data.valid.json) · [拟合能力](examples/entry/misra1a-fit.valid.json) · [用途 Goal](examples/goal/misra1a.valid.json) · [结果与判断](examples/assurance/misra1a.valid.json)

该结果仅支持固定公开数据、模型方程、拟合器和误差门槛下的数值复现。它不证明非线性方法对任意机械、电气或控制任务均适用。

## Verification、validation 与 integration

本包的软件结果分别表示：

- **solution verification**：数值离散解与可解析基准比较，包括 0.205% 误差和网格变化。
- **integration**：KiCad 到 ngspice 网表与仿真波形、ARM 编译链接、CAD/网格/有限元软件链。
- **复现**：固定的 NIST 数据与模型产生参考参数和残差。
- **validation**：当前没有现实设备或系统测量实验。软件仿真无法证明模型代表现实装置。

真实设备主张需要适用工况、实验设计、校准、原始测量、测量误差与不确定度，并按目标用途作独立 validation。两项目族留出集共享资料、作者和工具，只衡量设计召回，不构成统计独立重复。[运行路线与产品验收](10-roadmap.md) · [软件重放入口](evidence/software/README.md)
