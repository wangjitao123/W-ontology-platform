# 自动发现（选库 + 表清单建实体）+ MOM 产量口径修复

> 一次性包含两块改动，之前发过的 `upgrade-discovery.zip` **作废**，用这个包。

## 改动一：自动发现支持任意数据源 + 表清单手工建实体

| 文件 | 改动 |
|---|---|
| `src/backend/app/services/discovery/profiler.py` | `scan()` 支持 `connection_id` |
| `src/backend/app/services/discovery/service.py` | 缓存按连接分桶；新增 `create_entity_from_tables()` |
| `src/backend/app/api/v1/discovery.py` | `/scan` 加 `connection_id`；新增 `GET /tables`、`POST /entity-from-tables` |
| `src/backend/requirements.txt` | 加 `pymysql>=1.1` |
| `src/frontend/src/api/discovery.ts` | 加 `listTables` / `createEntityFromTables` |
| `src/frontend/src/views/ontology/OntologyDiscoveryView.vue` | 数据源下拉框 + tab（自动候选 / 表清单·手工建实体） |

## 改动二：MOM 产量口径修复（重要）

**问题**：`output_done` 用 `type: count`（COUNT 行数），但 `wip_prod_order` 是**工单任务**粒度，
一辆车平均 7.7 个任务。结果 P01 日总产量 / P02 月总产量虚高约 7.7 倍。

**实测**（2026 年）：
```
工单任务数 = 74,091   ← 修复前返回的（错）
去重 VIN   = 9,622    ← 修复后返回的（对）
```

**修复**（`src/cube-unified/cube/model/cubes/mom.yml`）：

```yaml
# 改前
- name: output_done
  type: count                        # COUNT(*)，数任务行
  description: '...一台车一个工单。'   # 假设错误

# 改后
- name: output_done
  type: count_distinct               # COUNT(DISTINCT vin)
  sql: vin
  description: '...去重 VIN（一台车算一台）。wip_prod_order 是任务粒度，一车平均 7.7 个任务...'
```

同时 base SQL 的 SELECT 里补了 `o.vin`（原来没选这列）。

**验证**（本地已跑通）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| P01 2026 全年 | 74,087 | **9,622** ✓ |
| P01 今日 | 46 | **33** ✓ |

## 部署步骤

### 1. 上传解压

```bash
scp upgrade-discovery.zip root@<服务器>:/data/mcp/wjt/本体语义层/_linux_deploy/
ssh root@<服务器>
cd /data/mcp/wjt/本体语义层/_linux_deploy

# 备份
cp src/cube-unified/cube/model/cubes/mom.yml src/cube-unified/cube/model/cubes/mom.yml.bak

python3 -c "import zipfile; zipfile.ZipFile('upgrade-discovery.zip').extractall('.')"
```

### 2. 确认 pymysql

```bash
grep -i pymysql src/requirements-deploy.txt || echo 'pymysql>=1.1' >> src/requirements-deploy.txt
```

### 3. 重新构建

```bash
docker compose build backend frontend
docker compose up -d backend frontend
```

### 4. 重启 Cube（加载新 mom.yml）

Cube 模型是挂载的（`./src/cube-unified/cube/model:/opt/cube/model`），改完重启即可：

```bash
docker compose restart cube
# 等 30 秒
docker compose logs --tail=30 cube
```

### 5. 验证

**MOM 产量口径**：

```bash
# 走 MCP（需要 token）
# 问"今年产量多少" → 应返回 9,600 台左右，不是 74,000
```

**自动发现**：

```
本体中心 → 自动发现 → 右上角选「mom-mysql」→ 314 表
→ 切「表清单 · 手工建实体」tab → 勾 wip_prod_order → 组成一个实体
```

## 添加 MOM MySQL 连接（如果还没加）

```
运维 → 数据接入 → 新建连接
  名称 mom-mysql / 类型 mysql / 10.75.55.2:3306 / deepway-mom
  用户名 edd_dify_r01 / 密码 7sK#9pR@2tG$5xL&
```

## 影响面提醒

**P01 日总产量、P02 月总产量会从"任务数"变成"车辆数"**，数值会下降约 7.7 倍。

如果有报表/看板引用过这两个指标的历史数值，需要同步说明口径变更。

## 回滚

```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy
cp src/cube-unified/cube/model/cubes/mom.yml.bak src/cube-unified/cube/model/cubes/mom.yml
docker compose restart cube
# 其余文件用 git 或备份恢复后 rebuild backend frontend
```
