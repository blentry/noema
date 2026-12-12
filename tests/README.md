# Noema 测试

测试按行为分组，共用夹具放在 `support/`，发行验收放在 `release/`。在仓库根目录运行以下命令。

```bash
uv run --locked python -m tests
uv run --locked python -m tests knowledge
uv run --locked python -m tests semantics
uv run --locked python -m tests planning
uv run --locked python -m tests execution
uv run --locked python -m tests evidence
uv run --locked python -m tests interfaces
uv run --locked python -m tests release
```

默认入口运行六组行为测试，然后从当前工作树构建源代码包和 wheel，在干净环境中检查安装后的 MCP 进程、跨进程恢复和判断记录。`release` 只运行发行验收。

目录职责如下。

- `knowledge/` 覆盖文件库、发布、复用审查、治理和离线包。
- `semantics/` 覆盖 RDF、BFO 语义范围、推理、本体适配和 SysML/KerML 导入。
- `planning/` 覆盖检索、连接、候选路线、实现选择和阶段规划。
- `execution/` 覆盖流程运行、CWL、端口值、外部动作和恢复。
- `evidence/` 覆盖资格、范围、测量、科学复用和证据结论。
- `interfaces/` 覆盖 MCP 协议、工程目录和本地接口。
- `support/` 只放跨组共享的构造器和夹具，不放测试断言。
- `release/` 放发行包清单核对和安装后验收。

新增测试先放入行为最接近的一组。需要共享数据时扩展 `support/` 的夹具接口，避免测试模块相互导入。
