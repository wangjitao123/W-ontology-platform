---
id: mom-quality-no-workshop
title: MOM 质量类指标无法按车间过滤
summary: 质量门检验表(qua_quality_gate_inspection_info)和返修台账(qua_repair_record_ledger)都**没有车间/产线字段**，只有
  VIN
tags:
- 质量
- 一次合格
- 返修
- 口径
- 指标
metrics:
- Q01
sl_refs:
- mom_quality
severity: warn
usage_mode: always
source: ontology.db#sem_c_fdad17cd
---

质量门检验表(qua_quality_gate_inspection_info)和返修台账(qua_repair_record_ledger)都**没有车间/产线字段**，只有 VIN。所以质量类指标不能按车间、班组、产线过滤，只能按车型、质量门、时间。
