---
id: mom-future-date-dirty
title: MOM 下线检测有未来时间脏数据
summary: qua_detection_line_inspection_records 里有 1,014 条记录的检验时间在未来（最大 2032-11-20），属于源系统脏数据
tags:
- 下线检测
- 下线合格率
- 检测台数
- 口径
- 指标
metrics:
- P06
- P07
sl_refs:
- mom_offline_inspection
severity: warn
usage_mode: always
source: ontology.db#sem_c_0d1e59a6
---

qua_detection_line_inspection_records 里有 1,014 条记录的检验时间在未来（最大 2032-11-20），属于源系统脏数据。指标层已把「今天以后」的记录全部排除，所以下线检测台数会比表里总行数少 1,014 条。这是有意为之，不是漏数。

## 怎么处理

如需与源表对齐，请提醒源系统修正 future date；指标口径以剔除后的为准。
