# 领域术语怎样对齐，工程连接需要哪些依据

同一水样的初温 10 °C 对应 283.15 K，温差 10 °C 对应 10 K。两个数值都与温度有关，只有先说清数值代表什么，才知道换算时该不该加偏移。QUDT 把温差列为温度的较窄概念，FMI 用 `relativeQuantity` 区分相对量。[QUDT 原始条目](https://qudt.org/vocab/quantitykind/TemperatureDifference) · [FMI 3.0.2 物理单位](https://fmi-standard.org/docs/3.0.2/#_physical_units)

## 跨领域表示的取舍

| 做法 | 它能保留什么 | 接入另一个领域的代价 |
| --- | --- | --- |
| 共享领域词表 | 多方可以引用同一概念，保留各自语言的标签 | 对样品、基准和用途仍要给出实例或条件。 |
| 系统模型交换 | 端口方向、特征、连接和模型内的约束 | 要确定一次计算从哪里取值、往哪里交付，还需解释连接的方向和时间含义。 |
| 局部模型之间显式映射 | 各方可保留自己的精确定义 | 每条映射有方向、适用条件和来源，多跳使用需要核对条件能否共同成立。 |
| RDF/OWL 与 SHACL | 类属、公理、可检查的关系以及资料形状 | 采用方需固定版本和导入范围，并为实际数值变换提供实现与依据。 |
| 比较名称、结构或文本相似度 | 能在缺少共享标识时找出可能的对应 | 两台相同型号的传感器可以有相同字段，具体对象身份还要另查。 |

### 从系统模型取得方向

SysML 2.0 Part 1 §7.12 允许嵌套端口和 `in/out/inout` 特征，§7.13–7.16 区分连接、绑定和流。双向端口或两个值相等的约束，单独看都无法确定计算顺序。KerML 提供命名空间、类型与特化；量与单位有专门的领域库。判断交换能保留哪些承诺，要分别核对抽象语法、模型交换和语义。[OMG SysML 2.0 Part 1，§2、§7.12–7.16、§9.8](https://www.omg.org/spec/SysML/2.0/Language/PDF) · [OMG KerML 1.0，§7.2.5、§7.3.2、§10](https://www.omg.org/spec/KerML/1.0/PDF) · [OMG 量与单位标准库](https://www.omg.org/spec/SysML/20250201/Quantities-and-Units-Domain-Library.kpar)

SSP 在连接上区分单位换算与额外的线性或枚举转换。两端若重复应用偏移或比例，模型拓扑相同，结果也会改变。[OMG SysML](https://www.omg.org/spec/SysML/2.0/) · [SSP 2.0 连接转换](https://ssp-standard.org/docs/2.0/#_lineartransformation)

OMG 的规范定义模型语言；SysML v2 Pilot Implementation 提供了可供对照的解析与建模工具。核对某项导入能力时，可以用同一个模型比较规范中的含义、工具读出的元素和留在目标图中的关系。[SysML 参考实现，固定修订](https://github.com/Systems-Modeling/SysML-v2-Pilot-Implementation/blob/82d26f18a72569263f1971e1156c0f5f100e0b05/README.adoc)

### 主题、类属、形状和观测

这些方案在“同一个词能指什么”上有实质区别。KerML §7.3.2.3 的特化指实例集合包含，允许多重特化及外延相同的环；SKOS 的主题上下位则用于组织概念。即使特化在源语言内成立，也须确认目标端口的序列化和工程承诺。Almeida 等对 KerML/SysML 的分析还区分形式解释与现实指称，讨论角色、关系和时间。该论文分析 2024 年 Beta 2，此处用其区分概念的方法；正式语言构造以上文核对的 SysML 2.0（formal/2026-03-02）和 KerML 1.0（formal/2026-03-01）为准。[Almeida 等，ER 2024 §§3、5、6](https://ris.utwente.nl/ws/files/479466187/978-3-031-75872-0_8.pdf) · [KerML 正式规范](https://www.omg.org/spec/KerML/1.0/PDF)

- **SKOS** §§5、8、10 给概念提供多语言名称、主题层级和跨词表匹配。`exactMatch` 允许跨较广范围的信息检索替用并有传递性；`closeMatch` 未声明传递。即使资料发布者使用 `exactMatch`，其词义也不包含“输入数值相同、使用同一标定、满足这个检查器”。建议保留原谓词和证据，把可执行的关系单独声明。[W3C SKOS Reference](https://www.w3.org/TR/skos-reference/#mapping)

- **OWL 2** 的开放世界语义允许暂时没有记录某项事实。EL 可高效处理受限语言内的分类，QL 适合查询改写，RL 可用规则物化。Baader、Brandt、Lutz 证明了特定 EL 扩展中包含判断的可处理性；ELK 给出了基于推导后果的实际分类器。复杂度结论针对规定的逻辑片段。即使分类完全正确，具体端口缺少所需参考系时仍须报告未建立。[W3C OWL 2 Profiles §§2–5](https://www.w3.org/TR/owl2-profiles/) · [OWL 2 Primer](https://www.w3.org/TR/owl2-primer/) · [Pushing the EL Envelope，IJCAI 2005](https://ijcai.org/proceedings/2005/0015.pdf) · [ELK 原论文](https://ceur-ws.org/Vol-858/ore2012_paper10.pdf)

- **SHACL** 依据显式数据、形状和目标产生验证报告。**SOSA/SSN** 区分观测对象和被观测的性质。两个水箱都可以有水温，辨认这一次温度读数属于哪个水箱，需要观测对象的身份。[W3C SHACL §§1.5、3](https://www.w3.org/TR/shacl/) · [W3C/OGC SOSA/SSN](https://www.w3.org/TR/2017/REC-vocab-ssn-20171019/)

- **QUDT＋UCUM** 可以供应量种、量纲、单位和单位代码。VIM 1.2 明确以力矩和能量说明相同量纲可对应不同量种。UCUM 花括号注释没有单位语义；其特殊单位还可包含函数型换算。应保存原始单位代码及大小写，按支持范围解析。有单位库可以复用，工程对象、样品基准、几何姿态和测量标定仍由领域解释。[JCGM VIM 1.2](https://jcgm.bipm.org/vim/en/1.2.html) · [QUDT 概念模型](https://www.qudt.org/) · [UCUM §§6、12、21](https://ucum.org/ucum)

比较两个 RDF 文件时，可以用 RDFLib 读取原始三元组，展开前缀后对照 IRI、谓词和字面量。两个节点的中文标签相同，仍可能指向不同对象；把文件改用另一种序列化，也可以保留原来的标识和断言。[W3C RDF 1.1 的 IRI 定义](https://www.w3.org/TR/rdf11-concepts/#section-IRIs) · [RDFLib 文档](https://rdflib.readthedocs.io/)

### 局部映射的成本

Halevy 等的 **Piazza** 让各 peer 发布自己的 schema，并在相邻 peer 间声明映射；查询沿映射改写。新领域可以先接通一个邻居，系统不要求先建共同模型。代价取决于映射语言。其 §3 定理 3.1 对论文的 PPL 给出一般情形下合取查询 certain answers 不可判定，以及受限的无环包含映射情形的多项式数据复杂度。Fagin 等进一步证明，特定的关系型 source-to-target 元组依赖对映射组合一般不封闭。两项结论涉及关系查询和逻辑表达能力；Noema 的有限图上寻路有更简单的边界。对 Noema 的启发是保存逐跳条件，只有能说明整个组合成立时才给出直达结论。[Halevy 等，Piazza §§2–4，作者机构全文](https://repository.upenn.edu/server/api/core/bitstreams/b9d77acb-ef0b-47ec-996b-f9570523a074/content) · [Fagin 等，PODS 2004](https://research.ibm.com/publications/composing-schema-mappings-second-order-dependencies-to-the-rescue)

举例说，PHREEQC 的输入手册分别定义每升、每千克溶液和每千克水的浓度基准。把钙含量从每千克水换到每千克溶液，需要知道同一样本的水与溶液的质量比。记录映射时可列出两端的术语、方向、成立条件与依据。SSSOM 提供标注映射来源和方法的字段。[USGS PHREEQC，SOLUTION 行 5–6](https://wwwbrr.cr.usgs.gov/projects/GWC_coupled/phreeqc/html/final-56.html) · [SSSOM 论文](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC9216545/fullTextXML) · [映射字段](https://mapping-commons.github.io/sssom/dev/Mapping/)

## 查找候选对应的算法

| 方法与出处 | 利用什么信息 | 在工程资料中的用法和边界 |
|---|---|---|
| 标识符精确查找、语言标签、倒排检索 | 同一 IRI、已声明别名、定义里的词；SQL/FTS5 可在本地运行。 | 先按原标识或带语言的别名取候选。中文两字词如“温差”“力矩”应走精确别名入口；FTS5 trigram 的全文查询无法命中不足三个 Unicode 字符的输入。自然语言搜索可规范化文本，单位符号独立区分大小写。[SQLite FTS5 §4.3.4](https://www.sqlite.org/fts5.html#the_trigram_tokenizer) |
| Cupid | 名称、词义、数据类型及 schema 的结构位置。 | 比较新端口和已有端口的名称、邻近字段与种类，用于建议可能的对应。相同结构的水箱 A、B 仍可能是不同对象。[Madhavan、Bernstein、Rahm，VLDB 2001 §§4–7](https://www.vldb.org/conf/2001/P049.pdf) |
| Similarity Flooding | 在两张模式图上用邻居的一致性迭代传播节点对的相似度，从候选中筛出匹配。作者报告附录 D 指出单次迭代代价随传播图边数增长，两侧输入边很多时配对图也可能很大。 | 比单看名称更能找出异名同构，结构对称时仍可能把两支相同型号的传感器对调。用它提示可能的桥，保留映射方向和工程依据。[Melnik 等，Stanford 技术报告 §§3–4、9、附录 D](https://web.archive.org/web/20230219204744id_/http://ilpubs.stanford.edu:8090/497/1/2001-25.pdf) · [ICDE 2002](https://doi.org/10.1109/ICDE.2002.994702) |
| LogMap | 从词法锚点开始，结合结构索引、局部逻辑检查和映射修复。论文的近似推理能检出一部分逻辑冲突。 | 大规模导入可用这类方法发现可疑映射；没发现冲突只表明当前规则未找到反证。词包很小时，简单检索与明文映射更容易核查。[Jiménez-Ruiz、Cuenca Grau，ISWC 2011 §2](https://www.cs.ox.ac.uk/isg/projects/LogMap/papers/paper_ISWC2011.pdf) |
| Sentence-BERT 或其他语义向量检索 | 把句子编码成向量后按余弦相似度检索，适合名称改写和长定义。 | 作者或外部 AI 找不到词时可选。中文/跨语种应选择覆盖相应语言的固定模型。数学接近的向量没有蕴含关系；检索到“点值”和“差值”后仍要让作者或结构化上下文消歧。[Reimers、Gurevych，EMNLP 2019](https://aclanthology.org/D19-1410/) |
| 有限类型图与契约包含 | 在获准关系上按方向查可达路径，并检查这一端口需要的额外条件。行为子类型理论要求替代者的前置条件和保证满足调用方。 | 用于可解释的确定性检查。只允许承诺已明确且表示兼容的细化关系，图路径不能证明任意程序的行为等价。Liskov–Wing §5.2 的可替代思想在此用作规则设计依据。[Liskov、Wing，ACM TOPLAS 1994](https://www.cs.cmu.edu/~wing/publications/LiskovWing94.pdf) |

在固定的有限类型图中，沿准许的边找一条可达路径，单次广度优先搜索最坏为 O(V+E)。如果边额外要求某次标定、一个采样时钟或独立测量，就要另外找到这些事实。检索实验还需分别记录找回正确候选的比例和错误放行的比例，两个指标回答不同的问题。

## 用例怎样区分几种方法

| 输入情形 | 需要核实的条件 |
| --- | --- |
| 两种语言都把不同概念简写成 T | 标签语言、定义与稳定标识。 |
| 升温 10 °C，目标需要初温 | 温差可换算为 10 K，初温仍需要一个参考点。 |
| 力矩与能量具有相同量纲 | 量种、物理解释和目标端口的用途。 |
| 两个整数都叫时间戳 | 时间基准、计数周期、设备身份及同步锚点。 |
| 两个端口共享同一温度类型 | 测量对象、采样条件和数值保证。 |
| 模型含双向连接 | 源模型的约束及投影中保留的方向和执行含义。 |

这些反例用于比较方法。新领域的真实召回率、误配率和作者维护时间仍需独立数据测量。Noema 的作者格式和支持的规划规则分别见[本体扩展指南](../architecture/07-interfaces-and-packs.md)和[规划说明](../architecture/04-planning-gaps-composition.md)。
