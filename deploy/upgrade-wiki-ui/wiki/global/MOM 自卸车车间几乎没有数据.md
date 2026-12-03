---
id: mom-zx-almost-empty
title: MOM 自卸车车间几乎没有数据
summary: PRD 设计了「牵引车/自卸车双车间权限隔离」，但实际数据极度不平衡：深途总装(LCZZ) 168,590 单，自卸车(ZX) 仅 8 单
tags:
- 自卸
- 车间隔离
- 双车间
- 口径
- 指标
metrics:
- P01
- P02
sl_refs:
- mom_output
severity: warn
usage_mode: always
source: ontology.db#sem_c_35f177d6
---

PRD 设计了「牵引车/自卸车双车间权限隔离」，但实际数据极度不平衡：深途总装(LCZZ) 168,590 单，自卸车(ZX) 仅 8 单。按车间过滤自卸车时结果接近空是数据现状，不是查询错。
