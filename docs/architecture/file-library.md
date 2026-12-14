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

工作区 `W/projects/<uuid>/` 保存本工程的 `dataset`、`objects`、材料文件名和可重建的 `catalog.sqlite3`，目录名是不带 `urn:uuid:` 的 UUID。工程共用 `W/workspace.lock`、修订处置日志和实物使用约束。一个工程用过的实物，换个工程不代表它回到了原状态。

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

目录缺失或为空时可从空库开始，首次正式收录时写入清单。已有其他内容的目录必须有合法的 `library.json`。声明和材料先落盘，最后原子替换清单。

`review` 对 `{graph, digest, reuse_candidates}` 求摘要；`admission.digest` 对 `{graph, digest, review, reuse_candidates, decision}` 求摘要。两处输入的 `digest` 都是图摘要。对象按 `json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)` 序列化，加一个换行符，取 UTF-8 字节的 SHA-256，结果加 `sha256:` 前缀。收录记录不写入声明图；仅参与比较的修订不会因此成为执行、撤回或离线移交的依赖。

## 核对与索引

工程首次接入文件库或改用其他库目录时，逐项核对清单、收录记录、声明字节、RDF 图身份和摘要、材料清单、材料字节及依赖。新图还会检查版本身份和 SHACL 形状。通过核对后将 RDF 和清单快照标记写入工程。材料等到需要实际内容时再写入本工程的 `objects`。

同进程以清单路径、设备、inode、大小、修改和状态变更的纳秒时间识别未变的清单。工程记录库根目录、清单 SHA-256 和各修订条目的摘要。清单变化后，重新验证新增和有变化的条目，检查剩余条目的依赖，标记移除的修订。换回原分支会重新核对恢复的条目。中途缺失完成标记时，下次接入将重新验证。

普通查询核对返回候选及所用说明、实现和类型见证涉及的库文件。规划核对实际语义范围内的源文件。执行期间检查清单及固定修订的文件状态，本次操作尚未核验或状态变化时重读并比对 SHA-256。读取材料时也核对当前库中的源文件，工程副本无法掩盖来源损坏。未选用的文件若单独损坏而清单未变，在选用该文件或主动全库审计时发现。

Oxigraph 按 RDF 主体和客体检索类型、概念、端口、实现与反向依赖。Python 自带的 SQLite 使用 FTS5 trigram 索引文本，另存断言关系和按类型排序的组件定位信息。注册和同步时增量更新。索引缺失或与工程 RDF 代次不符时，首次需要该索引的查询将从工程 RDF 重建。索引不进入语义前提、声明摘要或导出包。

维护时可在持有工程锁的进程中使用下列接口。`directory` 为 `W/projects/<uuid>/`，`workspace` 为 `W`，`root` 为文件库根目录，均为绝对 `Path`。两项操作可独立进行。

```python
from noema import catalog, file_library, graph_workspace

with graph_workspace.open_workspace(directory, lock_root=workspace) as dataset:
    with file_library.locked_library(root, writing=False) as library:
        library.synchronize(dataset, directory, audit=True)
    catalog.refresh(dataset)
```

`audit=True` 强制逐项核对来源文件和工程中的修订摘要。`catalog.refresh` 用工程 RDF 构建新索引后替换现有缓存，也可用于索引文件损坏后的恢复。生产数据的修复仍需提供与原摘要一致的源文件。

`catalog.metrics()` 返回本次工程操作的计数，进入 `open_workspace` 时清零。`manifest_reads` 和 `manifest_bytes` 记录读清单的次数与字节数，`graph_reads`、`graph_bytes`、`material_reads`、`material_bytes` 对应库内声明和材料。`source_bytes` 合计后两类字节。`metadata_checks` 统计文件状态核对，`synced_graphs`、`indexed_graphs`、`candidate_graphs`、`verified_graphs` 分别统计同步、索引构建、候选检查和选中修订核验的次数。单次操作中可多次核验同一修订。这些数字不含数据库、内置本体和本地对象的磁盘读写。

## 发现、执行与历史

`discover` 可以组合 `output`、`relation` 和 `query`。前两者使用概念类型路径和断言关系 IRI，文本按忽略大小写的子串匹配，包括修订 IRI、组件及实现、标签与别名、作用范围、说明、端口、主张和核验方法。通过 `ontology_graphs` 选择领域词表。共享标签可帮助查找候选，概念覆盖仍须有类型见证。传正整数 `limit` 时，在筛选后按组件及修订 IRI 排序取前若干项，`truncated` 表示还有候选。`admit` 仍按完整作者审查范围比较。

`discover` 的 `candidates` 中，`sources` 列出 `project`（本工程登记或导入）和 `library`（当前文件库），同一修订可同时具有两个来源。`delivery` 列出声明的可交付实现、入口、环境、许可、资源和依赖。用 `deliver(graph, implementation, directory)` 提取一组材料，不会启动该实现。

只从库读取过的图，在清单移除它或切换分支后不再是可用来源。若本工程也独立登记了同一份图，仍能从工程使用。`disposition` 明确停用或撤回则对同一工作区内持有这份修订的工程都生效，沿实际依赖阻止新执行和恢复。恢复可用后可以重试。`impact` 给出本工程受影响的记录和原因；`inspect(graph=...)` 仍能查看本工程保存的历史。

`discover(output=概念IRI)` 的 `history` 另列本工程已核查、可交接的结果，包括 `execution`、`key`、`concept`、`plan` 和 `conditions`。同一概念的两次执行分别列出，不自动代选。选定后在 `draft-goal.available` 中传 `{concept, execution, key}`，相应目标端口记录 `n:fromExecution` 和 `n:fromKey`。

分项复用时，计划的 `n:stageInput` 和 `n:proofSource` 绑定以 `n:usesGraph` 列出实际依赖的修订。撤回沿这些修订传播，显式引用结果的目标按执行与键追踪相应绑定。同一次执行中另一个独立结果失效，不会自动取消本项。未给出分项依赖的绑定和 `previous_execution` 交接按整次执行核查。`n:Receipt` 根上的 `n:usesGraph` 指向本次问题、提案、计划和执行，影响追踪沿使用方向到达回执。

跨工程使用历史时，从来源工程用 `export-bundle` 导出所选目标、执行或判断及其依赖，再在接收工程用 `import-bundle` 显式导入。导入不会修改共享库，也不会带入无关的工程历史。[离线知识包](knowledge-and-reuse.md#移交离线知识包)
