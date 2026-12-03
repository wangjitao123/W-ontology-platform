---
id: mom-process-vs-output
title: MOM 工序完成数 ≠ 整车产量
tags:
  - 工序完成
  - 工序完成数
  - 各工序
  - 过站
  - 口径
  - 指标
metrics:
  - P05
sl_refs:
  - mom_process
severity: warn
usage_mode: always
source: ontology.db#sem_c_8299ba30
---

工序完成数是「各工序过站完成的台数」，一台车过多个工序，所以各工序相加会远大于整车产量。实测：全量工序完成 12,465 台（按工序展开后合计 21 万+ 任务），同期整车完工 117,077 台。两个数不能互相校验、也不能混在一起算率。

## 怎么处理

问整车产量请用「完工台数」；问工序请明确工序名（实际工序名如：U型螺栓、18工位轮胎、6X4轮胎拧紧）。
