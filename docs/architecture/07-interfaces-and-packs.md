# 07 Component 接口与领域包

Component 的 interface 是跨领域组合的共同语义层。端口用名称、方向和产物类型建立连接。目标需要更具体的语义时，还可以声明对象、性质、量种、单位、角色、参考系、范围、容差、采样、协议、几何、环境和资源。[Port Schema](../../src/kernal/schemas/port.schema.json)

## 连接检查

- source 的 `possible_output` 必须落入 consumer 的 `tolerated_input`。
- 检查 `quantity_kind` 和声明的单位。能量和力矩即使单位可写成相同形式，也有不同的量种。换算通过有方向的 Component 显式完成。
- `subject_ref`、`property_ref`、`frame_ref` 和 `positive_direction` 必须一致，或存在有证据的 Component 转换。
- 采样、传输、计算、功耗和装配义务需要系统级检查。
- 目标明确要求的字段在来源上缺失时，返回 `interface_mismatch` 并标出端口。

领域包提供词表、Component、检查器和 Package。首个 `mechatronics` 包提供倒立摆和巡线小车的模型、传感器标定、控制仿真与结果检查。通用核心不硬编码领域分支。[SOSA/SSN](https://www.w3.org/TR/2017/REC-vocab-ssn-20171019/) · [UCUM](https://ucum.org/ucum) · [QUDT](https://www.qudt.org/)

FMI/SSP 可作为仿真 Component 的交换格式。实际兼容性仍需 Component 自己提供检查证据。
