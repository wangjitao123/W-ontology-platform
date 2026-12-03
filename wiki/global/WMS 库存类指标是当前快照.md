---
id: wms-stock-snapshot
title: WMS 库存类指标是当前快照
summary: 库存类指标（K01–K06）取的是当前时点的库存快照，没有历史时点留存
tags:
- 库存
- 库存总量
- 可用库存
- 快照
- 昨天库存
metrics:
- K01
- K02
- K03
- K04
- K05
- K06
sl_refs:
- wms_stock
- wms_material_stock
severity: info
usage_mode: always
source: WMS MCP 口径
---

库存类指标（K01–K06）取的是当前时点的库存快照，没有历史时点留存。
问「昨天的库存」时只能返回当前快照，不能还原历史某天的库存；回答需注明「数据为当前快照」。
唯一带时间范围的是 K05（时间段入库的在库库存），它按入库时间过滤。
