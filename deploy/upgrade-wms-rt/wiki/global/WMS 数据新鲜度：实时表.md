---
id: wms-30min-microbatch
title: WMS 数据新鲜度：实时表
summary: WMS 表是 _rt 实时表，准实时同步，不是 30 分钟微批
tags:
- 实时
- 现在
- 最新
- 当前库存
- 刚刚
- 口径
- 指标
metrics:
- K01
- K02
sl_refs:
- wms_stock
severity: warn
usage_mode: always
source: ontology.db#sem_c_2f568d91
---

WMS 底层表已从 `_30mi`（30 分钟微批）换成 `_rt`（实时）表，准实时同步。
看到的是最近一次同步的快照，回答时请注明数据时间。

原 `_30mi` 表已不再使用；表结构和字段语义不变，只是表名后缀和同步频率变了。
