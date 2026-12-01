# 09 Component 统一设计决策

| 决策 | 选择 | 取舍 |
|---|---|---|
| 库对象 | Component 是唯一内容对象 | 资料、执行和组合共享身份、接口、版本、许可和证据入口 |
| 实现形式 | 一个版本可有多个 realization | 同一接口可选择 data、bound 或 composite 实现 |
| 组合 | typed children 和 edges，DAG | 可递归拆分，避免普通数据环的语义歧义 |
| 父契约 | 由子契约、边和系统约束检查推出 | 父声明不能超过子实现实际支持范围 |
| 结果 | Execution 与 Judgment 独立 | 一次用途的结果不会污染 Component 定义 |
| 发布 | 固定 children、接口、契约、许可和发布判断 | 子版本变化需要重新发布父 Component |
| 检索 | 意图优先，根卡片折叠 children | 控制 AI 上下文，同时保留叶 Component 召回 |
| 协议 | 项目用 plan、run、submit、resume，组件登记使用 register(mode=component) | 保持一个版本化协议面 |

## 默认配置

检索默认每页三张卡片，可通过 `KERNAL_PAGE_SIZE` 配置。检查计划的 `options.max_cards` 和 `options.default_report_budget` 控制首轮摘要，完整报告可按引用读取。组件规划请求用 `expansions` 和 `wall_ms` 约束搜索。项目清单还用 `trials` 限制候选尝试次数，可用 `effect_trials` 单独限制涉及外部动作的路线数。交付时限由 `deadline_ms` 声明。[项目预算与恢复](05-runtime-roles-tools.md)
