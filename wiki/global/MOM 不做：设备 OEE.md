---
id: mom-no-oee
title: MOM 不做：设备 OEE
summary: 不支持设备 OEE：OEE = 时间开动率 × 性能开动率 × 合格品率，其中「计划运行时长」和「性能开动」在库里都没有数据源（equ_equipment_state_record
  状态 97.9% 为空）
tags:
- OEE
- 设备综合效率
- 设备效率
- 口径
- 指标
metrics:
- P11
- P12
sl_refs:
- mom_equipment
severity: warn
usage_mode: always
source: ontology.db#sem_c_dc7647ab
---

不支持设备 OEE：OEE = 时间开动率 × 性能开动率 × 合格品率，其中「计划运行时长」和「性能开动」在库里都没有数据源（equ_equipment_state_record 状态 97.9% 为空）。

## 怎么处理

可查设备故障次数（69,411 次）和设备故障停机时长（1,627 分钟）。
