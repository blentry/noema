# 科学目标

三个 `*.goal.json` 文件是可直接发布的命名图。每个图声明一个目标、所需报告、适用范围和必需的检查。倒立摆和循线模型需要传感器标定；Misra1a 使用组件固定的数据。calibration.json、reversed-calibration.json 和 clamp.json 保留为原始输入。

```sh
.venv/bin/python scripts/accept_library_projects.py /tmp/science-plans --transport mcp
```

脚本逐一发布目标、规划并保存调用记录。可用 `inspect` 导出返回的 `plan_graph`。检索值转换及其概念使用 `.venv/bin/python scripts/accept_semantic_transforms.py /tmp/transform-catalog`。
