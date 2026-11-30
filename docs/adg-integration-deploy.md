# adg 数据权限网关接入 ontology 问数 · 阶段2 部署指南

> 阶段2 = SSO 透传认人 + 表级准入 + 列脱敏 + 审计 + 车间级行级隔离。
> 核心代码 + 本地端到端（三个铁证）+ adg 真 PG 配置已全部完成验证。
> 本文档是剩余线上部署 / 真 SSO / Dify 透传的操作指南。

## 一、改动文件清单

### adg 侧（D:\pythonWorkSpace\adg-all\）
| 文件 | 改动 |
|---|---|
| `adg/app/policy.py` | 新增 `RowCondSnapshot`/`RowRuleSnapshot`/`RolePolicy`；`Snapshot.roles`；`inject_row_filters`（路线B，scope 优先于 claims） |
| `adg/app/services.py` | `compile_snapshot` 聚合 roles 段；`ALLOWED_DIMENSIONS` 加 `workshops`；`rebuild_field_rule_from_roles` 保留 mask_owner |
| `adg/app/cube_client.py` | `load` 加 Continue wait 重试循环（Cube 异步查询返回 Continue wait 时重发） |
| `adg/app/api/cube.py` | `/v1/cube/load` 调 `inject_row_filters` |
| `adg/app/masking.py` | `mask_row` 匹配列名**或** member（真实 Cube /load row key 是 member `table.col`，否则列脱敏漏脱敏） |
| `adg/tests/test_row_injection.py` | 8 个行级注入单测 |
| `adg/tests/test_cube_continue_wait.py` | 3 个 Continue wait 重试单测 |
| `adg/tests/test_mask_row_member.py` | 5 个 mask_row member key 单测 |
| `adg/tests/test_role_derived_rules.py` | 5 个角色派生规则单测（含 rebuild_field_rule 保留 mask_owner + compile_snapshot 聚合 roles） |
| `adg/scripts/setup_mom_workshop.py` | **PG 配置脚本**（幂等：数据源/对象/表规则/列脱敏/行规则/角色授权+列授权/scope，部署时换真实角色） |
| `adg/scripts/verify_sso_token.py` | **真 SSO token 验证脚本**（认人+准入+行级注入+列脱敏+审计+审计 detail.filters 行级注入可追溯，一键验证） |

### ontology 侧（D:\pythonWorkSpace\ontology-driven-platform\）
| 文件 | 改动 |
|---|---|
| `backend/app/config.py` | `ADG_GATEWAY_URL` / `ADG_GATEWAY_TIMEOUT_SECONDS` / `ADG_AGENT_ID` |
| `backend/app/services/metrics_cube.py` | `GatewayCubeClient` + `query_client` 工厂（**ontology JWT→直连Cube特权 / SSO·dev token→走adg**）；`_headers` 签 HS256 JWT；`_is_ontology_jwt` 区分管理端 vs 终端用户；`GatewayCubeClient.load` 剥 `Bearer ` 前缀（adg 约定裸 token，Dify 透传的 Bearer token 不剥会被 adg 当 JWT → 401） |
| `backend/app/services/ask_service.py` | `answer(user_token)` 透传，主查询+重试走 `query_client` |
| `backend/app/api/v1/ask.py` | 取 `Authorization` 头 |
| `backend/tests/test_query_client.py` | 11 个单测（8 路由 + 2 Bearer strip + 1 _headers 签 JWT） |

## 二、adg-dev01 部署

1. **推送代码**：`git push origin main`（adg 仓库）→ CI 构建 → 部署 adg-dev01
2. **配 Cube**（adg `.env.dev`）：
   - `CUBE_URL=http://<cube-host>/cubejs-api/v1`（注意含 `/cubejs-api/v1` 前缀，adg POST `{CUBE_URL}/load`）
   - `CUBE_JWT_SECRET=<与 Cube CUBEJS_API_SECRET 相同>`
3. **跑 PG 配置脚本**（在能访问 adg-dev01 的机器）：
   ```bash
   # 编辑 scripts/setup_mom_workshop.py 的 ROLES 列表（多角色多车间，每个角色一个车间范围）：
   #   ROLES = [
   #     {"role_id": <业务"总装车间管理员"adg 角色 id（GET /v1/admin/roles 查 sso_role_id）>, "workshops": ["LCZZ"], "vin_algo": "half"},
   #     {"role_id": <焊装车间管理员角色 id>, "workshops": ["HJZZ"], "vin_algo": "half"},
   #   ]
   python scripts/setup_mom_workshop.py
   ```
   脚本幂等：登记 MOM 数据源 + wip_prod_order 受控对象 + 表规则(query) + **列脱敏规则(vin gateway deny=full)** + 行规则(workshop_code isolate var=workshops) + 角色表授权/列授权(half)/scope(workshops=[LCZZ]) + compile + publish。
   注意：adg `rebuild_field_rule_from_roles` 已修复（保留 field_rule 的 mask_owner），角色列授权不会把 gateway 出口脱敏重置成 cube（依赖 Cube access_policy）。
4. **验证**：`GET /v1/admin/policy/versions` 看到 publish version + `GET /v1/capabilities`（真 token）返回 wip_prod_order。

## 三、ontology 线上部署（10.51.13.7:18090）

1. **部署 4 个改动文件**：config.py / metrics_cube.py / ask_service.py / api/v1/ask.py
   - 推送：`git push team master:mom-ask-layer` → 线上拉取重建 backend 容器
2. **环境变量**（容器/`.env`）：
   - `ADG_GATEWAY_URL=https://iov-admin-gw-dev01.api.deepway.com/adg`（adg API 走网关域名；
     `adg-dev01.deepway-inc.com` 是管理端前端域名，配它只会拿到前端 HTML）
   - `ADG_GATEWAY_TIMEOUT_SECONDS=150`（必须大于 adg 的 `CUBE_QUERY_WAIT_SECONDS` 默认 120s，
     否则 Cube 冷查询会被 ontology 提前掐断）
   - `ADG_AGENT_ID=ontology-ask`
3. **Cube 配置**（`cube-unified/cube/.env`）：
   - `CUBEJS_DEV_MODE=true`（`false` 会强制要求 Cube Store；1.7.37 只认 cubestore/memory，不支持 redis）
   - `CUBEJS_API_SECRET=<强 secret>`（与 adg `CUBE_JWT_SECRET` 相同；dev/prod 都验签）
   - ontology `metrics_cube._headers` 已签 JWT，无需额外改
4. **自检**：`bash scripts/verify.sh`

## 四、真 SSO token 验证

adg `.env.dev` SSO 已配（`SSO_ENABLED=true` + `SSO_USERINFO_URL`）。dev token 验证已过，真 token 验证：

```bash
# 用真 SSO token（终端用户登录态）跑验证脚本（认人+准入+行级注入+列脱敏+审计）
python scripts/verify_sso_token.py "<SSO token>" https://adg-dev01.deepway-inc.com/v1
# 或 curl 单步：
curl -s https://adg-dev01.deepway-inc.com/v1/capabilities -H "Authorization: $TOKEN" | jq '.user_id, .groups, .cubes'
# 期望：user_id=真实用户，groups=SSO 角色，cubes=该角色可见表
```

> **PowerShell 陷阱**（管理端 ontology JWT 验证时）：`$jwt = cd X; python -c "..."` 会把 **cd 输出（空）**赋给 $jwt，python 输出的 JWT 丢失 → token="Bearer"（空 JWT）→ `_is_ontology_jwt` 返回 False → /ask 走 adg → 401。正确写法：`cd X; $jwt = python -c "..."`（先 cd 再赋值），或 `$jwt = python -c "..."`（已在目标目录）。验证：`$jwt.Length` 应 > 100。

- 认人走 SSO（resolve_claims → SsoVerifier → claims）
- 上线前关 dev token：`ALLOW_DEV_TOKEN=false`

## 五、Dify Chatflow 透传 SSO token

Dify 是终端用户问数主入口。Chatflow 的 HTTP 请求节点调 ontology `/ask` 时带终端用户 SSO token。

**DSL 已配透传**（`docs/dify_chatflow_ontology_qa_v1.2.yml`）：
- Start 节点加 `sso_token` 输入变量（text-input, required）
- HTTP 请求节点 headers 加 `Authorization:Bearer {{#1795918900172.sso_token#}}`

**前端调 Dify Chatflow API 时传 inputs**：

```json
POST /v1/chat-messages
{
  "inputs": {"sso_token": "<终端用户 SSO token>"},
  "query": "昨天总装车间做了多少台"
}
```

- Dify 从 SSO 登录态取 token 注入 inputs.sso_token（需 Dify SSO 集成或前端透传）
- LLM 节点须界面手加（DSL 不含 LLM 节点）

链路：`终端用户 SSO 登录 → 前端传 inputs.sso_token → Dify Chatflow → HTTP /ask (Authorization) → adg 认人+准入+行级注入 → Cube → 脱敏+审计 → 回答`

## 六、验证清单（部署后）

- [ ] adg `/healthz` policy_version > 0, cube_configured=true
- [ ] `GET /v1/capabilities`（真 token）返回该用户可见 cubes
- [ ] `POST /v1/cube/load`（真 token, wip_prod_order.count）返回 data（非 403/401）
- [ ] ontology `/api/v1/ask`（带 token）route=cube, governed=true
- [ ] 不同车间角色查询结果隔离（LCZZ 角色 vs ZX 角色，数据不串）
- [ ] adg 审计有记录（`GET /v1/admin/audit/events`），detail.filters 含行级注入结果（如 `workshop_code in [LCZZ]`），可追溯行级隔离生效

## 本地已验证的铁证（部署前参考）

1. **快照模式行级注入**：plant_a_manager → `workshop_code in [LCZZ]`（viewer 不注入）
2. **ontology 端到端**：`/ask`→LLM→adg→桩，`workshop_name + workshop_code in[LCZZ]` 叠加
3. **PG 模式行级注入**：test_role_01 真实角色 → `workshop_code in [LCZZ]`
4. **PG 模式列脱敏**：vin gateway → `DW12345678` 出口脱敏成 `******`（masked_columns=vin，decision=mask）
5. **单测**：adg 185 passed/1 skipped（含 8 行级注入 + 3 Continue wait + 5 mask_row member + 5 角色派生规则含 rebuild mask_owner/compile roles）/ ontology 全过（exit=0，test_query_client 11 单测含 Bearer strip + _headers 签 JWT）
6. **Bearer strip + 审计行级注入**：dev token 含 Bearer 前缀 → GatewayCubeClient 剥 Bearer → adg 裸 token 认人（LOAD 200）；审计 detail.filters 记录行级注入（`workshop_code in [LCZZ]`），行级隔离可追溯
