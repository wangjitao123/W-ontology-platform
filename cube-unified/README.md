# cube-unified — 统一 Cube 实例

四个看板问数（销售 / 库存库龄 / 财务指标 / 应收账款）共用的 **单个 Cube 实例**（:4000）。

## 为什么合并

- 13 个 cube 名互不重复，成员天然带前缀（`contract_vehicle.*` / `aging_summary.*` /
  `finance_summary.*` / `ar_open_items.*`），零冲突
- 4 个 Node 进程 → 1 个：省内存、一份配置、一个健康检查
- 各项目独立的 yml **保持独立**（生成脚本与"单一真相"原则不变）

## 模型目录

```
cube/model/cubes/
├── sales.yml       （6 cube：合同/定金/交付/里程/海外合同/海外交付）
├── inventory.yml   （5 cube：库龄汇总/整车/WMS/B2件/TOP5）
├── finance.yml     （1 cube：财务指标月度汇总 56 指标）
└── ar.yml          （1 cube：应收账款未清项 13 指标）
```

⚠️ **不要手改这里的 yml** —— 改口径去各项目的 `*_semantic.yaml`，重跑该项目
`build_cube_model.py`，再跑本目录 `sync_model.py` 同步过来。

## 常用操作

```bash
# 启动（端口 4000）
cd cube && npm run dev

# 同步最新模型（改了任何语义 YAML 之后）
python sync_model.py

# 健康检查（/readyz 会超时，用 /meta）
curl -s -H "Authorization: unified-cube-local-dev-secret-change-me" ^
  http://127.0.0.1:4000/cubejs-api/v1/meta
```

## 客户端指向

四个项目的 `cube/.env` 已统一为客户端配置（`CUBE_API_URL=http://127.0.0.1:4000`
+ 统一 secret），旧配置备份为 `cube/.env.retired.bak`。
各项目独立 Cube 实例（4000/4001/4002/4003 旧端口）已退役。

## ⚠️ 注意

- **故障域合并**：任何一个 yml 语法错误会导致整个实例编译失败（四套一起挂）——
  `sync_model.py` 落盘前会先逐个校验 YAML 可解析，仍需注意
- dev 模式无鉴权：**4000 不要对外放行**，只暴露各项目的 MCP 端口
- Cube Store 占 3030：同机只能跑一个 Cube 实例（含各项目旧实例，别同时启动）
- **⛔ 已知端口冲突（Linux 服务器实测踩过）**：3030 常被 Dify 栈的 docker-proxy 占用
  （langfuse 等），症状 = /meta 秒通但 /load 全部挂死/400，日志报
  `error binding to 0.0.0.0:3030 ... Address already in use`。
  修复：cube/.env 加 `CUBESTORE_SERVER_ADDR=127.0.0.1:3032` 后重启
- 另：npm 启用 allow-scripts 时会拦截 native/cubestore 的 postinstall 下载——
  手动补：`cd node_modules/@cubejs-backend/cubestore && node bin/post-install`
