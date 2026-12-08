# 工程系统知识

下表链接到发布版本；本目录中的 Python 和材料保存实际参与计算或检查的字节。每个版本的 `n:evidence` 指向可单独重放的用例。

| 组件 | 承诺与验收范围 |
|---|---|
| [水务泵站排程 1.0.2](../knowledge/water-pump_shift_dispatch-1.0.2.jsonld) | 在单泵、单服务支路及单水箱模型中枚举有限排程。原管路和临时旁通管各有固定问题与独立穷举参考。分别检查可行排程数、总候选数和最低电费。 |
| [校舍供暖 1.0.0](../knowledge/building_heating-solver-1.0.0.jsonld) | 在给定各时段室外温度、电价、占用时段和室温界限下选择供暖功率。用例固定给定校舍及已验收的答案。 |
| [碳酸盐废水中和 1.0.0](../knowledge/wastewater_neutralization-solver-1.0.0.jsonld) | 按给定闭合碳酸盐模型和剂量网格计算加酸量、终态 pH 及平衡情况。用例固定给定水样及已验收的答案。 |
| [LED 无风扇散热 1.0.0](../knowledge/led_thermal_design-solver-1.0.0.jsonld) | 按题给模型评价明装与嵌装工况下的背板设计。用例固定给定几何、材料、工况及已验收的答案。 |

水泵交班复核方法保存了独立参考的选择、比对误差和应检查的水力条件。[交班复核方法](../knowledge/package-engineering-methods-water-pump-shift-review-1.0.0.jsonld)
