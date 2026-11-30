# AGENTS.md — 元枢 / 深向智能问数

给 AI 助手和接手开发的人看的入口。**改动前先读这一页**，能省掉一轮试错。

## 这是什么

三层架构的**数据问答平台**，跑在整车 MOM + Doris 数仓之上：

```
指标层 (Cube)     174 个已定义指标 / 36 个 cube，口径写在 cube-unified/cube/model/*.yml
语义层 (SQLite)   44 条口径约束，回答问题时自动挂到结果上
对象层 (PostgreSQL) 对象索引 + 对象连线物化
问数入口          POST /api/v1/ask —— 指标路由 + 口径约束 + 拒答规则
```

一句话：**用大模型把自然语言转成受治理的指标查询，答不了的明说，不编数。**

## 本机怎么跑

```powershell
cd D:\pythonWorkSpace\ontology-driven-platform
powershell -ExecutionPolicy Bypass -File .\start-all.ps1    # 起前端/Cube/后端/Postgres/Redis
powershell -ExecutionPolicy Bypass -File .\stop-all.ps1     # 全停（加 -KeepPostgres 保留库）
```

| 服务 | 地址 | 说明 |
|---|---|---|
| 前端 | http://127.0.0.1:5179 | Vue + Vite，账号 `admin` / `bonc` |
| 后端 | http://127.0.0.1:8001 | FastAPI，文档 `/docs` |
| Cube | http://127.0.0.1:4000 | 指标层 Playground |
| Postgres | 127.0.0.1:5432 | 数据目录 `D:\pythonWorkSpace\pg\data` |

**改完前端必须 Ctrl+Shift+R 硬刷新**（Vite 缓存）。

## 关键目录

```
backend/app/services/ask_service.py   问数核心：路由、时间窗、枚举对齐、空值分类、约束挂载
backend/app/services/metrics_cube.py  指标层封装（Cube 查询/元数据）
cube-unified/cube/model/mom.yml       MOM 指标定义（9 cube / 19 measure）
cube-unified/cube/cube.js             driverFactory：Doris（默认）+ MOM MySQL（dataSource=mom）
backend/ontology.db                   语义层 + 对象索引（SQLite，已含 44 条约束）
docs/                                 PRD V2.0、验收用例、部署实施记录
deploy/                               部署包源码（Dockerfile / compose / install.sh / 种子库）
```

## 常用命令

```powershell
# 后端单测（改造问数逻辑后必跑，基线 359 passed, 1 skipped）
cd backend; .\.venv\Scripts\python.exe -m pytest

# 前端构建（npm run build 会因 253 个 vue-tsc 报错失败，只能用 vite）
cd frontend; .\node_modules\.bin\vite.cmd build

# 端到端问一句
curl -s -X POST http://127.0.0.1:8001/api/v1/ask -H "Content-Type: application/json" `
  -d '{"question":"昨天总装车间做了多少台","stream":false}'
```

## 数据源

| 库 | 地址 | 用途 |
|---|---|---|
| Doris | 10.51.1.126:9030（用户 `mcpread`） | `dwh_dwd/dws/ads/dim/ods` |
| MOM MySQL | 10.75.55.2:3306，库 `deepway-mom` | 生产只读从库，314 表 / 约 1.2 亿行 |

> `deepway-mom` 带连字符，SQL 里必须加反引号。

## 踩过的坑（按代价排序）

1. **Cube 1.7.37 需要 Node 24**。CLI 只检查 ≥22，但 `@cubejs-backend/native` 在 Node 22 上加载失败 → 基础镜像必须 `node:24-bookworm-slim`。
2. **npm / pip 必须用国内源**。官方源实测 19.7 kB/s：`npm i` 36 分钟、`pip i` 3 小时未完成；换 npmmirror / 清华源后 10 秒 / 29 秒。
3. **Cube 多数据源不能用 `CUBEJS_DS_*`**（OSS 版不支持），必须写 `driverFactory`；且任何分支都必须返回显式 DriverConfig，返回 `undefined` 直接启动失败。
4. **模型会输出 `["today"]` / `["today","today"]` 这种畸形 dateRange**。Cube 按区间解析 → 0 行。`_normalize_date_range` 已兜住，别删。
5. **T+1 指标（资金余额、库龄快照）问"今天"必然空**。已实现"问题未提时间则退回最近一天"，别改成直接返空。
6. **空结果要分两种**：计数类（台/件/次/台次）返回 `0.0`；比率类返回"无法计算（分母为 0）"。都已实现并有验收用例。
7. **班组 / 国内出口车型维度不存在**（库里没字段）。平台会显式提示"未按 X 过滤"，不要改成静默返回全量。
8. **车间名对不上时要拒绝出数**，不能丢掉过滤条件返回全量（`自卸车间` / `装配车间` 这类已拦截）。
9. **`.gitignore` 里 `.venv/` 要带点**。写成 `backend/venv/` 会让 `git add` 去索引三万个 site-packages，撞 `.cubestore/LOCK` 权限直接失败。
10. **PowerShell 的 `Select-Object -First N` 接在 git 命令后会掐断管道**，导致 `git add` 只跑一半。

## 文档索引

| 文件 | 内容 |
|---|---|
| `docs/整车MOM智能问数功能PRD_V2.0_口径确认版.docx/.md` | 口径确认版 PRD：12 交付 + 4 不交付 + 6 条业务规则 |
| `docs/整车MOM智能问数测试用例_V2.0.xlsx` | 58 条验收用例（5 个工作表） |
| `docs/整车MOM智能问数测试用例_V2.0_执行结果.xlsx` | 首轮执行结果 |
| `docs/部署实施记录.md` | 部署方案、12 个部署问题、验收数据、运维手册 |
| `docs/dify_regression_19cases.py` | Dify 接入回归（`DIFY_APP_KEY=xxx python ...`） |
| `docs/model-services.md` | chat / embedding 配置与实测 |
| `docs/dify_chatflow_ontology_qa_v1.2.yml` | Dify Chatflow DSL（唯一可用版本；LLM 节点必须界面手加） |
| `docs/会话记录-2026-11-30.md` | **最近一次会话交接**：Auto-Ontology 上线、文档建本体流水线、Dify 调优、待办清单 |
| `deploy/README.md` | 部署包说明：仓库里有什么、没有什么 |
| `deploy/auto-ontology/README.md` | 临时分析引擎的本地补丁说明 |

## 提交约定

```
仓库   https://github.com/wangjitao123/W-ontology-platform.git
分支   team → mom-ask-layer（main 是团队另一条历史，与本地无共同祖先，不要强推）
推送   git push team master:mom-ask-layer
```

- 可交付 tar.gz **不入库**，走 GitHub Release；用 `bash deploy/build-package.sh` 重建
- Auto-Ontology 上游源码**不入库**，用 `bash deploy/fetch-auto-ontology.sh` 拉取
- `deploy/.env` 与 `deploy/db/seed/ontology.db` 含真实只读库凭据，**仅限私有仓库**

## 线上环境

```
服务器   /data/mcp/wjt/本体语义层/_linux_deploy
访问     http://10.51.13.7:18090（admin / bonc）
自检     bash scripts/verify.sh
日志     docker compose logs -f backend
```

12 个容器，宿主端口 `18090 / 8001 / 14000 / 25433 / 19000 / 19001 / 3001 / 3002`。
除 18090 外都只绑 127.0.0.1。

**临时分析引擎（Auto-Ontology）本期未部署** —— 构建期要 git clone GitHub，该机不通。指标层不受影响。
