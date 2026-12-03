---
id: wms-outbound-state-codes
title: WMS 不做：出库单状态原始值
summary: 状态按中文理解：1待收货 2收货中 3已收货 4已出库 5已拒收（B04 不展示原始数字）；统计口径仅覆盖前三种，已出库/已拒收不支持按状态查询（B07）
tags:
- 状态码
- outbound_state 是多少
- 状态编号
- 口径
- 指标
metrics:
- O01
- O03
- O04
sl_refs:
- wms_outbound_order
severity: warn
usage_mode: always
source: ontology.db#sem_c_14f545f7
---

状态按中文理解：1待收货 2收货中 3已收货 4已出库 5已拒收（B04 不展示原始数字）。
**统计口径仅覆盖前三种**（O03=已收货、O04=待收货+收货中）；已出库、已拒收
不在 O01–O05 查询口径内，按这两个状态过滤会得到明确的不支持说明（B07）。
