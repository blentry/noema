# 阶段六：量、单位、物理角色与数值语义的一手依据

核查日期：2026-11-12（Asia/Shanghai）。本文支持阶段六访谈与设计，不构成已确认的阶段六契约或实现完成声明。项目进度仍以[根 README](../../README.md)为准。

本轮实际联网读取 BIPM、JCGM、FMI、QUDT、UCUM、SMT-LIB、cvc5 与 Python/Pint 官方资料。下文区分原始来源事实、有限推导与待决定的项目方案；没有运行单位库、科学模型或求解原型来排名选型。下载内容及请求清单暂存 `/tmp/kernal-stage6-quantities`，本文列出的版本、章节、URL 和关键内容用于持续追溯。

## 1. 直接影响架构的结论

1. **量纲、量种、单位及现实对象必须分别解释。** 相同量纲不保证同量种；相同量种也不意味着同一个被测对象或同一状态。[S1–S3]
2. **带偏移的标度不能按一般乘法单位处理。** 温度点值与温差使用不同转换；量种和单位信息本身未必足以消除这种角色差异。[S1、S4、S6、S7]
3. **单位换算与物理适用性是两项义务。** 即使数值转换完全精确，测量对象、状态、模型假设和所求量仍可能不对应；例如 ITS-90 温标值只是相应热力学温度的近似。[S1、S3]
4. **精确数值表示与现实测量的确定程度是不同事实。** 十进制字面量可被精确保存，测量结果仍可有不确定度；不能因使用有理数表示就授予现实值精确无误的含义。[S3、S8、S10]
5. **现有整数方法不能直接解释阶段六数值。** QF-LRA 对实数域和有理系数提供清楚的标准边界，是线性精确转换的候选方法范围；机器浮点有独立的舍入与特殊值语义。[S8、S9]

## 2. 标准及成熟实现的事实

| 来源与实际阅读范围 | 原始事实 | 对项目的有限推论 |
|---|---|---|
| BIPM SI Brochure，第9版、V4.01（2026年6月），§2.3.2、§2.3.3、§2.3.4、§5.4.1。[S1] | 量值通过数值和单位表达；七个 SI 基本量纲组织维度。温差的 K 与 °C 数值相同，温度点值满足 `t/°C = T/K − 273.15`。同量纲可对应不同量，力矩使用 N·m，能量使用 J。 | 公共接口应同时保留量的含义和数值坐标；不能由单位名或量纲向量直接形成采用判断。 |
| JCGM VIM3，1.1、1.2、1.9。[S2] | 量是现象、物体或物质的属性，其大小可用数与参考表达；量种是相互可比较量的共同方面。同量种在同一量体系中同量纲，反向不成立。1.2 明列力矩/能量、热容/熵，以及实体数/相对磁导率/质量分数。 | QuantityKind、Dimension、Unit 和 Quantity/Measurand 身份应可区分；无量纲不意味着所有值可互换。 |
| JCGM VIM3，2.3、2.26。[S3] | 被测量是意图测量的量，需要量种、对象状态及相关组成等说明；测量条件或系统可能改变对象，使实际测得量不同于意图测量量。不确定度是基于所用信息表征赋予被测量之量值分散性的非负参数。 | 研究上下文必须能指向具体对象和条件。原始读数、经模型修正的值及其不确定度不能仅凭同单位合并。 |
| FMI 3.0.2，§2.4.3 Physical Units、§2.4.4 Variable Types。[S4] | BaseUnit 使用 SI 基本单位指数，另有 rad 指数、factor、offset；`relativeQuantity=true` 时不使用 offset。连接转换要求两端 relativeQuantity 相同。规范明确指出相同 BaseUnit 无法充分处理 Energy/Torque 或 AngularVelocity/Frequency。 | 可借鉴显式转换与角色检查，但不能把 FMI 单位匹配提升为完整科学适用性。FMI 对 rad 的额外处理也不能无说明地视为 SI 的第八个基本量纲。 |
| QUDT 3.5.3 的 Energy、Torque、DEG_C、TemperatureDifference 原始 RDF。[S5] | Energy/Torque 有不同 QuantityKind URI，但共享 `A0E0L2I0M1H0T-2D0` 维度向量；DEG_C 标明 multiplier=1.0、offset=273.15，并关联多个量种；TemperatureDifference 有独立词条。 | QUDT 可提供身份、词汇及转换候选来源。词表匹配、上下位或 exactMatch 注记的具体采用仍需解释规则，不能自动授予现实对象同一性或使用成立。 |
| UCUM 2.2（2024-06-17），§21–26。[S6] | 非比率标度的 special units 通过到/从对应单位的互逆实函数定义；不是一般乘法单位群成员。arbitrary/procedure-defined units 的含义依赖测量过程，不能任意比较或换算。 | 可将 UCUM 作为导入/导出编码或解析适配来源，但不能把任意单位名称解析成功视为已有公共转换。过程定义单位应保留过程身份和缺失关系。 |
| Pint 官方 Temperature conversion 文档。[S7] | 提供非乘法温度单位与 delta counterparts；两个带偏移温度相减得到差值；带偏移温度相加因歧义默认抛 OffsetUnitCalculusError。 | 成熟单位库确实区分数值角色、拒绝部分无定义操作。它支持这些机制的可实施性，不证明本项目使用某库便完成物理解释。 |
| SMT-LIB 2.7 Reals、QF_LRA。[S8] | Real 的模型域是实数；十进制和数词解释为相应精确实数；QF_LRA 允许线性原子及具体整数/有理系数。Reals 中除零为全函数但其结果不受普通除法公理约束。 | 若选择该片段，常量可用精确有理表示，变量仍按实数解释。不能将 Real 误称 Rational，也不能利用后端除零的未约束值获得物理结论；分母非零需要前提或显式拒绝。 |
| SMT-LIB 2.7 FloatingPoint。[S9] | 单独定义 FloatingPoint 与 RoundingMode、有限位宽、±0、±∞、NaN 和带舍入的运算；文档声明其与 IEEE 754-2008 的对应及限制。 | 实数推导、机器浮点执行及二者的解释关系必须区分。不能把实数域已验证函数直接当作任意 Float64 程序的同样保证。 |
| Python 3.12 fractions；cvc5 1.4.2 TermManager.mkReal。[S10] | Fraction 可从整数对或字符串构造；`Fraction(1.1)` 不等于 `11/10`，因为输入 float 已有二进制近似。cvc5 mkReal 可接受整数分子/分母及相应字符串形式。 | 现有生态能无浮点中转地承载精确常量，但这只是实现手段。必须先确定常量、变量域、运算及转换的语义契约。 |

## 3. 可复核的有限推导

以下是基于上述事实及[项目契约组合规则](../architecture/08-crosscutting-concepts.md)的项目推导，不是来源对 Noema 的实现承诺。

### 3.1 仿射坐标转换与差值

设同一明确物理量的两个数值坐标满足 `y = a x + b`，其中 `a ≠ 0`，并且该关系在声明域 D 上成立。给定 x1、x2，直接相减可得：

```text
y2 − y1 = a(x2 − x1)
```

偏移 b 被消去。因此点值使用带偏移转换，差值使用纯缩放转换。将 `273.15` 加到温差上，违反这条已声明关系；把 °C 点值只按 factor=1 转为 K 也同样错误。这个推导只处理已明确的坐标关系，没有确认测量的对象、温标或状态对应。

对两个仿射转换 `y = a1 x + b1`、`z = a2 y + b2`，合成得到：

```text
z = (a2 a1)x + (a2 b1 + b2)
```

有效性仍要求第一段输出域被第二段输入域覆盖，量种与角色对应，而且两条关系确实描述同一解释链。数值公式能合成不自动说明物理模型能合成。

### 3.2 阈值和输入域必须一起转换

在摄氏点值到开尔文点值的关系 `k = c + 273.15` 下，`c ≤ 20` 对应 `k ≤ 293.15`。若来源规则仅在 `0 ≤ c ≤ 100` 声明成立，新用途还必须建立 `273.15 ≤ k ≤ 373.15` 的域关系。只换阈值而漏掉域，不能沿用来源保证。

一般 `a > 0` 的仿射关系保持不等号方向；`a < 0` 时必须反向。项目可以把首批单位转换限定为正尺度，但应将这个前提写入范围，不能把程序省略某个分支伪装为普遍定理。

### 3.3 精确换算不消除物理或测量不确定性

若名义值按字符串 `"20.0"` 保存为精确有理数，这只说明被记录的坐标值没有被宿主浮点改变。其所指现实温度可能附带测量不确定度、温标近似、传感器校准和环境条件。BIPM §2.3.2 明确 ITS-90 的 `T90/t90` 是相应热力学温度 `T/t` 的近似；因此这种关系应进入近似/经验义务，而不能只换一个单位 URI。

若给定的是已建立的确定性绝对误差界 `|x − x_hat| ≤ e`，同一个精确仿射变换可推出 `|y − y_hat| ≤ |a| e`。这里没有证明经验测量恰有该确定性界，也没有将标准不确定度转换成绝对误差界。统计传播与覆盖概率需独立契约。

## 4. 与现有 MMT-LF 架构的接点

当前 [qf_syntax.mmt](../../src/kernal/archives/Noema/core/source/qf_syntax.mmt) 只有 Int/Bool；[ints_core.mmt](../../src/kernal/archives/Noema/core/source/ints_core.mmt) 给出整数运算词汇。[SemanticOperations.scala](../../src/kernal/worker/src/main/scala/noema/SemanticOperations.scala) 的 `translate` 明确限定 QF_LIA 并只识别 Int/Bool；[semantic_session.py](../../src/kernal/semantic_session.py) 的实例化上下文也固定 Int。因此，阶段六的量语义与精确非整数转换需要真实扩展，不能只给现有整数 payload 加 unit 字符串。

可保留的责任分工是：

- 作者在 MMT 中声明量种、单位、角色、定义和转换关系；维度/单位词表只是这些声明的有来源输入。
- 语义适配器检查该操作的角色、量种及域义务，再把已解释的数值部分投影到所支持的算术片段。
- 求解器仅判断其数值语义中的命题。结果引用量语义解释、转换和适用性依据，不能绕过这些前提直接回答现实问题。
- Core 继续统一保存目标、实际来源闭包、候选、方法记录、判断与开放义务；无需新增平行数学 DSL 或第二份可编辑语义正文。

以下是设计分支，尚未决策：

| 分支 | 能获得什么 | 必须承担或限制什么 |
|---|---|---|
| 量和角色进入 MMT 的有类型项/接口；方法消费经检查的数值投影 | 在结构层表达部分误接，在判断层保留适用规则；与已有语义权威一致 | 需定义哪些角色差异进入类型、哪些属于上下文义务；不能声称 LF 类型通过等于物理事实成立 |
| 量信息主要放在 metadata，所有检查由方法承担 | 导入现有词表较直接 | 结构检查难以阻止漏查；必须确保每个采用/组合/最终接受路径都执行量语义检查，不能当作无成本方案 |
| 首批使用实数模型及精确有理常数，限线性/分段线性方法 | 精确处理诸如273.15的常量与仿射域/阈值关系，QF_LRA 边界有标准依据 | 不涵盖未知量相乘、任意非线性或 transcendental 常数；最终产物若改用float仍需单独解释 |
| 首批直接支持一般非线性模型或机器浮点程序 | 覆盖更广公式或实际执行数值 | 方法完整性、unknown、舍入、溢出、NaN和可接受误差需要更多契约；不能仅更改 solver logic 字符串 |
| 固定局部词汇及来源映射 / 导入外部单位词库 | 前者便于明确首批支持；后者增加词汇覆盖 | 两者都必须保留来源、精确解释及支持范围；导入不等于全部转换及量种关系已获操作语义 |

尺度选择不能预先掩盖未来需求。例如频率与角频率之间涉及 `2π`：SI 明确这一关系的重要性；若首批只支持有理仿射系数，就应报告此精确转换未支持，或采用带明确误差依据的近似，不能私下把π当有限小数精确值。[S1、S8]

## 5. 设计访谈真正需要决定什么

以下由需求取舍决定，来源不能替用户选择：

- 阶段六的首批数值范围是否以精确线性/分段线性为起点，还是完成要求必须包含特定非线性或机器浮点任务。应先确定代表任务，再讨论数学片段，避免让用户代替实现者选择内部库。
- 是否要求实际研究数据/模型来自某一用户领域；通用量规则与物理领域模型须分清。
- 交付物需要的是带依据的模型/转换、可直接执行的程序，还是包含对特定机器数值实现的保证；这些承诺的验证义务不同。

以下事实可以由项目自行核查，不应反问用户：单位转换定义、量种/量纲差异、已有程序的支持范围、第三方库可表达的语法，以及所用数值API是否保留精确值。

## 6. 建议保留的反例与验收问题

1. 同一温度点值的 °C/K 转换与阈值、域同步正确；温差不带点值偏移。
2. 同量纲的能量/力矩，或无量纲的质量分数/实体数量，不能自动直接采用。
3. 单位、量种相同，但对象不同、条件不符或被测量不同，保留对象对应和适用性义务。
4. ITS-90 值与热力学温度之间的近似关系不因单位相同而消失。
5. 来源域未覆盖目标域、转换链中间域不相容、分母为零或未建立非零前提，不能静默通过。
6. 输入十进制常量无浮点中转；机器浮点结果不继承精确实数性质；不支持的π、非线性或对数转换明确报告。
7. 名义值的精确表示不抹去原始测量不确定度、校准过程或经验依据。
8. 转换/模型成功保存后可被再次发现；新用途重新建立关系，保留原来源内容及未解条件。

这些是待设计的正确性用例，不声称已经实现或运行通过。

## 7. 一手来源与读取记录

- **S1｜BIPM SI Brochure**，[官方PDF](https://www.bipm.org/documents/20126/41483022/SI-Brochure-9.pdf)，[DOI](https://doi.org/10.59161/AUEZ1291)。实际下载封面为第9版（2019）、V4.01、June 2026；读取英文§2.3.2温度（印刷页129）、§2.3.3（132–133）、§2.3.4（133–136）及§5.4.1。文件 SHA-256：`1122cf38e25b23d780a30607c68f7350b2b6d1f9970a89947aaa87a45ecbb20a`。官方稳定URL内容可能更新，版本与摘要共同限定本次读取。
- **S2｜JCGM VIM3**，在线带注释版：[1.1 quantity](https://jcgm.bipm.org/vim/en/1.1.html)、[1.2 kind of quantity](https://jcgm.bipm.org/vim/en/1.2.html)、[1.9 measurement unit](https://jcgm.bipm.org/vim/en/1.9.html)。读取定义、注释和例子；网页中的2013/2014 annotations 为 informative，不冒称新增规范性要求。
- **S3｜JCGM VIM3**：[2.3 measurand](https://jcgm.bipm.org/vim/en/2.3.html)、[2.26 measurement uncertainty](https://jcgm.bipm.org/vim/en/2.26.html)。读取定义及 Notes；本文仅借其确定量与测量含义，完整不确定度传播另需GUM等依据。
- **S4｜FMI 3.0.2**（2024-11-27），[§2.4.3 Physical Units](https://fmi-standard.org/docs/3.0.2/#_physical_units)、[§2.4.4 Variable Types](https://fmi-standard.org/docs/3.0.2/#definition-of-types)。实际读取因子/偏移方程、relativeQuantity、连接规则及量种不足的说明；不由此声称采用FMI运行时。
- **S5｜QUDT**：[Energy](https://qudt.org/vocab/quantitykind/Energy)、[Torque](https://qudt.org/vocab/quantitykind/Torque)、[DEG_C](https://qudt.org/vocab/unit/DEG_C)、[TemperatureDifference](https://qudt.org/vocab/quantitykind/TemperatureDifference)。服务器本次返回RDF/Turtle，`rdfs:isDefinedBy` 指向3.5.3词表；直接核对完整URI、维度、单位和转换属性。词条中的外部百科链接未作为本研究理论来源。
- **S6｜UCUM 2.2**（2024-06-17），[官方规范](https://ucum.org/ucum)，§21–26。实际读取special units与arbitrary units的定义和运算限制；没有宣称完整UCUM一致性已实现。
- **S7｜Pint 官方文档**，[Temperature conversion](https://pint.readthedocs.io/en/stable/user/nonmult.html)，实际读取非乘法温度单位、delta、加减歧义及默认错误行为。stable为滚动地址，本轮仅作成熟做法参考，未固定或选用Pint依赖。
- **S8｜SMT-LIB 2.7**，release 2024-07-21：[Reals theory](https://smt-lib.org/theories-Reals.shtml)、[QF_LRA logic](https://smt-lib.org/logics-all.shtml#QF_LRA)。实际读取`:values`、`:definition`、`:notes`和QF_LRA的`:language`/`:extensions`。不把实数语义和有理常量混为同一概念。
- **S9｜SMT-LIB 2.7**，[FloatingPoint theory](https://smt-lib.org/theories-FloatingPoint.shtml)，实际读取参数化格式、舍入模式、特殊值、到/从Real的转换及解释。未读取付费IEEE原标准全文，本文只主张已读SMT-LIB规范明示的对应范围。
- **S10｜官方实现资料**，[Python 3.12 fractions](https://docs.python.org/3.12/library/fractions.html)、[cvc5 1.4.2 TermManager.mkReal](https://cvc5.github.io/docs/cvc5-1.4.2/api/python/base/termmanager.html#cvc5.TermManager.mkReal)。实际读取字符串/整数对构造、浮点来源差异及API声明；未运行库排名或用API存在证明整体方法正确性。

初次尝试的SMT-LIB单逻辑页面返回404，已改读官方logics-all中QF_LRA正文。mp-units站点请求返回503、猜测的源码路径返回404，未取得可读正文，因此本文不采用其作为结论依据。其他所列来源均取得正文并进行了定位阅读。
