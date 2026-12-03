# WMS 表切换到实时表（`_30mi` → `_rt`）

## 变更内容

| 文件 | 改动 |
|---|---|
| `src/cube-unified/cube/model/cubes/wms.yml` | 6 个表、20 处引用：`_30mi` → `_rt`（纯后缀替换，表结构/字段名不变） |
| `wiki/global/WMS 数据新鲜度：实时表.md` | 新口径：实时表（替换旧的「30 分钟微批」） |
| `wiki/DELETE-OLD.txt` | 需要手工删的旧 wiki 文件 |
| `sql/update-freshness-constraint.sql` | 更新 `ontology.db` 里的新鲜度约束 |

## 表名对照（已连 Doris 验证存在）

| 旧 | 新 | 行数 |
|---|---|---|
| `ods_wms_edd_wms_stock_30mi` | `ods_wms_edd_wms_stock_rt` | 41,718 |
| `ods_wms_edd_wms_materiel_stock_30mi` | `ods_wms_edd_wms_materiel_stock_rt` | 146,758 |
| `ods_wms_edd_wms_inbound_materiels_30mi` | `ods_wms_edd_wms_inbound_materiels_rt` | 545,255 |
| `ods_wms_edd_wms_inbound_order_30mi` | `ods_wms_edd_wms_inbound_order_rt` | 180,413 |
| `ods_wms_edd_wms_outbound_order_30mi` | `ods_wms_edd_wms_outbound_order_rt` | 263,174 |
| `ods_wms_edd_wms_outbound_materiels_30mi` | `ods_wms_edd_wms_outbound_materiels_rt` | 1,261,132 |

> 注意拼写没变：仍是 `materiel` / `materiels`（不是 material）。

## 部署步骤

```bash
scp upgrade-wms-rt.zip root@<服务器>:/data/mcp/wjt/本体语义层/_linux_deploy/
ssh root@<服务器>
cd /data/mcp/wjt/本体语义层/_linux_deploy

# 1. 备份
cp src/cube-unified/cube/model/cubes/wms.yml src/cube-unified/cube/model/cubes/wms.yml.bak
cp wiki/global/'WMS 数据新鲜度：30 分钟微批.md' /tmp/ 2>/dev/null || true

# 2. 解压
python3 -c "import zipfile; zipfile.ZipFile('upgrade-wms-rt.zip').extractall('.')"

# 3. 删旧 wiki
rm -f wiki/global/'WMS 数据新鲜度：30 分钟微批.md'

# 4. 更新 ontology.db 约束
sqlite3 /data/ontology.db < sql/update-freshness-constraint.sql
# 或者：docker compose exec backend sqlite3 /data/ontology.db < sql/update-freshness-constraint.sql

# 5. 重启 Cube（模型是挂载的，重启加载新 yml）
docker compose restart cube

# 6. 重启 backend（约束缓存在内存里）
docker compose restart backend
```

## 验证

```bash
# 1. Cube 加载了新模型
curl -s http://localhost:14000/cubejs-api/v1/meta -H "Authorization: <token>" | python3 -c "import sys,json; d=json.load(sys.stdin); print([c['name'] for c in d['cubes'] if c['name'].startswith('wms_')])"

# 2. 查一次库存（走 MCP 或直接 Cube）
# K01 库存总量应返回 11,642,389 左右（数据每天在变）

# 3. 确认没有 30mi 残留
docker compose exec cube grep -r "_30mi" /cube/conf/model 2>/dev/null | head
# 应该没有输出
```

**MCP 不用改**（只调 Cube，不关心底层表名），Cube 重启后自动生效。

## 影响面

- WMS 的 13 个指标全部走新表，口径逻辑不变
- `updated_at` 数据时间字段含义不变（仍是最近同步时间）
- 库存快照语义不变（仍是当前时点快照）
