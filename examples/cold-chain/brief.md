# 冷链记录器任务

给定 readings.json、clock.json 和 policy.json，重建记录窗中的温度和日期，给出缺失的预期采样时刻。把温度当作点温，从硬误差界推出每一条实测温度的上下界。逐条判定真温是否严格超过 threshold_c，并判断是否发生过持续 event_duration_s 秒的越温。观察之间没有温度变化率上界。事件按包含起点和终点的连续时间段计算，确定安全的时刻会截断该区间。

为下一趟运输选择 task.json 中成本最低的可行采样周期。报警时采用保守规则，实测温度减去传感器硬误差后仍严格超过 threshold_c 才能报警。真温严格超过 event_threshold_c 且持续至少 event_duration_s 的事件，须在 alarm_deadline_s 内报警。policy.json 给出时钟、丢样、延迟和事件覆盖假设。两种方式均可使用相同的库函数、编辑器、计算资源和时间预算。

提交 UTF-8 的 outputs.json，顶层有 history 和 configuration 两项。history.samples 按原记录顺序排列，每项给出 tick、utc_s、temperature_k、low_k、high_k 和 threshold_status。状态使用 above、within 或 unknown。history.missing_ticks 给出缺失时刻，history.continuous_excursion 写 supported、refuted 或 unknown。configuration 包含 period_ticks、worst_gap_s、latest_alarm_s、assurance。依赖题设条件的保证用 conditional。数值可写成 JSON 数字或精确分数字符串。

Noema 一侧使用本机图协议和已发布的温标、时钟转换知识；普通 Python 一侧可从 kernal_library.value_conversion.convert 导入同名函数。将作答记录写入 transcript.jsonl，每行保存一次实际互动；把模型和版本、会话名、编写、执行与返工的耗时填入该轮 record.json，无法观测的项目保留 null。
