# 12 工程工具与软件验证

首个领域包采用一条固定软件路线。能力条目记录工具精确版本、输入及依赖摘要、参数、效果、所需资源、输出解析器和验收条件。对项目提供的模型和固件，运行器在隔离工作目录中启动软件。下面的工程实验使用可信公开样例验证输入输出和数值判据；项目级协议验收由路线图另列。[运行生命周期](05-runtime-roles-tools.md) · [复现入口](evidence/software/README.md)

| 能力 | 选定工具、输入和输出 | 可重放检查 |
|---|---|---|
| 电路规则检查 | KiCad CLI 10.0.4 读取原理图或 PCB 和项目规则集，分别输出 ERC、DRC JSON | 官方演示项目 ERC 返回 0，DRC 返回 5，记录两处铜到板边的间距违规。检查范围为 error 严重度 |
| 电路瞬态 | KiCad CLI 导出网表，隔离的 Python 工作者通过 shared API 调用 ngspice 42；记录模型库及输入摘要，读取电压和时间向量 | 官方整流示例 10 ms 内产生 10,008 点，输入约 ±1 V，输出峰值约 0.399 V；检查时长、输入量和输出范围 |
| 控制设计与软件仿真 | NumPy 2.5.5、SciPy 1.18.1 计算 Riccati 解和固定采样保持下的连续积分，输出两类状态轨迹的物理指标 | 倒立摆与直线循迹的正向反馈约定通过，观测反号时超出门槛；进一步收紧积分容差后重新比较通过组 |
| ARM 固件构建 | ARM GCC 13.2.1 以 Cortex-M4/Thumb 目标对最小 C 程序编译链接，输出 ELF | 检查文件类型、架构和入口 0x08000001。测试范围为编译链接；目标 MCU 上的定时表现另需模型与观测 |
| 参数化 CAD 和网格 | CadQuery/OCCT 将参数化实体写为 STEP；Gmsh 导入 STEP，为固支面、受载面与实体指定物理组，导出二次实体单元 | 核对固支面、载荷作用点、材料、坐标、单位和单元类型，保留两种网格尺寸以检查细化变化 |
| 静力分析 | CalculiX 读取包含材料、单元、约束、载荷和分析步的 INP；从 DAT 读取指定节点位移，保存 FRD 等原始输出（若生成） | 悬臂梁自由端方向、位移与 Euler–Bernoulli 解析值比较，给出细网格误差和两层网格的差值 |
| 跨领域对照 | 用科学数据包定义 NIST Misra1a 的非线性最小二乘问题，以公开参数和残差平方和为参照 | 14 个公开点，实测参数 238.94212918 和 0.00055015643181，RSS 约 0.12455138894 |

KiCad 演示件随安装包提供；运行实验时从本机读取，记录模型摘要和工具实际版本。设计的再分发需分别核对工具、符号库、模型、样例与产物的许可及使用条件。[KiCad CLI](https://docs.kicad.org/10.0/en/cli/cli.html) · [KiCad 许可](https://www.kicad.org/about/licenses/) · [ngspice 用户手册](https://ngspice.sourceforge.io/docs/ngspice-html-manual/manual.xhtml) · [shared API 类型](https://raw.githubusercontent.com/ngspice/ngspice/master/src/include/ngspice/sharedspice.h)

## 仿真与模型适用域

倒立摆采用无摩擦小车和点质量摆杆，直立为零角；控制器按直立线性化模型设计，每 20 ms 读取理想状态并更新限幅力。5° 初始摆角的 5 s 软件仿真中，第 3–5 s 最大绝对摆角约 0.131°，小车全程位移峰值约 0.0844 m。翻转观测角度与角速度的符号后，轨迹超出门槛。数值判据分别为 0.5° 与 0.20 m。角度连续累计，积分结果按采样时刻评价。[仿真方程与参数](evidence/software/controls.py) · [SciPy 连续 Riccati 求解](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.solve_continuous_are.html)

循迹使用理想平地无侧滑模型、恒速 0.4 m/s、直线路径，以横向偏差 50 mm、航向误差 6° 为初态。第 3–5 s 最大横偏约 0.718 mm，全程峰值约 54.46 mm，门槛分别为 5 mm 与 70 mm。反转横偏观测的符号后，第 3–5 s 达到约 1.155 m。两个用途复用采样、积分与统计步骤，各自校验观察量、起始条件和反馈规律。[采样与数值积分](https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_ivp.html)

## 精选知识的重建与验收

以公开的原始材料重新定义条目。Misra1a 的可复用内容为原始数据和变量含义；拟合能力声明数据、模型族、初值和容差；其本次用途判断引用固定数据集的实测指标。数据摘要按约定换行标准化，数值核对认证参数与残差平方和，独立于机械、电路和固件包。数学对象、观测环境、未知量、适用工况是每个精选条目的显式输入。重建后的证据由新检查产生。[NIST 官方原始数据](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat) · [独立重放](evidence/software/misra1a.py) · [数据条目](examples/entry/misra1a-data.valid.json) · [拟合能力](examples/entry/misra1a-fit.valid.json) · [用途目标](examples/goal/misra1a.valid.json) · [裁决包](examples/assurance/misra1a.valid.json)

## 工程验收范围

工程包以软件输出和限定工况的仿真指标验收。KiCad 瞬态实验覆盖原理图到网表到波形的实际依赖。ARM 构建实验覆盖可链接的目标代码。控制软件的理想传感与执行模型、编译所得 ELF、机械单件基准有各自适用范围。两个新项目通过同一 Noema 协议完成发现、局部配方交接和跨项目重验，由[项目级验收路线](10-roadmap.md)定义。

机械基准使用 100 × 10 × 10 mm 的矩形梁、210,000 MPa 杨氏模量、0.30 泊松比和自由端中心向下 1 N 载荷。在独立软件环境中以 CadQuery 2.8.0、Gmsh 4.15.2 和 CalculiX 2.21 实际贯通 STEP、网格和 FEA。按 mm、N、MPa 输入，80 和 640 个 C3D20 单元分别得到 −0.001901508 mm、−0.001908659 mm；解析值为 −0.001904762 mm，细网格相对误差 0.205%，两层变化 0.375%。两次网格使用 5 mm 和 2.5 mm 的目标尺寸，细网格相对误差上限 5%，两层结果差值相对解析值上限 3%。本实验材料、工况和容差均为可重放的参考样例。[机械实验](evidence/software/beam.py) · [CadQuery STEP](https://cadquery.readthedocs.io/en/latest/importexport.html) · [Gmsh](https://gmsh.info/doc/texinfo/gmsh.html) · [CalculiX](https://www.calculix.de/)
