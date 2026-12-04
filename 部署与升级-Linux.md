# 本体语义层 · Linux 部署与升级指南

> 沉淀自 2026-12-04 WMS 修复部署实战（完整记录见 `docs/部署实施记录.md` 与
> `D:\pythonWorkSpace\ai-agent\data-agent\wms-wenshu\DEPLOY-2026-12-04.md`）。
> 分工模式：**AI 侧准备升级包和命令 → 你在服务器上执行 → AI 远程验证**（AI 无服务器 SSH 权限）。

## 1. 服务器拓扑（10.51.13.7）

| 项 | 值 |
|---|---|
| 部署目录 | `/data/mcp/wjt/本体语义层/_linux_deploy`（12 个容器） |
| 平台入口 | `http://10.51.13.7:18090`（admin / bonc）；自检 `bash scripts/verify.sh` |
| Cube | compose 服务名 `cube`，宿主 14000→容器 4000；**模型是 bind mount**（`./src/cube-unified/cube/model:/cube/model`，dev 模式）→ **restart 即重载模型，无需重建镜像** |
| WMS MCP | `/data/mcp/mcp_mcp_wenshu`，**nohup 裸进程，不走 systemd**（`systemctl restart` 找不到服务） |
| Doris | 10.51.1.126:9030（mcpread / dwh_*） |
| 端口 | 18090 / 8001 / 14000 / 25433 / 19000 / 19001 / 3001 / 3002（除 18090 外只绑 127.0.0.1） |

## 2. 按改动类型选路径

| 改了什么 | 走哪条路 | 见 |
|---|---|---|
| backend 前后端代码（镜像内） | git 推送 → 服务器更新源码树 → **rebuild 镜像** | §5 |
| Cube 模型（`cube-unified/cube/model/**.yml`） | 升级包覆盖 → `docker compose restart cube` | §4.1 |
| WMS MCP 代码（node_parse 等 .py） | 升级包覆盖 → nohup 环境变量继承重启 | §4.2 |
| Dify 提示词/代码节点 | 网页上改节点（或导入新 DSL，API Key 会变） | DEPLOY 记录第 3 节 |

## 3. 升级包规范（Windows 上打）

**必须用 Python zipfile，禁用 `Compress-Archive`**（后者条目名是反斜杠，Linux 解压会生成字面量 `src\cube-...` 文件，真文件根本没被替换——本次实际踩过）：

```powershell
# 在仓库根目录；arcname 一律正斜杠
python -c "import zipfile; z = zipfile.ZipFile('deploy/fix-wms-names/fix-wms-names.zip', 'w'); z.write('deploy/fix-wms-names/UPGRADE.md', 'UPGRADE.md'); z.write('src/cube-unified/cube/model/cubes/wms.yml', 'src/cube-unified/cube/model/cubes/wms.yml'); z.close()"
```

包内约定：根放 `UPGRADE.md`（问题/修复/部署/验证/回滚五段式），其余按仓库相对路径放。

上传：`scp deploy/xxx/xxx.zip root@10.51.13.7:/tmp/`

## 4. 升级包替换（实战命令）

### 4.1 Cube 模型（以 fix-wms-names 为例）

```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy

# 1. 备份（带时间戳）
cp src/cube-unified/cube/model/cubes/wms.yml \
   src/cube-unified/cube/model/cubes/wms.yml.bak$(date +%m%d%H%M)

# 2. 解压（必须在 _linux_deploy/ 里面执行，不是外层的 本体语义层/）
python3 -m zipfile -e /tmp/fix-wms-names.zip .

# 3. 指纹验证（替换成功与否看这里，别只看不报错）
grep -c 'name: materiel_name' src/cube-unified/cube/model/cubes/wms.yml   # 期望 4（旧文件是 3）

# 4. 重启（bind mount + dev 模式 → 自动加载新模型）
docker compose restart cube

# 5. 验证 meta（readyz 200 后）
curl -s http://localhost:14000/cubejs-api/v1/meta -H "Authorization: <token>" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); ms=[c for c in d['cubes'] if c['name']=='wms_material_stock'][0]; print([x['name'] for x in ms['dimensions']])"
# 期望 15 个维度（含 materiel_name / supplier_name）
```

### 4.2 WMS MCP（nohup 裸进程，环境变量不能丢）

```bash
cd /data/mcp/mcp_wms_wenshu
python3 -m zipfile -e /tmp/wms-wenshu.zip .

# 带原进程环境变量重启（ADG_BASE 等配置都在进程环境里，没有 .env 文件）：
OLD=$(pgrep -f wms_mcp_server | head -1)
PYCMD=$(ps -eo cmd= | grep wms_mcp_server | grep -v grep | head -1 | cut -d' ' -f1)
tr '\0' '\n' < /proc/$OLD/environ | grep -E '^(ADG_|MCP_|WMS_|CUBE_|WIKI_)' > /tmp/mcp_wms.env
kill "$OLD"; sleep 2
nohup bash -c "set -a; . /tmp/mcp_wms.env; set +a; exec $PYCMD wms_mcp_server.py" \
  >> logs/stdout.log 2>> logs/stderr.log &

# 验证：在能连 ADG 的机器上跑 python test_live.py（13 条）+ test_mcp_remote.py（3 条）
```

### 4.3 回滚

```bash
# Cube：cp xxx.yml.bakxxxx xxx.yml && docker compose restart cube
# MCP：kill 新进程 → 用 /tmp/mcp_wms.env + 备份目录重启（升级前先整目录 cp -r 备份）
```

## 5. backend 代码（git 路径）

```powershell
# Windows 侧：本地 master → team 远端 mom-ask-layer（线上部署拉的就是这个分支）
cd D:\pythonWorkSpace\ontology-driven-platform
git push team master:mom-ask-layer
```

```bash
# 服务器侧：更新 _linux_deploy 里的源码树（git 拉取或直接替换文件）后：
cd /data/mcp/wjt/本体语义层/_linux_deploy
docker compose build backend && docker compose up -d backend   # 镜像内代码必须 rebuild
docker compose logs -f backend                                  # 盯启动日志
```

> 注意：`docker compose restart backend` **不会**加载新代码（restart 不 rebuild）。

## 6. 日常运维速查

```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy
docker compose ps                    # 容器状态（12 个）
docker compose logs -f backend       # 后端日志
docker compose logs -f cube          # 指标层日志
bash scripts/verify.sh               # 全栈自检
# 备份：
docker compose exec postgres pg_dumpall -U postgres > backup-$(date +%F).sql
docker compose exec backend sh -c 'cat /app/ontology.db' > ontology-$(date +%F).db
```

## 7. 踩过的坑（按代价排序）

1. **Compress-Archive 的 zip 在 Linux 解不出目录树**——条目名带反斜杠，`python3 -m zipfile -e` 会创建字面量 `src\cube-...` 文件，真文件没换；grep 计数对不上（期望 4 实际 3）就是中招。**打包一律用 Python zipfile。**
2. **解压目录搞错**——必须在 `_linux_deploy/` 里面解（zip 里是仓库相对路径），解到外层 `本体语义层/` 等于没换。清理散落文件：`find . -maxdepth 1 \( -name '*\\*' -o -name 'UPGRADE.md' \) -print -delete`
3. **WMS MCP 不走 systemd**——`systemctl restart mcp-wms-wenshu` 报 not found；必须用 §4.2 的 pgrep + environ 继承法，否则丢环境变量起不来。
4. **Cube 改完以 meta 为准**——bind mount + dev 模式下 restart 即重载；判断生效别只看 grep 文件，要 curl `/cubejs-api/v1/meta` 看维度清单。
5. **CRLF/LF**——Windows 开发目录与服务器文件的行尾差异会让 diff 全红；比对先归一化行尾再算差异。
