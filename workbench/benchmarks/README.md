# 基准与专业题库

从源码仓库或解压的源码发行包根目录运行下列命令。此清单固定专业题目的来源、版本、许可说明、内容摘要和判分依据。测试代码读取仓库内 NIST Norris / Misra1a 小文件；其他题库由 `python3 scripts/setup-workbench.py fetch` 获取到 `~/.cache/kernal-workbench/data`，不把大文件复制进仓库。

首次准备通过 `install` 和 `fetch` 完成，之后 `doctor` 可以离线运行。

```sh
python3 scripts/setup-workbench.py install
python3 scripts/setup-workbench.py fetch
python3 scripts/setup-workbench.py doctor
uv run --group lab python -m unittest discover -s tests -p test_lab_benchmarks.py -v
```

判分器不联网，不自动下载。缺少缓存时明确失败并提示先运行 `fetch`。每个判断保留来源标识、用例标识和预期结论。数值题是实现与公开参考值的一致性检查；它不代表真实设备测量。

选入范围：NIST 认证回归参考、IAPWS 水物性程序校验点、USGS 官方 PHREEQC 石膏/硬石膏相平衡例子、cvc5 整数求解反例，以及 MIT 许可的 JSON Schema Test Suite 正反例。其他专业题库先记录来源与许可，再单独选择小型、可复现的用例。
