# 阶段九模型与证据依据

本记录区分一手来源事实、统计推导、项目设计决定和工程未知。实现与验收事实只由[项目入口](../../README.md)和阶段九验收记录维护。

## 一手来源

NIST/ITL StRD 将 Misra1a 分类为非线性最小二乘、低难度、14 个 `Observed Data` 观测、一个 predictor 和一个 response。NIST 将 response 描述为 volume、predictor 描述为 pressure，并给出模型 `y = b1 * (1 - exp(-b2*x)) + e`。原始数据文件引用 D. Misra 的 Dental Research Monomolecular Adsorption Study。[NIST 数据集页](https://www.itl.nist.gov/div898/strd/nls/data/misra1a.shtml) · [NIST 原始数据文件](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat) · [附加说明](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/i-misra1a.shtml)

NIST 发布的全量认证结果为 `b1=2.3894212918e2`、`b2=5.5015643181e-4`，参数估计标准差分别为 `2.7070075241` 和 `7.2668688436e-6`，RSS 为 `1.2455138894e-1`，残差标准差为 `1.0187876330e-1`，自由度 `12`。NIST 说明认证解使用 128 位精度，并经至少两个使用解析导数的算法/软件包确认。认证位数服务于数值软件核对，不代表相同数量的统计有效数字。[认证值](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/v-misra1a.shtml) · [认证方法和定义](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/c-misra1a.shtml) · [StRD 背景](https://www.itl.nist.gov/div898/strd/nls/nls_info.shtml)

认证定义把最小二乘估计解释为在 `epsilon_i ~ N(0, sigma^2)` 假设下的最大似然估计，并用解处 Jacobian 构成渐近参数协方差；参数标准差是该协方差对角元素的平方根。NIST Engineering Statistics Handbook 说明非线性最小二乘需要迭代初值，坏初值可能导致不收敛或到达局部极小值，非线性回归区间的概率解释通常是近似的。[NIST Handbook §4.1.4.2](https://www.itl.nist.gov/div898/handbook/pmd/section1/pmd142.htm)

JCGM GUM-6 将测量模型数学形式、输入量相关性、参数估计和不确定度传播作为模型评价的一部分；它支持明确记录协方差及前提，不能从一个标准差自动推出覆盖概率。[JCGM GUM-6:2020](https://www.bipm.org/documents/20126/2071204/JCGM_GUM_6_2020.pdf)

NASA-STD-7009B 区分验证模型/计算是否符合规定要求与确认模型是否适合预期现实用途。NIST 数值认证用于前者的数值核对，不代替用途确认。[NASA-STD-7009B §§4.2.3–4.2.6](https://standards.nasa.gov/sites/default/files/standards/NASA/B/1/NASA-STD-7009B-Final-3-5-2024.pdf)

SciPy 的 `least_squares` 接口提供带边界的非线性最小二乘，支持用户 Jacobian、trust-region reflective (`trf`) 方法、变量缩放和最大函数调用次数。SciPy 1.18.1 的发布元数据要求 Python `>=3.12`，适合本工程 Python 3.12 基线。[SciPy API](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html) · [SciPy 1.18.1](https://pypi.org/project/scipy/1.18.1/)

## 推导和设计决定

模型 `f(x; b1,b2)=b1(1-exp(-b2*x))` 的解析 Jacobian 为：

```text
df/db1 = 1 - exp(-b2*x)
df/db2 = b1*x*exp(-b2*x)
```

设 `J` 为所有观测处的 Jacobian，`RSS` 为最小残差平方和，`p=2`，`n` 为观测数。在 NIST 的独立同分布正态响应误差模型和局部满秩条件下，参数协方差估计为：

```text
Cov(beta_hat) = (RSS / (n-p)) * inverse(J.T @ J)
```

标准差使用对角元素平方根，相关系数保留协方差非对角项。该结果是指定模型及误差假设下的局部渐近近似，不表示参数真值区间，也不提供预测覆盖或计量溯源。

项目冻结 NIST 原始表的 CSV 转换摘要，按固定 7/7 原始行身份分区。开发候选只由开发行拟合；七条评价行随后记录有限残差诊断。目标未声明应用容差，因此这些残差不表示候选通过经验接受判据。两组记录仍来自同一 NIST 发布材料，因此不声称概率独立或总体泛化。另用全 14 行独立重算 NIST 认证参数和 RSS，用于数值实现核验。这个全量核验结果不替代开发候选的评价，也不抹去共享材料来源。

NIST 页面没有给出 Misra1a 的压力/体积单位、采集协议、参考量不确定度或校准链，也没有预定义训练/验证分组。工程把其 x/y 保持为原始坐标，只记 NIST 的 pressure/volume 角色。坐标 unit 在 MMT Archive 中作为标度为 1 的形式身份，不声明物理单位。

仿射基线与指定指数模型都成为可定位的 MMT 候选。修订关系说明旧仿射候选不符合目标明示的 NIST 模型形式，新候选按指定公式构造；评价分区上的两种残差只作诊断，不由其选择模型族。NIST 已提供目标函数形式，因此项目不把模型指定任务包装成系统自主发现模型族。

## 未建立的主张

Misra1a 数据集的数值复现和有限行评价不建立现实装置适用性、单位溯源、测量系统不确定度、模型预测区间、覆盖概率或域外外推。`measured`/`Observed Data` 来源分类保留发布者陈述，不是 Noema 对设备或测量链的独立认证。

阶段十如果要开展仿真或真实设备取证，仍需另行定义执行条件、输入/时间参考、原始波形处理、材料共同来源和故障恢复语义。阶段九不执行设备动作。
