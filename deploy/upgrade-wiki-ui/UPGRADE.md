# wiki 口径知识库 · 管理界面升级（前后端）

> 前置：`upgrade-wiki.zip`（只读 wiki API + 37 个口径 md）已部署并验证通过。
> 本包是它的增量：**后端写接口 + 前端管理页面**。

## 变更内容

| 类型 | 路径 | 说明 |
|---|---|---|
| 修改 | `src/backend/app/api/v1/wiki.py` | 新增 `POST /wiki/write`、`DELETE /wiki/{key}`（`require_user` 鉴权） |
| 修改 | `src/backend/app/services/wiki_service.py` | 新增 `write_page` / `delete_page`；`to_dict` 补 `summary` 字段 |
| 新增 | `src/frontend/src/api/wiki.ts` | 前端 API 封装 |
| 新增 | `src/frontend/src/views/metrics/WikiManageView.vue` | 口径知识库页面 |
| 修改 | `src/frontend/src/router/index.ts` | 加 `/metrics/wiki` 路由 |
| 修改 | `src/frontend/src/components/common/AppSidebar.vue` | 指标中心加「口径知识库」菜单 |
| 覆盖 | `wiki/global/*.md` | 37 个条目补 `summary` 字段（页面显示用） |

> ⚠️ **如果服务器上的 `wiki/global/` 有手工修改过**，解压前先备份，只覆盖代码、跳过 `wiki/`：
> ```bash
> cp -r wiki wiki.bak
> unzip -o upgrade-wiki-ui.zip 'src/*'
> # 然后手工为改过的 md 补 summary 字段（或保留 title 兜底）
> ```

## 部署步骤

### 1. 上传并解压

```bash
scp upgrade-wiki-ui.zip root@<服务器>:/data/mcp/wjt/本体语义层/_linux_deploy/
ssh root@<服务器>
cd /data/mcp/wjt/本体语义层/_linux_deploy
unzip -o upgrade-wiki-ui.zip
```

### 2. 重新构建（后端改了代码，前端加了页面，都要 build）

```bash
docker compose build backend frontend
docker compose up -d backend frontend
docker compose ps backend frontend
```

> 前端镜像是 `COPY src/frontend/` 后 `npx vite build`，只要源码在 `src/frontend/src/`，build 时自动编译，不用本地出 dist。

### 3. 验证

**页面**（浏览器）：

```
http://10.51.13.7:18090
→ Ctrl+Shift+R 硬刷新
→ 左侧菜单「指标中心」→ 底部「口径知识库」
```

应看到：顶部 4 个统计卡片（37 / 拦截 / 警示 / 自动挂载）、左侧列表、点开有详情、右上「+ 新建口径」。

**接口**：

```bash
# 只读仍正常
curl -s http://localhost:18090/api/v1/wiki/list | python3 -c "import sys,json;print('total:',json.load(sys.stdin)['total'])"

# 写接口需要登录 token（页面里由 axios 自动带 JWT）
curl -s -X POST http://localhost:18090/api/v1/wiki/write \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <你的token>" \
  -d '{"key":"__测试","summary":"测试用","title":"测试","severity":"info","usage_mode":"auto","content":"正文"}'
# 返回 {"ok":true,...}

# 删掉
curl -s -X DELETE "http://localhost:18090/api/v1/wiki/__测试" -H "Authorization: Bearer <你的token>"
```

**MCP**（页面改完立即生效，不用重启）：

```bash
# 改一条口径后，MCP 最多 60 秒刷新缓存
curl -s "http://localhost:18090/api/v1/wiki/by_metric?metric=P03"
```

### 4. 回滚

```bash
cd /data/mcp/wjt/本体语义层/_linux_deploy
# 代码回滚：从镜像里取旧版，或 git 恢复
# 页面消失最直接的办法：把路由和菜单那两行注释掉再 build
docker compose build backend frontend && docker compose up -d backend frontend
```

## 权限说明

写接口用 `require_user`（登录即可改口径）。如果要收紧到管理员：

```python
# src/backend/app/api/v1/wiki.py
from app.core.deps import require_admin   # 改成这个
_user: Any = Depends(require_admin)
```

前端不需要改（token 里的角色由后端判断）。

## 之后加口径

两种方式：
1. **页面**：`指标中心 → 口径知识库 → + 新建口径`
2. **文件**：往 `_linux_deploy/wiki/global/` 放一个 md

两种方式效果一样，MCP 60 秒内自动加载。
