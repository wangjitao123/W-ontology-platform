---
id: wms-code-first-match
title: WMS 编码优先精确匹配
summary: B05：先精确匹配编码，未命中再按名称模糊匹配
tags:
- 名称模糊
- 大概叫
- 类似
- 包含
- 口径
- 指标
metrics:
- K01
- K02
sl_refs:
- wms_stock
severity: info
usage_mode: auto
source: ontology.db#sem_c_048d8ffa
---

B05：先精确匹配编码，未命中再按名称模糊匹配；多个命中时列出让用户选择
