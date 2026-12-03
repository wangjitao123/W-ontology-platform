---
id: mom-unnamed-process
title: MOM 30% 工序任务没有工序名
summary: wip_process_task 里 166,029 行（30.24%）的 process_name 为空，这些记录在指标里统一归为「未命名工序」
tags:
- 工序
- 工序完成
- 各工序
- 口径
- 指标
metrics:
- P05
sl_refs:
- mom_process
severity: warn
usage_mode: always
source: ontology.db#sem_c_3a2484f2
---

wip_process_task 里 166,029 行（30.24%）的 process_name 为空，这些记录在指标里统一归为「未命名工序」。所以按工序拆分的明细表会有一行「未命名工序」，它不是某个具体工序，也不代表数据错误。

## 怎么处理

看具体工序时忽略「未命名工序」这一行；要核对总台数时把它算进去。
