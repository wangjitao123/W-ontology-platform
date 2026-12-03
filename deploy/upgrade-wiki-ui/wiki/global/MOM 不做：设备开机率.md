---
id: mom-no-equipment-uptime
title: MOM 不做：设备开机率
summary: 暂不支持设备开机率：equ_equipment_state_record 317,473 行里 311,441 行(97.9%) equipment_state
  为空，且没有「计划运行时长」来源
tags:
- 开机率
- 开机占比
- 设备运行率
- 设备开机
- 口径
- 指标
metrics:
- P11
- P12
sl_refs:
- mom_equipment
severity: warn
usage_mode: always
source: ontology.db#sem_c_80e5c99f
---

暂不支持设备开机率：equ_equipment_state_record 317,473 行里 311,441 行(97.9%) equipment_state 为空，且没有「计划运行时长」来源。可查设备故障次数(69,411 次)和故障停机时长(1,627 分钟)。
