# wiki 口径知识库 · 升级说明

## 变更内容

| 类型 | 路径 | 说明 |
|---|---|---|
| 新增 | `wiki/global/*.md` | 37 个口径条目（MOM 17 + WMS 20） |
| 新增 | `src/backend/app/services/wiki_service.py` | 加载/检索/读取 |
| 新增 | `src/backend/app/api/v1/wiki.py` | `/api/v1/wiki/{search,read,by_metric,list}` |
| 修改 | `src/backend/app/main.py` | 注册 wiki 路由 |
| 配置 | `docker-compose.yml` | backend 加 `./wiki:/app/wiki:ro` 挂载 |

## 部署步骤

### 1. 上传并解压

```bash
scp upgrade-wiki.zip root@<服务器>:/data/mcp/wjt/本体语义层/_linux_deploy/
ssh root@<服务器>
cd /data/mcp/wjt/本体语义层/_linux_deploy
unzip -o upgrade-wiki.zip
```

解压后目录应是：

```
_linux_deploy/
├── src/backend/app/services/wiki_service.py   ← 新增
├── src/backend/app/api/v1/wiki.py             ← 新增
├── src/backend/app/main.py                    ← 覆盖
└── wiki/global/*.md                           ← 新增（37 个）
```

### 2. 改 compose 加 wiki 挂载

编辑 `docker-compose.yml`，找到 `backend:` 的 `volumes:`，在 `./src/cube-unified/cube/model:/opt/cube/model` 后面加一行：

```yaml
    volumes:
      - ontology_data:/data
      - ./src/cube-unified/cube/model:/opt/cube/model
      - ./wiki:/app/wiki:ro          # 新增：口径知识库
```

或用 sed（先备份）：

```bash
cp docker-compose.yml docker-compose.yml.bak
sed -i 's#^\(\s*\)- \./src/cube-unified/cube/model:/opt/cube/model#\1- ./src/cube-unified/cube/model:/opt/cube/model\n\1- ./wiki:/app/wiki:ro#' docker-compose.yml
grep -A4 "volumes:" docker-compose.yml | head -10   # 确认加上了
```

### 3. 重新构建并重启

代码是 COPY 进镜像的，必须 rebuild：

```bash
docker compose build backend
docker compose up -d backend

# 等健康检查通过
docker compose ps backend
```

### 4. 验证

```bash
# wiki 文件在容器里可见
docker compose exec backend ls /app/wiki/global | head -5

# API 返回 37 条
curl -s http://localhost:18090/api/v1/wiki/list | python3 -c "import sys,json;d=json.load(sys.stdin);print('total:',d['total'])"

# 检索
curl -s "http://localhost:18090/api/v1/wiki/search?q=计划产量覆盖率&limit=3" | python3 -m json.tool | head -20

# 按指标取
curl -s "http://localhost:18090/api/v1/wiki/by_metric?metric=P03" | python3 -m json.tool | head -15
```

### 5. 之后 MCP 接上来

MOM/WMS MCP 的 `.env` 加：

```bash
WIKI_API_BASE=http://10.51.13.7:18090/api/v1/wiki
WIKI_TTL=60
```

然后 `systemctl restart mcp-mom-wenshu` / `mcp-wms-wenshu`。

MCP 启动时会拉全量缓存，`query_mom` 按 `metrics` 字段自动挂载口径。

## 回滚

```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy

# 恢复 compose
mv docker-compose.yml.bak docker-compose.yml

# 移除新增文件（main.py 如果没备份，需要从镜像里取回旧版）
rm -rf wiki src/backend/app/services/wiki_service.py src/backend/app/api/v1/wiki.py

# 重建
docker compose build backend && docker compose up -d backend
```

> `main.py` 是覆盖的，回滚前建议先备份：`cp src/backend/app/main.py src/backend/app/main.py.bak`

## 注意

- **加口径不用 rebuild**：以后往 `_linux_deploy/wiki/global/` 加 md，MCP 缓存 60 秒后自动生效（backend 的 wiki API 每次请求实时读文件，也不需要重启）
- `wiki/` 用 volume 挂载（`:ro` 只读），容器重建不丢
- `WIKI_DIR` 环境变量可覆盖默认路径（容器里默认向上找到 `/app/wiki/global`）
