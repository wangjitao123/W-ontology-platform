---
id: mom-takt-46pct-coverage
title: MOM 节拍只有 46% 明细有实际工时
summary: 工位节拍达成率的可用性有限：753,935 条工单明细里只有 348,387 条(46%)有实际工时 real_hour
tags:
- 节拍
- 准时
- 工位效率
- 口径
- 指标
metrics:
- P04
sl_refs:
- mom_takt
severity: warn
usage_mode: always
source: ontology.db#sem_c_f8fd88b6
---

工位节拍达成率的可用性有限：753,935 条工单明细里只有 348,387 条(46%)有实际工时 real_hour。回答时应标注该指标基于多少条有效明细。且必须用加权 SUM(标准)/SUM(实际)，逐单平均会被极端值拉到 175%。
