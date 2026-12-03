---
id: mom-downtime-fault-only
title: MOM 停机时长只含故障停机
summary: 设备停机时长来自报警表 alarm_start_time/alarm_end_time，只含「故障/报警停机」，不含保养停机和待料停机
tags:
- 停机
- 停机时长
- 停工
- 口径
- 指标
metrics:
- P11
- P12
sl_refs:
- mom_equipment
severity: warn
usage_mode: always
source: ontology.db#sem_c_aabcdd01
---

设备停机时长来自报警表 alarm_start_time/alarm_end_time，只含「故障/报警停机」，不含保养停机和待料停机；且 69,411 条报警里只有 9,789 条已解除，未解除的算不出时长。
