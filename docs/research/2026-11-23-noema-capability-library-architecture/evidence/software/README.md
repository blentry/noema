# 工程软件实验重放

所有脚本只使用本地公开样例、数值模型及临时工作目录。通过时打印英文 JSON，工具不可用、输入超出样例预期或验收失败时以非零状态退出。执行命令以仓库根目录为工作目录。保存的输出记录了本次 WSL2/Linux x86-64 工作站的版本与测量。

| 入口 | 输入和前提 | 样本输出 |
|---|---|---|
| `controls.py` | 仓库 Python 3.12 环境中的 NumPy 2.5.5、SciPy 1.18.1，仓库内公开 Misra1a 数据。单线程运算 | [两组控制仿真、反例与 NIST 拟合](controls.result.json) |
| `eda.py` | Linux 原生 KiCad 10.0.4 含 demos、Debian/Ubuntu libngspice0 42、arm-none-eabi-gcc 13.2.1；脚本从 `/usr/share/kicad/demos` 读取，亦可指定 `KICAD_DEMOS`。独立进程 `spice_worker.py` 运行导出的样例网表 | [integration：ERC、DRC、整流波形与 ELF](eda.result.json) |
| `beam.py` | 单独 Python 3.12 环境，CadQuery 2.8.0、Gmsh 4.15.2、Linux 上可执行的 CalculiX 2.21。脚本读取 `CCX` 或从 PATH 查找 `ccx` | [solution verification：两层有限元网格与解析对照](beam.result.json) |

```sh
evidence_dir=docs/research/2026-11-23-noema-capability-library-architecture/evidence/software
OPENBLAS_NUM_THREADS=1 .venv/bin/python "$evidence_dir/controls.py"
.venv/bin/python "$evidence_dir/eda.py"
# Run in the separate environment containing CadQuery, Gmsh and access to ccx.
OMP_NUM_THREADS=1 python "$evidence_dir/beam.py"
```

机械实验实测使用独立虚拟环境中的 CadQuery、cadquery-ocp 7.9.3.1.1 和 Gmsh 的 Linux wheel，以及 Ubuntu 软件包 `calculix-ccx=2.21-1`。可将 Ubuntu 软件包及其动态库解压至个人目录，通过 `CCX`、`LD_LIBRARY_PATH` 指定求解器并保持系统依赖隔离。实验按 X 轴建直梁，固支根端所有位移，自由端中心施加向下点载，采用 C3D20 体单元。脚本使用有方向的自由端位移和预定容差判定。网格尺寸、单元数、理论解和实际解均写入输出。[CadQuery](https://cadquery.readthedocs.io/en/latest/importexport.html) · [Gmsh](https://gmsh.info/doc/texinfo/gmsh.html) · [CalculiX](https://www.calculix.de/)

电路实验记录来源原理图、走线文件、模型库 SHA-256，DRC 的两处 `copper_edge_clearance` 作为违规正例。重放对照规则集和解析出的条目。原始 KiCad JSON 含日期，固件字节可受工具链构建细节影响，验收分别采用规范化规则检查和 ELF 结构检查。NIST 来源为原件字节摘要 `9d3194d537d9a6bbf92eb819504070923a1885d0191f40b6b3aaeedd130b98e2`；统一 LF 后使用脚本验证的 `8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974`。[NIST Misra1a](https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat)

数值阈值、模型适用域和工具选择见[工程验证](../../12-appendix-tooling-and-fit.md)。这些实验验证软件的局部行为与跨工具输入输出，完整的搜索、回交、恢复和跨项目运行属于[运行时交付](../../10-roadmap.md)。

## 从正式条目重放 Misra1a

[数据条目](../../examples/entry/misra1a-data.valid.json) 的 `payload.blob_ref` 指向[仓库内原始文件](../../../../../src/kernal/datasets/Misra1a.dat)的实际字节。当前 LF 文件的摘要恰好等于换行规范化后的摘要。上游 CRLF 原件摘要单列于[来源记录](misra1a.provenance.json)。拟合条目绑定可执行脚本和固定环境，测试门槛和参考值写入用途目标。实际结果与检查器、环境摘要一并通过证据包引用。[拟合能力](../../examples/entry/misra1a-fit.valid.json) · [用途目标](../../examples/goal/misra1a.valid.json) · [裁决包](../../examples/assurance/misra1a.valid.json) · [运行环境](misra1a.epoch.json)

```sh
evidence_dir=docs/research/2026-11-23-noema-capability-library-architecture/evidence/software
OPENBLAS_NUM_THREADS=1 .venv/bin/python "$evidence_dir/misra1a.py" src/kernal/datasets/Misra1a.dat
python3 "$evidence_dir/check_misra_refs.py"
```

独立重放核对源数据、两项参数及 RSS。第二条命令离线解析样例中的原始字节引用，核对数据到模块再到目标的端口，读取已保存的实际数值并按用途目标重新判断。[本次拟合输出](misra1a.result.json)
