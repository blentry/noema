# 本地工程测试工作台

同一个数字测量组件接收电压和采样时刻，导出 KiCad RC 网表、运行 ngspice，再把采样值交给宿主 C 程序和 QEMU 中的 Cortex-M3 固件。循环水场景把它用作温度计，电子秤把它用作称重仪表。两份运行轨迹中的 `root/instrument.component_ref` 应当相同。

## 从空环境运行

在 Ubuntu 24.04 x86-64 WSL、Python 3.12 和 uv 下，从源码仓库或解压的源码包根目录执行。首次安装和取得专业资料需要联网。

```sh
python3 scripts/setup-workbench.py install
python3 scripts/setup-workbench.py fetch
python3 scripts/setup-workbench.py doctor
python3 scripts/setup-workbench.py run --transport both
```

`install` 为项目安装锁定的 lab 依赖组，优先复用已有本机命令。没有免密 sudo 时按 Ubuntu 包管理器解析的依赖把原生二进制解到用户数据目录。PHREEQC 来自固定的 USGS 源码归档，使用配套数据库。默认前缀是 `~/.local/share/kernal-workbench/`，下载缓存是 `~/.cache/kernal-workbench/`，可以通过 XDG 数据与缓存目录指定。启动器为本次进程设置工具和动态库路径。单项重放可用 `run --scenario scale --transport mcp`。

`doctor` 在本机对物性与溶解平衡、数值拟合、整数反例、JSON Schema、RC 阶跃、宿主与 ARM 舍入、STEP 网格与梁挠度分别核对已知答案。资料获取与工具安装完成后，`doctor` 和 `run` 都从本机读取输入。[专业基准与材料来源](benchmarks/README.md)

## 系统场景

| 场景 | 输出、适用条件和负对照 |
|---|---|
| 恒温循环水装置 | 固定压力、充分混合的液态水。控制器按固定周期采样，两次采样间用自适应步长积分热平衡，预测量化温度触发带死区的控制器。用实际电路仿真与固件输出重新检查每次开关决策。终态温度进入稀水样的 PHREEQC 平衡计算，给出石膏饱和指数、元素与电荷平衡。按常热容解析步响应核对轨迹，并在绝热工况验证输入热量与焓差。资格检查用原始配方、压力和终态温度再运行一次 PHREEQC。故意延长采样周期时晚段控温误差须超过界限，温差输入则在连接时被识别。 |
| 悬臂梁电子秤 | 小挠度线弹性直梁。预期与计算的端挠度限为梁长的 5%，对应端部最大斜率约 0.075 rad。CadQuery 建模、Gmsh 两档网格、CalculiX 读取指定位置的应变和端点位移。SPICE 电桥和数字标定生成克数。两点标定载荷由材料明确给定，其他载荷只参加验收。按原始 ADC 码和标定系数独立复算克数。反向载荷应在力学检查失败，反接电桥应在桥路检查失败，米和毫米混用应产生接口缺口。 |

循环水、电子秤和共享测量链在统一组件库维护。首次打开工作区即登记这些定义和固定验收输入。工作台按目标产物发现整机，用卡片给出的包引用发起验收，再检查正常运行、材料交接和故障处理。每个实现和整机的用例都固定输入、独立参考值和检查器。循环水检查能量收支，电子秤检查挠度与载荷。工作台的故障输入、留出材料和独立评分由工程场景维护。[共享测量组件](../library/kernal_library/voltage_sampling/) · [循环水组合](../library/kernal_library/thermostatic_loop/) · [电子秤组合](../library/kernal_library/beam_scale/)

## 看结果与复用

每次运行生成新目录，可用 `--output 路径` 指定。两个传输各有一份工作区和 `calls.jsonl`，其中包含请求、响应和耗时。每例的 JSON 给出材料、快照、计划、执行、判断和实际结果。CLI 打印的负例 `failed` 表示模型检查发现了预置故障。整个验收结果见运行目录的 `success.json` 或 `failure.json`。资格测试通过后，工作台使用同一组输入分别正常运行两台整机。`summary.json` 的 `normal_executions` 给出两次执行的引用，`usage.reuse.child_uses` 给出共享测量组件实际被两个项目采用的记录。单独运行一个场景时会产生一条记录。两个工作区中的库都可以继续检索。

检索探针固定改写需求，加入改名版本以及同名、对象或单位冲突的干扰项，记录首屏召回、完整排名和规划结果。有类型的查询与纯文字查询分别计分。真实 AI 的两份留出任务单独评分。[盲测说明与评分器](blind/v1/README.md)

## 新问题怎样加入

优先选择能复用一件现有工具、同时引入一种新判据的任务。已有的冷链记录器复用温标和时钟转换，补上断采检测，并用独立时间线检查报警时限。将独立预期值和反例随场景提交，先在场景层重现偏差，再根据证据调整领域模型、组件、规划器或检索接口。[冷链项目](../examples/cold-chain/README.md)
