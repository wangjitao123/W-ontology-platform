# WMS 修复：表2 物料名/供应商名维度 + 库区/库位名清洗

## 问题（评测 12+1 条用例的根因）

`wms_material_stock`（表2 `ods_wms_edd_wms_materiel_stock_rt`）：

1. **没有 `materiel_name` / `supplier_name` 两个维度** —— 表2 本身没有这两列（DESC 验证 29 列），
   但 K03/K04/K06 的口径要求按物料名、供应商名过滤/分组。凡带物料名过滤的查询全部
   报「上游查询失败」（ADG 返 502），评测挂了 K03-002/003、K04-001~004、K05-003、
   K06-001~004、CMB-002、QA-005、K02-003 等 13 条。
2. **area_name / location_name 稀疏填充**（145658 行里空 area_name 54976 行、空
   location_name 58562 行；area_code / location_code 全有值）—— 按「Q区」过滤漏数据
   （评测预期 Q区=158，实际只返 78），分组时同一库区拆成多行（K03-001 返
   「Q|空|80 + Q|Q区|78」两行）。

## 修复（只改这一个文件）

`src/cube-unified/cube/model/cubes/wms.yml`：

- 物料名：LEFT JOIN 表3（`inbound_materiels_rt`）按 `materiel_code` 去重的映射子查询；
- 供应商名：LEFT JOIN 表5（`inbound_order_rt`）按 `supplier_code` 去重的映射子查询；
- 库名清洗：`COALESCE(同编码多数投票名, 本行名, 编码)` —— 同一 area_code/location_code
  的名称完全统一（Q → 'Q区'，150 票 vs 'Q' 123 票），空名行按编码兜底；
- 新增 `materiel_name` / `supplier_name` 两个 dimension。

**已在 Doris 直连验证**（数据评测预期一致）：

| 校验 | 预期 | 实测 |
|---|---|---|
| K04-001 物料名+Q区 | 158 | 158 ✓ |
| K04-002 物料名+库位 Q06-06-03 | 37 | 37 ✓ |
| CMB-002 仓库A003+Q区+库位+编码 | 37 | 37 ✓ |
| K03-002 物料库位分布 | 6 行（78/37/20/11/11/1） | 6 行全对 ✓ |
| K06-001 圆孔胶堵φ30 按供应商 | 南昌南铃 34200 | 34235（实时漂移） ✓ |
| 行数不放大 | 145658 | 145658 ✓ |
| 全表聚合耗时 | — | 0.06s ✓ |

## 部署（在 10.51.13.7 上）

```bash
scp fix-wms-names.zip root@10.51.13.7:/data/mcp/wjt/本体语义层/_linux_deploy/
ssh root@10.51.13.7
cd /data/mcp/wjt/本体语义层/_linux_deploy

# 1. 备份
cp src/cube-unified/cube/model/cubes/wms.yml src/cube-unified/cube/model/cubes/wms.yml.bak

# 2. 解压（覆盖 wms.yml）
python3 -c "import zipfile; zipfile.ZipFile('fix-wms-names.zip').extractall('.')"

# 3. 重启 Cube（模型挂载，重启加载）
docker compose restart cube
```

> 注：服务器已在 2026-12-03 部署过 `upgrade-wms-rt`（_30mi → _rt 表切换，指纹验证过），
> 本次 zip 里的 wms.yml 基于 _rt 版本，直接覆盖即可。MCP/Dify 不用改 —— 修复的是
> Cube 语义层，查询路径（node_parse → query_wms → ADG → Cube）不变。

## 验证（部署后）

```bash
# 1. meta 里 wms_material_stock 应有 materiel_name / supplier_name 维度
curl -s http://localhost:14000/cubejs-api/v1/meta -H "Authorization: <token>" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); ms=[c for c in d['cubes'] if c['name']=='wms_material_stock'][0]; print([x['name'] for x in ms['dimensions']])"

# 2. MCP 侧跑 13 条复现用例（应全过）
#    （在能连 ADG 的机器上）python test_live.py
```

## 回滚

```bash
cp src/cube-unified/cube/model/cubes/wms.yml.bak src/cube-unified/cube/model/cubes/wms.yml
docker compose restart cube
```
