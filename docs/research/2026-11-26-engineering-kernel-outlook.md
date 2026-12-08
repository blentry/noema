# Noema 的用途和前景

2026-11-26，按单人、本机、安装后离线的产品定位评估。“按预期完成”指正式架构能稳定工作，领域组件仍须有人提供。作者持续节省多少工时、其他人是否会采用，都应作为结果来衡量。[产品边界](../architecture/README.md)

**我的判断是，个人在相近工程上反复迭代时，kernal 的实用前景较好。向同行扩散，最有机会的是带真实材料、工具和验收方法的专业组件包。成为通用研发平台的依据很弱。** 三种用途分别取决于同一人能否省去重复劳动，别人能否独立完成新任务，以及已有工具生态是否值得为此改变工作方式。

## 模型和工程软件正走到哪里

- **AI 已经能重写相当一部分仿真代码。** 2026 年 GPUPhysBench 预印本考查 50 道 GPU 物理仿真编程题。六种模型与代理的组合中，最好的两组在单次尝试中通过全部 50 题。速度表现最好的一组，仅在 22% 的题目达到专家实现速度的九成。题目给定了任务和测试条件。我的推断是，容易重写的代码包装会越来越难体现积累的价值，经过复杂工况或性能验证的实现仍有复用理由。[GPUPhysBench 论文](https://arxiv.org/abs/2609.35639)
- **仿真跑完后，工程目标仍可能大量落空。** 2026 年 EasyFoam 预印本在同一模型、相同执行预算和 57 道留出 OpenFOAM 题目下比较两版专业技能库。更新前有 18 题通过整体验收，更新后有 27 题通过。更新后实际执行完成了 54 题。整体验收还检查数值稳定性等条件，以及工程关心的量是否符合要求。这是作者对自身系统的实验，支持把专业经验固化并检验，也说明专业代理可以沿着另一条路线解决相似问题。[EasyFoam 表 3 及评测定义](https://arxiv.org/html/2611.14525v1#S4.T3)
- **工程软件本身也在变得更容易由 AI 操作。** 西门子在 Simcenter EDEM 2026.1 中开放 JSON 仿真定义，文档演示了让代理修改参数和组织仿真流程的方式。Ansys ModelCenter 已经能把多种工程软件接成工作流、建立工作流库，并将分析与系统需求关联。越是只涉及一个成熟软件的常规任务，用户越有理由直接在原来的环境中完成。这两份厂商材料能说明已有功能，实际节省工时仍需对照测量。[Siemens EDEM](https://blogs.sw.siemens.com/simcenter/automate-dem-simulation/) · [Ansys ModelCenter](https://www.ansys.com/products/connect/ansys-modelcenter)
- **模型交换和计算追溯也有成熟基础。** AiiDA 自动记录输入、计算、输出之间的关系并保存工作流检查点。FMI 官方报告有 290 多款工具支持其动态仿真模型交换标准。NASA 的建模与仿真标准要求项目定义验收条件，并在模型开发和使用时评估可信度。对 kernal，更有区分度的考验发生在工程对象改变以后。外部 AI 需要从个人库找到适用组合，指出仍缺的材料，再给出可核查的本次验收依据。[AiiDA 文档](https://aiida.readthedocs.io/projects/aiida-core/en/stable/intro/index.html) · [FMI](https://fmi-standard.org/) · [NASA-STD-7009B](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) · [kernal 的目标和执行记录](../architecture/02-domain-model.md)

## 仓库给出了多强的证据

循环水和电子秤是两个有实质差异的系统。前者用数字测量链监测温度并控制加热，后者把梁的应变和电桥读数换算为质量。现有工作台的两条运行轨迹固定了同一测量组件。负例能分别暴露采样太慢、载荷方向或桥路接反等问题。由此可以确认，用同一内核组合不同工程软件、复用局部实现、检查有具体物理含义的失败，这三件事在这些软件模型里可行。[工作台及负例](https://github.com/blentry/noema/blob/5262dacc625bef99cb4cdca377fc3121352a4c49/workbench/README.md) · [验收实现](https://github.com/blentry/noema/blob/5262dacc625bef99cb4cdca377fc3121352a4c49/workbench/runner.py)

2026-11-26 的工作台记录暴露了检索问题。水和秤的两个中文改写查询，单用文字时都返回零个候选。给出正确产物类型后，原件与改名版本排在第一、第二，物理对象不符的候选也排到了第三。后续规划检查拒绝了对象错误与单位错误的候选。首屏能看到选项，仍然要判断适用性。两条固定改写只代表这两次检索。两道留出题也有独立评分器，本机成绩记录的答题者是固定程序，真实 AI 的成绩标为 `unrun`。[检索探针](https://github.com/blentry/noema/blob/5262dacc625bef99cb4cdca377fc3121352a4c49/workbench/retrieval.py) · [校准及评分命令](https://github.com/blentry/noema/blob/5262dacc625bef99cb4cdca377fc3121352a4c49/workbench/blind/v1/README.md)

规划器可核对候选的类型、端口条件和适用范围，实际产物要交给相应检查器。工程师若选错模型、漏写验收项，系统仍可能对一个现实中错误的设计给出通过记录。在循环水或电子秤模型上通过的软件试验，支持的是指定参数下的计算结论。评估实际设备还需要独立测量、校准和误差分析。[组合规则](../architecture/04-planning-gaps-composition.md) · [科学判断的范围](../architecture/06-assurance-evidence.md)

## 作用有多大，取决于哪种使用场合

| 场合 | 前景判断 | 决定实际价值的条件 |
|---|---|---|
| 作者反复做相关机电、测量、控制项目 | 较好，局部环节可能省下大量重复劳动 | 同一测量链、标定或故障检查能用在后续真实项目。调用次数之外，还要计算第一次整理接口与日后维护的时间。 |
| 其他工程师使用某个专业包 | 有条件的中等潜力 | 一位不熟悉库的人拿到新的对象和材料，能独立完成交付，也能识别超出模型适用范围的输入。若每次仍需作者亲自解释，传播成本会很高。 |
| 跨学科的通用研发平台或大规模商业化 | 现有依据弱 | 各领域已有模型、术语、工具和基准。持续维护科学判据需要专业人力。采用意愿、外部维护者和付费需求都缺直接数据。单人本机定位本身可以成立。 |

即使机制全部完成，经济价值仍取决于任务重复率和出错成本。一次性问题若用现有脚本很快就能完成，写契约和维护检查可能增加总工时。若同一测量链或验收条件连续用在多个项目，一次查明的单位、方向或采样问题可能提前拦住后续多次返工。检查器所依据的模型也会出错，重复使用时会放大这种错误，因此独立参考值、反例和实物测量的质量直接决定上限。[现行作者与领域模型](../architecture/07-interfaces-and-packs.md) · [工作台的参考值与负例](../../workbench/benchmarks/README.md)

最能改变判断的是一次有公平对照的新项目交付。给同一模型相同的源码、工具、资料、时间预算与盲测任务，一组可直接使用脚本、说明和已有测试，另一组还能使用 kernal。独立检查交付是否正确、是否放过严重错误，再记录人工干预时间、总耗时、真正复用的旧组件和维护成本。两道现成盲题可测已知任务族，另需至少一种未预装整机的新任务检验重新组合。若后续项目累计省下的工时持续覆盖首轮建库和维护成本，个人工具的前景就有了实测支撑。若陌生使用者也能复现收益，才有理由上调推广前景。冷链项目也提供了两种方法的交叉评测入口，可据实际会话分别记录编写、执行与返工时间。[水浴与电子秤盲测](https://github.com/blentry/noema/blob/5262dacc625bef99cb4cdca377fc3121352a4c49/workbench/blind/v1/README.md) · [冷链交叉评测](../../examples/cold-chain/README.md)

## EasyFoam 有多大，与 kernal 重叠在哪里

截至 2026-11-26，论文对应的是中科院自动化所等单位六位作者署名、CAS-CLab 公开的 EasyFoam。仓库创建于 10 月 12 日。作者把公开版本定位为工程研究软件，范围限于 OpenFOAM Foundation v13 的单区域流体仿真。另一个同名项目 adilch/EasyFOAM 是 OpenFOAM 的桌面图形前端，其统计单列。[论文及作者](https://arxiv.org/abs/2611.14525) · [作者仓库](https://github.com/CAS-CLab/EasyFoam) · [同名桌面软件](https://github.com/adilch/EasyFOAM)

**研究投入具体，公开社区仍小。** 论文用原有 126 道 FoamBench 题和新增 100 道 ExtFoamBench 题评测。举一个难题组的结果，初始技能库在 100 道扩展题中有 72 道跑完，6 道通过完整验收。仓库快照含 23 份名为 `SKILL.md` 的入口文件和 45 个 Python 文件，这些是判断实现体量的线索。核查当日 GitHub 记录 1 个星标、0 个复刻、2 位有署名提交的贡献者。Hugging Face 题库显示近一个月下载 314 次，OpenAlex 记录被引 0 次。下载计数不能用于估算独立工程用户数，新论文的引用还存在收录时滞。此次查到的是作者实验和开放下载，公开工业部署规模仍未知。[论文表 1](https://arxiv.org/html/2611.14525v1#S4.T1) · [代码树快照](https://api.github.com/repos/CAS-CLab/EasyFoam/git/trees/c29d11f99ed37235dead98fd25ac7e29cb2b5efe?recursive=1) · [仓库统计](https://api.github.com/repos/CAS-CLab/EasyFoam) · [贡献者](https://api.github.com/repos/CAS-CLab/EasyFoam/contributors) · [数据集统计](https://huggingface.co/datasets/Eurus132/ExtFoamBench) · [引文索引](https://openalex.org/W7226038105)

**两者都管证据、恢复和经验复用，分歧在于交付什么。** 对一个流体问题，EasyFoam 指导有文件和命令执行能力的 AI 把需求写成具体算例，选择模型、网格、边界条件和求解方法，再检查数值及用户关心的物理量。经过验证的修复可以经人审后更新技能库。kernal 则接收外部 AI 整理的目标，从已登记的数据、代码与组合中选路线，用端口和契约检查一个工具的结果能否交给下一个工具，固定组件版本和材料，再为这次用途留下判断。它在电子秤与循环水装置间复用测量链，正好体现跨工具的价值。若某条流体仿真流程能暴露稳定接口、物理限制和可检查输出，原则上可以被封装成 kernal 的一个组件。这是潜在分工，尚无两者已经集成的证据。[EasyFoam 公开设计](https://github.com/CAS-CLab/EasyFoam/blob/c29d11f99ed37235dead98fd25ac7e29cb2b5efe/README.md) · [kernal 的组件与用途判断](../architecture/02-domain-model.md)
