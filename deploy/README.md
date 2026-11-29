# 元枢（本体 + 语义层 + 指标层）· Auto-Ontology · MinIO 全栈部署包

## 零、仓库里有什么、没有什么

| 内容 | 在仓库 | 说明 |
|---|---|---|
| 平台自研代码（backend / frontend / cube 模型 / docs） | ✅ | 直接 clone 即可 |
| 部署脚本、Dockerfile、compose、种子库 | ✅ | deploy/ 下 |
| Auto-Ontology **本地改动**（Dockerfile 补丁 + patches + .env） | ✅ | deploy/auto-ontology/，只是叠加层 |
| Auto-Ontology **上游源码**（29 MB，第三方） | ❌ | 用 ash deploy/fetch-auto-ontology.sh 拉取 |
| 可交付 tar.gz（26 MB 二进制） | ❌ | 走 GitHub Release，或 ash deploy/build-package.sh 自建 |

**别人拿到仓库后的最短路径**：

```bash
git clone <本仓库> && cd <仓库>
bash deploy/build-package.sh          # 只装主体（不含临时分析引擎）
# 或
bash deploy/fetch-auto-ontology.sh    # 拉引擎源码（需能访问 github）
AUTO_ONTOLOGY_DIR=../auto-ontology bash deploy/build-package.sh   # 含引擎
```

---
> **获取可交付的 tar.gz 包**
> 本仓库只保存部署包的**源码**（Dockerfile / compose / install.sh / 种子库）。
> 二进制包请到 [Releases](../../releases) 下载 ontology-deploy-*.tar.gz；
> 或在本机执行 ash deploy/build-package.sh 自行组装（产物含 app 代码，永远与仓库同版本）。

---
一句话：**一个 `docker compose up -d` 起全套**——问数平台 + 174 个已定义指标 + 44 条口径约束 + 临时分析引擎（NL→SQL）+ 对象存储。

---

## 一、包里有什么

```
docker-compose.yml          12 个服务的编排（含 3 个一次性初始化任务）
.env.example                端口 / 数据库 / MinIO 账号
docker/                     三个自建镜像的 Dockerfile + nginx 配置 + 后端入口脚本
db/init/01-init.sh          Postgres 首启：建对象库 + 装 pgvector / pg_trgm
db/seed/ontology.db         种子库 1.2MB（14 对象类型 / 92 属性 / 44 约束 / 11 证据 / 8 绑定）
scripts/install.sh          一键部署（检环境 → 生成配置 → 构建 → 启动 → 建索引 → 自检）
scripts/verify.sh           9 组自检（每个服务、两个数据源、端到端问一句）
scripts/backup.sh           备份（SQLite + Postgres + Cube 模型 + MinIO 桶 + 配置）
templates/backend.env.template
systemd/                    备选：不用 Docker 的原生部署指引 + unit 文件
src/
  backend/                  FastAPI（requirements-deploy.txt：78 个包，实测可装）
  frontend/                 Vue 3 + Vite
  cube-unified/cube/        Cube 指标层：8 个模型文件 / 36 cube / 174 指标
                            └─ model/cubes/  mom.yml(9) wms.yml(6) sales.yml(6)
                                inventory.yml(5) otd.yml(5) fund.yml(3)
                                ar.yml(1) finance.yml(1)
  auto-ontology/            NVIDIA Auto-Ontology（上游源码，未改业务逻辑）
  docs/                     平台文档 + 最新 PRD
MANIFEST.txt                文件清单与 SHA256
```

## 二、目标机要求

| 项 | 要求 |
|---|---|
系统 | x86_64 Linux（Ubuntu 22.04/24.04 或同等） |
Docker | 20.10+ 且带 compose v2 插件 |
磁盘 | **≥ 12 GB**（镜像 + 构建缓存：pgvector、redis、minio、node 构建、python 构建、Auto-Ontology） |
内存 | **≥ 8 GB**（Auto-Ontology 的 Next.js 构建吃内存；建议 16 GB） |
CPU | ≥ 4 核（首次构建会并行编译） |
网络 | 构建时能拉 Docker Hub / PyPI / npm；运行时能连 **Doris** 和 **MOM MySQL** |
权限 | 当前用户在 `docker` 组 |

## 三、部署

> **本包已把配置全部预置好了，装的时候不需要输入任何参数。**
>
> 四份 `.env` 里已经写好了：数据库随机密码、MinIO 账号、chat 模型（内网 AI 网关
> `10.51.13.7:8000` + `/models/GLM-5.3-Flash`）、embedding（vLLM bge-m3 `10.51.13.7:8251`
> + 1024 维）、Doris 与 MOM MySQL 的只读凭据、Auto-Ontology 的 target_db 连接串。
> 这些凭据都实测能连（Doris `dwh_dwd` 80 张表 / MOM 314 张表）。
>
> ⚠️ **因此这个包内含生产只读凭据和模型 key，不要外传、不要提交到公开仓库。**
> 需要脱敏版本时用 `.env.example` + `templates/` 里的模板重新生成。

```bash
tar xzf ontology-deploy-*.tar.gz
cd _linux_deploy
bash scripts/install.sh
```

或者跳过脚本直接起：

```bash
docker compose build && docker compose up -d
bash scripts/verify.sh
```

**首次构建 20~40 分钟**（78 个 pip 包 + 前端 npm + Auto-Ontology 的 Python/Node 双构建）。

### 想改配置时

| 改什么 | 改哪个文件 |
|---|---|
端口 / 数据库 / MinIO 账号 | `.env` |
chat 模型 / Cube 密钥 | `src/backend/.env` |
Doris / MOM 数据源 | `src/cube-unified/cube/.env` |
embedding / target_db | `src/auto-ontology/.env` |

改完 `docker compose up -d` 即可（改了 `EMBED_DIMENSION` 需要清向量表，见 `src/docs/model-services.md`）。

然后自动完成：写四份 `.env` → 构建 → 启动 → 等健康 → **重建对象索引** → 自检。

**首次构建 20~40 分钟**（78 个 pip 包 + 前端 npm + Auto-Ontology 的 Python/Node 双构建）。

## 四、部署后的三件事

1. **补 Doris 凭据**：种子库里的 3 条 Doris 连接凭据是空的（`vault://REPLACE_ME`），登录后到「数据接入」重填。
2. **改 admin 密码**：默认 `admin / bonc`。
3. **收端口**：默认只有前端 `${WEB_PORT}`（8080）对全网开放。

## 五、服务与端口

**端口已按目标服务器现有服务避让过**（该机跑着 dify / ongrid / langfuse / 多个 minio 等 40+ 容器）：

| 服务 | 容器内端口 | 宿主端口 | 作用 | 为什么是这个端口 |
|---|---|---|---|---|
frontend | 80 | **8090** | 唯一对外入口 | 原 8080 被 `difypro-nginx-1` 占用 |
backend | 8001 | 127.0.0.1:8001 | FastAPI | 8001 空闲 |
cube | 4000 | 127.0.0.1:4000 | 指标层 | 4000 空闲 |
auto-ontology | 3001 | 127.0.0.1:3001 | 临时分析（NL→SQL） | 3001 空闲 |
ingestion-service | 3002 | 127.0.0.1:3002 | schema 摄取 | 3002 空闲 |
postgres | 5432 | **127.0.0.1:15432** | pgvector，三库共用 | 原 5432 被 `langfuse-deploy-postgres-1` 占用（容器内仍是 5432） |
redis | 6379 | **不暴露** | 监控采集缓存 | 宿主已有 2 个 redis |
minio | 9000 | **127.0.0.1:19000** | 对象存储 | 原 9000 被 clickhouse 占用（容器内仍是 9000） |
minio 控制台 | 9001 | **127.0.0.1:19001** | 桶/文件管理 | 与已有 minio 控制台错开 |
auto-ontology-frontend | 3000 | 需 `--profile adhoc-web` → **13000** | NVIDIA 自带 UI（可选） | 原 3000 被 grafana 占用 |

`install.sh` 在构建镜像**之前**会逐个检测这些端口，被占用就报错退出并告诉改哪个变量——不会等 30 分钟构建完才发现。

改端口只改根 `.env`，例：

```ini
WEB_PORT=8090
POSTGRES_PORT=15432
MINIO_PORT=19000
MINIO_CONSOLE_PORT=19001
```

容器之间走 compose 内部网络（服务名），与宿主端口无关，改宿主端口不影响功能。

## 六、架构

```
                     浏览器 :8080
                         │
                 ┌───────▼────────┐
                 │ frontend(nginx) │ 静态 + /api 反代（SSE 不缓冲）
                 └───────┬────────┘
                         │
                 ┌───────▼─────────┐
                 │ backend :8001   │ 本体 / 语义层 / 护栏 / SQLite 元数据
                 └──┬────┬────┬────┘
                    │    │    │
        ┌───────────▼┐ ┌─▼──────────┐ ┌▼──────────┐ ┌▼────────┐
        │ cube :4000 │ │auto-ontol. │ │ redis     │ │ minio   │
        │ 36 cube    │ │:3001/:3002 │ │ 缓存       │ │ 对象存储 │
        └─────┬──────┘ └─────┬──────┘ └───────────┘ └─────────┘
              │              │
     ┌────────┴───────┐      ▼
     ▼                ▼   postgres(pgvector)
  Doris(外部)    MOM MySQL   ├ auto_ontology
  27 cube        (外部)      ├ ontology_objects
                9 cube       └ ontology.db 在卷里（SQLite）
```

**为什么一个 Postgres 三方共用**：都只是"存结构化数据"，起三个实例纯属浪费。三个库互不干扰，且 Auto-Ontology 的 pgvector 扩展对元枢也有用（以后加向量检索不用重建库）。

## 七、能问什么

部署完指标层是 **36 cube / 174 指标**，覆盖 8 个域：

| 域 | cube 数 | 指标数 | 数据源 |
|---|---|---|---|
销售（合同/定金/交付/里程/出口） | 6 | 8 | Doris |
应收（账龄/余额） | 1 | 13 | Doris |
财务（资产负债/利润/收入） | 1 | 57 | Doris |
资金（银行余额/融资/到期） | 3 | 8 | Doris |
库存（库龄/整车/b2b/明细） | 5 | 46 | Doris |
交付 OTD（计划/执行/分布） | 5 | 13 | Doris |
WMS 仓储（库存/出入库） | 6 | 10 | Doris |
**整车 MOM（产量/工序/质量/返修/设备）** | **9** | **19** | **MOM MySQL** |

MOM 的 19 个指标对应最新 PRD V2.0 的 P01–P12（详见 `src/docs/`）。

**能答的例子**：

```
今天总装车间做了多少台           → 完工台数 = 107.0 台（截至 15:04）
本月下线合格率多少               → 下线合格率 = 100.00%
今天各工序完成多少台             → 按工序拆分，7 行
本月返修台次                    → 1,800.0 台次
今天入库了几单                   → 22.0 单
WMS 库存总量                    → 1,030 万件
```

**明确答不了的**（会给出原因，不编数）：

```
人均产能 / 有效作业时长 / 设备开机率 / 产量达成率   ← 数据源不存在或口径不成立
班组维度 / 车型（国内/出口）                        ← 库里无字段
需要窗口函数的（每个客户最近3次订单间隔）            ← 走临时分析引擎
```

## 八、三个容易踩的点（配置里已处理）

**1. Cube 模型目录是 bind mount**

```
./src/cube-unified/cube/model  ←→  cube:/cube/model  和  backend:/opt/cube/model
```

后端的「指标定义」会往 `model/cubes/*.yml` 写文件，放镜像里重启就丢。

**2. 前端构建用 `npx vite build`，不是 `npm run build`**

后者是 `vue-tsc -b && vite build`，项目有 253 个历史 TS 错误，vue-tsc 必然失败。

**3. Cube 连两个数据源，靠 `cube.js` 的 `driverFactory` 路由**

`CUBEJS_DS_<NAME>_*` 那套环境变量在开源版（file-based model）**不生效**——请求仍打到默认库。所以用 `driverFactory` 显式构造。另外这个版本的 Cube **不接受** `undefined` 作为默认分支返回值，必须显式给配置。

## 九、自检

```bash
bash scripts/verify.sh
```

9 组：容器状态 → 核心服务（含 MinIO）→ 指标层（cube/指标数）→ **两个数据源各抽一个指标实跑** → 对象层 → 语义层 → **端到端问一句** → 前端 SPA → 数据卷。

出问题直接指到那一层：

```
✗ MOM MySQL 数据源不通 —— 检查 cube 的 .env 里 MOM_DB_* 和网络
✗ 对象索引为空 —— 执行：curl -X POST http://127.0.0.1:8001/api/v1/studio/index/sync
```

## 十、备份 / 升级

```bash
bash scripts/backup.sh /backup/$(date +%F)

# 升级
docker compose down                      # 保留数据卷
# 解压新包覆盖源码目录，保留四份 .env
docker compose build && docker compose up -d
bash scripts/verify.sh
```

`backups/<时间戳>/`：`ontology.db`、`ontology_objects.sql`、`all_databases.sql`、`cube-model.tar.gz`、`minio-bucket.tar.gz`、`env.tar.gz`（含密钥，单独保管）。

## 十一、常见故障

| 现象 | 原因与处理 |
|---|---|
`backend` 一直 restart | `docker compose logs backend`。多半是 `src/backend/.env` 的 `OBJECT_STORE_URL` 密码含特殊字符没转义 |
`cube` 健康检查不过 | Doris/MOM 连不上。`docker compose logs cube` |
指标层 cube 数少于 36 | `model/cubes/*.yml` 有语法错误会让**整个实例**编译失败（故障域合并）。逐个 `python -c "import yaml;yaml.safe_load(open(f))"` |
对象层为空 | Postgres 通了但没同步：`curl -X POST http://127.0.0.1:8001/api/v1/studio/index/sync` |
`auto-ontology` 起不来 | 它要 pgvector。确认 `01-init.sh` 跑过：`docker compose exec postgres psql -U postgres -d auto_ontology -c '\dx'`。**初始化脚本只在数据卷为空时执行一次** |
`auto-ontology` 起来了但问数报错 | 多半是 **embedding 模型**没配（DeepSeek 不提供 embeddings），或 vector 列还没灌数据 |
MinIO 容器起不来 | `MINIO_ROOT_PASSWORD` 少于 8 位会被拒绝启动 |
改了 `01-init.sh` 没生效 | 只在卷为空时执行。`docker compose down -v` 会重建卷（⚠️ 丢数据） |

## 十二、已知限制（诚实清单）

**1. 本包没有在真实 Linux 上跑过**

源码、配置、编排逻辑都在开发机（Windows + 原生进程）验证过，**但 Docker 镜像构建和 compose 编排没实际执行过**（开发机 Docker 已被卸载）。首次部署请预留排查时间，`verify.sh` 会指出卡在哪一层。

**2. 种子库里的凭据是空的**

3 条 Doris 连接为 `vault://REPLACE_ME`，必须登录后重填——为了不把生产密码打进部署包。

**3. 对象索引要重新抽一次**

种子库不含对象实例（7.5 万条存在 Postgres 里）。`install.sh` 会自动调一次同步；失败就登录后在「资产目录」点「重建对象索引」。

**4. Auto-Ontology 需要 embedding 模型，且维度必须对**

只有 chat 模型不够——语义检索要 embeddings。本环境已验证 **vLLM + bge-m3（1024 维）**，
配置见 `src/docs/model-services.md`。

**`EMBED_DIMENSION` 必须等于模型输出维度**（bge-m3=1024 / nemotron=2048）。填错的表现是：
容器健康、健康检查全绿，但日志里全是 `inline embed failed`，临时分析永远查不出东西。
上游 Dockerfile 会自动跑 `patches/apply_local_patches.py` 把维度改成读环境变量，所以写对 `.env` 即可。

**5. 权限隔离（PRD R001）没实现**

平台没有「用户 → 车间」的权限映射数据源，本期所有用户可见全量车间数据。

**6. 三处数据现状会让人误判**

```
自卸车车间仅 8 单（深途总装 168,590 单）
质量/返修表无车间字段 → 质量类指标不能按车间过滤
下线检测有 1,014 条未来时间脏数据（已剔除）
```

这些都在语义层写成约束了，问到时会带出来。

---

## 附：不用 Docker 怎么办

见 `systemd/README.md`。**但那套不覆盖 Auto-Ontology 和 MinIO**——前者要 pgvector + Python/Node 双运行时，后者要单独装 MinIO 服务。没有 Docker 时问数只能用指标层（174 个指标照常可用），临时分析不可用。
