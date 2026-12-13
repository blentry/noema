# 组件文件库 v2

`publish` 让当前工程能用一份修订。`admit` 才把这份修订、实际依赖和材料放进可复制、可用 Git 管理的共享库。两步得到相同的图 IRI 和图摘要。其他工程可以共用这个库，但不会自动拿到作者的目标、运行结果和判断。

## 选择目录

| 启动参数 | 工作区 | 组件文件库 |
| --- | --- | --- |
| 均省略 | 标准数据目录下的 `noema/workspace` | 标准数据目录下的 `noema/library` |
| 仅 `--workspace W` | `W` | `W/library` |
| 仅 `--library L` | 默认工作区 | `L` |
| `--workspace W --library L` | `W` | `L` |

标准数据目录取绝对路径 `$XDG_DATA_HOME`，未设置或为相对路径时取 `~/.local/share`。已有文件库可以直接用 `--library` 指向，也可以将标准库目录链接到它。目录选择在 MCP 服务启动时生效。调用工具时的 `project_root` 表示本次工程目录。

每次请求都读取工程目录的 `.noema/project.json`，第一次使用时原子创建 `id`（`urn:uuid:...`）。工程改名或移动时保留这个文件即可；新工程应有自己的 UUID。`open-project` 还会列出 `.noema/tasks/` 下的任务笔记。

工作区 `W/projects/<uuid>/` 保存本工程的 `dataset`、`objects` 和材料文件名，目录名是不带 `urn:uuid:` 的 UUID。工程共用 `W/workspace.lock`、修订处置日志和实物使用约束。一个工程用过的实物，换个工程不代表它回到了原状态。

## 登记与收录

1. 用 `blob(file=绝对路径)` 登记材料，把返回的摘要写进声明。`publish(kind="knowledge", document=具名JSON-LD图)` 或用 `file` 代替 `document`。登记检查图、材料是否齐全及字节摘要，返回 `graph`、`digest`、`kind`。相同内容重复登记保持幂等；更改内容必须给出新的修订图 IRI。
2. 用 `admit(graph=修订图IRI, preview=true)` 查看 `reuse_candidates`、`review` 和 `library_files`。比较范围是当前工程和库里可用的修订，排除待收录图自身。依赖的组件或独立实现要先分别收录；无组件、无实现的辅助声明可随依赖一起入库。目标、计划和运行记录不入库。
3. 阅读比较结果后，用 `admit(graph=修订图IRI, review=预览摘要, decision=作者决定)` 收录。`decision` 只含下面五个非空字段，`author` 是绝对 IRI，`choice` 取 `create`、`revise`、`refine`、`compose`、`replace` 或 `complement`。

```json
{
  "author": "urn:author:bench",
  "choice": "complement",
  "reason": "已有流程只适用固定安装，本次补充夹具安装",
  "boundary": "室温、单探头、夹具固定",
  "evidence_limits": "尚无高温条件的校准数据"
}
```

若比较结果已变，返回 `status="review_changed"` 和新预览，此时没有收录。已收录的修订重放原预览或原决定，修改决定或摘要会报错。正式回执含 `admission`，`library_files` 列出包含清单在内的相对路径。交付文件库时把清单与它引用的文件一起移交。

## 清单格式

库根目录的 `library.json` 列出当前提供的修订。只接受格式 2，空清单为：

```json
{"format":2,"revisions":[]}
```

每项修订登记以下字段。路径以库根为基准，已发布文件位于 `components/` 下。

| 字段 | 含义 |
| --- | --- |
| `graph`、`kind` | 唯一的修订图 IRI 和图的用途。声明引用的知识、模型或本体修订各有自己的条目。 |
| `path` | 声明文件的相对路径，布局为 `components/<组件或图标识>/<修订标识>/declaration.jsonld`。目录名由内核根据 IRI 生成。 |
| `digest`、`file_digest` | 前者是规范化 RDF 图的 SHA-256，后者是声明文件原始字节的 SHA-256。两者均带 `sha256:` 前缀。 |
| `materials` | 每项记录材料的 `digest` 和相对 `path`。材料保存在修订目录的 `files/`，文件名前缀是内容的 SHA-256。无材料时此数组为空。 |
| `admission` | 独立的作者收录记录，含 `review`、`reuse_candidates`、`decision`、`digest`。随附的辅助图可以没有此字段。 |

目录缺失或为空时可从空库开始，首次正式收录时写入清单。已有其他内容的目录必须有合法的 `library.json`。声明和材料先落盘，最后原子替换清单。读取时核对声明字节、图身份和摘要、材料、依赖与收录记录。

`review` 对 `{graph, digest, reuse_candidates}` 求摘要；`admission.digest` 对 `{graph, digest, review, reuse_candidates, decision}` 求摘要。两处输入的 `digest` 都是图摘要。对象按 `json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)` 序列化，加一个换行符，取 UTF-8 字节的 SHA-256，结果加 `sha256:` 前缀。收录记录不写入声明图；仅参与比较的修订不会因此成为执行、撤回或离线移交的依赖。

## 发现、执行与历史

`discover` 的 `candidates` 中，`sources` 列出 `project`（本工程登记或导入）和 `library`（当前文件库），同一修订可同时具有两个来源。`delivery` 列出声明的可交付实现、入口、环境、许可、资源和依赖。用 `deliver(graph, implementation, directory)` 提取一组材料，不会启动该实现。

只从库读取过的图，在清单移除它或切换分支后不再是可用来源。若本工程也独立登记了同一份图，仍能从工程使用。`disposition` 明确停用或撤回则对同一工作区内持有这份修订的工程都生效，沿实际依赖阻止新执行和恢复。恢复可用后可以重试。`impact` 给出本工程受影响的记录和原因；`inspect(graph=...)` 仍能查看本工程保存的历史。

`discover(output=概念IRI)` 的 `history` 另列本工程已完成、可交接的结果，包括 `execution`、`key`、`concept`、`plan` 和 `conditions`。同一概念的两次执行分别列出，不自动代选。选定后在 `draft-goal.available` 中传 `{concept, execution, key}`，相应目标端口记录 `n:fromExecution` 和 `n:fromKey`。上游撤回也会影响引用这份结果的目标和计划。

跨工程使用历史时，从来源工程用 `export-bundle` 导出所选目标、执行或判断及其依赖，再在接收工程用 `import-bundle` 显式导入。导入不会修改共享库，也不会带入无关的工程历史。[离线知识包](knowledge-and-reuse.md#移交离线知识包)
