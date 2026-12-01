# ontology 阶段2 升级包：接入 adg 数据权限网关

> 本包仅含 ontology 侧 4 个改动文件。**adg 侧走 CI/CD 自部署**（push main → MR → adg-dev01）。
> 线上：10.51.13.7:18090，部署目录 `/data/mcp/wjt/本体语义层/_linux_deploy`

## 一、改动文件（4）

| 文件 | 改动 |
|---|---|
| `backend/app/config.py` | 加 `ADG_GATEWAY_URL` / `ADG_GATEWAY_TIMEOUT_SECONDS` / `ADG_AGENT_ID` |
| `backend/app/services/metrics_cube.py` | `GatewayCubeClient` + `query_client` 工厂（ontology JWT 直连 Cube / SSO·dev token 走 adg）+ `_headers` 签 HS256 JWT + `GatewayCubeClient.load` 剥 `Bearer` 前缀 |
| `backend/app/services/ask_service.py` | `answer(user_token)` 透传，主查询+重试走 `query_client` |
| `backend/app/api/v1/ask.py` | 取 `Authorization` 头 |

## 二、升级步骤

### 1. 备份现有文件
```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy
# 线上代码在 src/ 下（build-package.sh 打包到 src/backend）
for f in src/backend/app/config.py src/backend/app/services/metrics_cube.py src/backend/app/services/ask_service.py src/backend/app/api/v1/ask.py; do
  cp "$f" "$f.bak.$(date +%Y%m%d)"
done
```

### 2. 覆盖 4 文件
```bash
# 本包解压后，覆盖到线上 src/backend/app/（线上代码在 src/ 下）
cp -r upgrade-adg-stage2/backend/app/* src/backend/app/
```

### 3. 环境变量（`.env` 或 `docker-compose.yml`）
```env
# adg 的 API 走网关域名（带 /adg 前缀）。adg-dev01.deepway-inc.com 是管理端前端域名，
# 用它只会拿到前端 HTML（405 / 502），不要配这个。
ADG_GATEWAY_URL=https://iov-admin-gw-dev01.api.deepway.com/adg
# 必须大于 adg 侧 CUBE_QUERY_WAIT_SECONDS（默认 120s），否则 Cube 冷查询会被 ontology 提前掐断
ADG_GATEWAY_TIMEOUT_SECONDS=150
ADG_AGENT_ID=ontology-ask
```

### 4. Cube（`cube-unified/cube/.env`）
```env
# JWT 验签只依赖 CUBEJS_API_SECRET，dev/prod 都验签；
# CUBEJS_DEV_MODE=false 会强制要求 Cube Store，1.7.37 只认 cubestore/memory，别配 redis。
CUBEJS_DEV_MODE=true
CUBEJS_API_SECRET=<强 secret，与 adg CUBE_JWT_SECRET 相同>
```
> ontology `metrics_cube._headers` 已签 JWT，无需额外改 Cube 配置。
> adg 侧 CUBE_URL 指 ontology Cube 的 /cubejs-api/v1，CUBE_JWT_SECRET 与上面 CUBEJS_API_SECRET 相同。

### 5. 重建 backend 容器
```bash
docker compose up -d --build backend
docker compose logs -f backend
```

### 6. 验证
```bash
# 管理端 ontology JWT（直连 Cube 特权，不走 adg）
curl -s -X POST http://127.0.0.1:8001/api/v1/ask \
  -H "Authorization: Bearer <ontology JWT>" \
  -H "Content-Type: application/json" \
  -d '{"question":"昨天总装车间做了多少台","stream":false}'

# 终端用户 SSO token（走 adg 治理：认人+准入+行级注入+列脱敏+审计）
curl -s -X POST http://127.0.0.1:8001/api/v1/ask \
  -H "Authorization: <SSO token>" \
  -H "Content-Type: application/json" \
  -d '{"question":"昨天总装车间做了多少台","stream":false}'
```
期望：`route=cube, governed=true`（SSO token 走 adg，行级注入+列脱敏+审计）。

adg 审计查询（adg-dev01）：
```bash
curl -s "https://adg-dev01.deepway-inc.com/v1/admin/audit/events?limit=1" \
  -H "Authorization: dev:u9001:security_admin"
# detail.filters 含 {"member":"wip_prod_order.workshop_code","values":["LCZZ"],"operator":"in"}
# 行级隔离可追溯
```

## 三、回滚
```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy
for f in src/backend/app/config.py src/backend/app/services/metrics_cube.py src/backend/app/services/ask_service.py src/backend/app/api/v1/ask.py; do
  latest=$(ls -t "$f.bak."* | head -1)
  cp "$latest" "$f"
done
docker compose up -d --build backend
```

## 四、本地已验证（部署前参考）

**真 SSO 全链路**（user_id=3243583846021，非 dev token）：
- 认人走 SSO：groups=['car_maintain_01','APP_OPERATE_ADMIN']
- 表级准入：cubes=['dtc','wip_prod_order','market_issue']
- 列脱敏：vin=`DW1*********1234`（half）
- 审计：actor_id=3243583846021, request_id 可查
- 车间级行级隔离：filters=[{member:'wip_prod_order.workshop_code', values:['LCZZ'], operator:'in'}]

**两侧全量回归零失败**：adg 185 passed/1 skipped，ontology EXIT=0（含 11 个 query_client 单测）。

**5 P0 修复全单测保护（32 单测）**：Continue wait / rebuild mask_owner / query_client 区分 / mask_row member / Bearer strip + compile_snapshot roles + _headers JWT。
