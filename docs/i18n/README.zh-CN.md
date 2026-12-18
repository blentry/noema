<p align="center"><img src="../assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>显式工程过程</samp></p>
<p align="center"><strong>核心</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components/blob/main/docs/i18n/README.zh-CN.md">组件库</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui/blob/main/docs/i18n/README.zh-CN.md">终端查看器</a></p>

<p align="center">
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
  <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.pt-BR.md">Português</a> · <a href="README.ru.md">Русский</a>
</p>

---

**明确定义过程，执行工作，逐项追溯结论的证据。**

Noema 是供个人与 AI 工具在本机使用的工程过程内核。作者明确选择根组件和方法，声明输入与步骤。`discover` 返回候选组件，供作者选择。

组件采用 `noema.component/1` JSON 定义，包含有类型的输入输出、显式过程与限定范围的主张。编译生成 `Program`。过程可使用递归 `call`、Python/命令/CWL `run`、有类型的 `ask`、`switch`、有界 `repeat` 和具名 `parallel`。

核心可以独立使用本地文件和定义。克隆组件库后，可用 `open_project(libraries=[...])` 指定可选库。所选方法需要的运行环境由其驱动显式声明。

## 本地使用

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

可用以下相同命令添加可选组件库。

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

五个入口为 `open_project`、`discover`、`advance`、`inspect`、`operate`。`advance` 的 `action` 是 `start`、`resume` 或 `revise`，`mode` 是 `preview` 或 `run`。

`discover` 用 `offset` 和 `limit` 返回确定性排序的精简 `components`、`leads` 数组，分页信息位于 `pages`。可选 `metadata.aliases` 提供多语言检索词。明确选择后，用 `inspect(component=ref, libraries=[...])` 读取完整定义、有类型的 IR 和素材；组件、运行、操作三种检查互斥。 每页最多 100 项。`match` 解释规范化查询、参与匹配的描述字段、排序等级及精确概念或关系过滤。

`advance` 默认返回精简展示与完整记录的指针，小型标量可附原值，不静默截断值。`detail=true` 返回完整规范结果，展示选项不计入幂等摘要。预览采用运行时的绑定和控制语义，不执行科学计算，也不更改答案、缓存或材料状态；缺失输入与选择、延后计算结果、错误分别呈现。仅所选分支按需消费输入，显式无效值报错，`None` 是须通过模式校验的已提供值。

类型化方法映射采用 `{"inputs":{slot:offered},"outputs":{slot:offered}}`，同名补全后必须为完整双射，不推断单位或协议转换。`extract` 默认以 `invocation="root"` 选择实际完成的帧，也可选择已记录的嵌套调用，递归固定动态选择与来源。开放输入同时移除默认值及其来源。 `open_methods` 使用精确局部路径，可含嵌套调用路径，不接受数字序号。

评估范围为生命周期核验与同源普通代码成本审计，不包含付费模型研究，也不据此宣称人或 AI 的效率提升。

`operate` 的 `inspect_lead` 读取已选来源，`select_lead` 按 `reference`、`method` 或 `evidence` 用途明确取用，`recheck` 不执行科学代码而复核已记录证据。`impact` 在明确连接工程的运行记录和交付回执中定位精确引用，不判断科学结论。`withdraw` 与 `restore` 将撤回和恢复追加到 workspace 历史。撤回期间当前复核会反映影响，原始判定保持不变。

过程状态与主张结论分别记录。结论可为 `pass`、`fail`、`conditional`、`unknown` 或 `conflict`。选择答案记录方法选择，事实、假设与证据保留各自的来源和条件。

本地 SQLite 账本保存运行、事件、问题和检查结果，SHA-256 标识固定字节。纯计算仅在契约、输入、代码和环境完全匹配时复用；读取和外部动作重新执行。材料状态与模拟来源分别记录。

## 继续阅读

[English](../../README.md) · [Architecture](../architecture/README.md) · [Process definitions](../architecture/processes.md) · [Interfaces](../architecture/local-interfaces.md) · [Evidence](../architecture/evidence-and-assessment.md)
