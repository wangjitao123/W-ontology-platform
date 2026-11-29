#!/usr/bin/env bash
# 一键部署（需要目标机已装 Docker + compose 插件）
#
# 做六件事：
#   1. 检查环境（docker / compose / 磁盘 / 端口）
#   2. 交互式收集参数（数据库、MinIO、Doris、MOM MySQL、LLM）
#   3. 生成四份 .env
#   4. 构建镜像并启动（首次 20~40 分钟）
#   5. 等健康检查通过，重建对象索引
#   6. 跑 verify.sh 自检
#
# 不自动做的事（需要人工确认，脚本只打印提示）：
#   · 防火墙/安全组开放端口
#   · Doris / MOM MySQL 的只读账号授权
#   · HTTPS 证书
set -euo pipefail

cd "$(dirname "$0")/.."
PKG_ROOT="$(pwd)"

say()  { printf '\033[1;36m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

ask() { # ask <变量名> <提示> <默认值>
    local __var="$1" __prompt="$2" __default="${3:-}" __answer
    if [ -n "$__default" ]; then
        read -r -p "  $__prompt [$__default]: " __answer || true
        __answer="${__answer:-$__default}"
    else
        while :; do
            read -r -p "  $__prompt: " __answer || true
            [ -n "$__answer" ] && break
            echo "  这一项必填"
        done
    fi
    printf -v "$__var" '%s' "$__answer"
}
askpass() { # askpass <变量名> <提示>
    local __var="$1" __prompt="$2" __answer
    while :; do
        read -r -s -p "  $__prompt: " __answer || true; echo
        [ -n "$__answer" ] && break
        echo "  这一项必填"
    done
    printf -v "$__var" '%s' "$__answer"
}

random_hex() { openssl rand -hex 32 2>/dev/null || head -c32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# ── 1. 环境检查 ──────────────────────────────────────────
say "[1/6] 环境检查"
command -v docker >/dev/null 2>&1 || die "没装 docker。Ubuntu: apt install docker.io docker-compose-v2"
docker info >/dev/null 2>&1 || die "docker 守护进程没跑，或当前用户不在 docker 组（sudo usermod -aG docker \$USER 后重登）"
ok "docker $(docker --version | awk '{print $3}' | tr -d ,)"

if docker compose version >/dev/null 2>&1; then DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then DC="docker-compose"
else die "没有 compose。装 docker-compose-plugin"; fi
ok "compose 可用（$DC）"

# 镜像更多了：pgvector + redis + minio + mc + node构建 + python构建 + auto-ontology
avail_gb=$(df -BG "$PKG_ROOT" | awk 'NR==2{gsub(/G/,"",$4); print $4}')
[ "${avail_gb:-0}" -ge 12 ] || warn "可用磁盘 ${avail_gb}G，建议 ≥12G（镜像 + 构建缓存）"
command -v curl >/dev/null 2>&1 || die "需要 curl（verify.sh 用它做健康检查）"

# ── 端口预检 ────────────────────────────────────────────
# 目标是台跑着几十个容器的机器，端口冲突很常见。
# 必须**在建 30 分钟镜像之前**挡住，否则等到 up 阶段才报 "address already in use"。
_port_busy() {
    # 在子 shell 里打开一个 TCP 连接试端口；连上=被占用
    ( exec 3<>"/dev/tcp/127.0.0.1/$1" ) 2>/dev/null
}
[ -f .env ] && { set -a; . ./.env; set +a; }
PORT_PLAN="WEB_PORT:${WEB_PORT:-8090}:前端
BACKEND_PORT:${BACKEND_PORT:-8001}:后端 API
CUBE_PORT:${CUBE_PORT:-4000}:Cube 指标层
POSTGRES_PORT:${POSTGRES_PORT:-15432}:Postgres(宿主侧)
MINIO_PORT:${MINIO_PORT:-19000}:MinIO(宿主侧)
MINIO_CONSOLE_PORT:${MINIO_CONSOLE_PORT:-19001}:MinIO 控制台
(固定):3001:Auto-Ontology
(固定):3002:摄取服务"
echo "  端口占用检查（查本机回环，绑 0.0.0.0 的也能查出）："
_pc=0
while IFS=: read -r _key _port _label; do
    [ -z "$_port" ] && continue
    if _port_busy "$_port"; then
        warn "$_port / $_label 已被占用 → 改 .env 里的 $_key"
        _pc=$((_pc + 1))
    else
        ok "$_port / $_label"
    fi
done <<EOF
$PORT_PLAN
EOF
[ "$_pc" -eq 0 ] || die "有 $_pc 个端口被占用，先改 .env 再装（改完重跑本脚本）"

# ── 2. 收集参数 ──────────────────────────────────────────
say "[2/6] 配置"
if [ -f .env ]; then
    ok "配置已预置（四份 .env 都在），跳过问答直接构建"
    ok "  · 数据库 / MinIO / 端口  ← .env"
    ok "  · chat 模型 + Cube 密钥   ← src/backend/.env"
    ok "  · Doris + MOM 双数据源    ← src/cube-unified/cube/.env"
    ok "  · embedding + target_db   ← src/auto-ontology/.env"
    set -a; . ./.env; set +a
    POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-}"
    MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-}"
    CUBE_SECRET="${CUBE_SECRET:-}"
else
    echo "  ── 关系库（元枢 + Auto-Ontology 共用同一个 Postgres）"
    ask POSTGRES_USER "Postgres 用户" "postgres"
    ask POSTGRES_PASSWORD "Postgres 密码（回车自动生成）" "$(random_hex | cut -c1-24)"
    ask POSTGRES_DB "Auto-Ontology 库名" "auto_ontology"
    ask ONTOLOGY_DB_NAME "元枢对象库名" "ontology_objects"

    echo ""
    echo "  ── 对象存储 MinIO（AI 文档构建 / 知识库用）"
    ask MINIO_ROOT_USER "MinIO 账号" "ontology"
    ask MINIO_ROOT_PASSWORD "MinIO 密码（至少 8 位，回车自动生成）" "$(random_hex | cut -c1-20)"
    ask MINIO_BUCKET "MinIO 桶名" "ontology-docs"

    echo ""
    ask WEB_PORT "前端对外端口" "8080"

    echo ""
    echo "  ── Doris 数据源（销售/应收/财务/资金/库存/OTD/WMS 共 27 个 cube）"
    ask DORIS_HOST "Doris 主机" ""
    ask DORIS_PORT "Doris 端口" "9030"
    ask DORIS_USER "Doris 只读用户" ""
    askpass DORIS_PASS "Doris 密码"

    echo ""
    echo "  ── 整车 MOM MySQL 数据源（生产只读从库，9 个 cube）"
    ask MOM_HOST "MOM MySQL 主机" ""
    ask MOM_PORT "MOM MySQL 端口" "3306"
    ask MOM_NAME "MOM 库名" "deepway-mom"
    ask MOM_USER "MOM 只读用户" ""
    askpass MOM_PASS "MOM 密码"

    echo ""
    echo "  ── Auto-Ontology 查哪个库（临时分析用，即 target_db）"
    echo "     它必须先把库的 schema 摄取进去才能自己写 SQL；不填则临时分析是个空引擎"
    echo "     格式：mysql://用户:密码@主机:9030/dwh_dwd"
    echo "     ⚠️ 密码里的 % # @ 等字符要 URL 编码。可用下面命令生成（把 PASSWORD 换成真密码）："
    echo "        python3 -c \"import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))\" 'PASSWORD'"
    ask AO_DSN "Auto-Ontology 目标库连接串（可直接回车跳过，装完在 Auto-Ontology UI 里加）" ""

    echo ""
    echo "  ── LLM（chat 模型：问数意图路由 / 临时分析写 SQL / AI 建模 / 文档构建）"
    echo "     已验证可用：内网 AI 网关 http://10.51.13.7:8000/v1 ，模型 /models/GLM-5.3-Flash"
    echo "     ⚠️ 模型名要原样填（含 /models/ 前缀）；key 是按模型授权的，先确认有该模型权限"
    echo "     ⚠️ 推理型模型思考很吃 token，平台已把 max_tokens 调到 2000，见 docs/model-services.md"
    ask LLM_BASE_URL "LLM Base URL（OpenAI 兼容）" ""
    ask LLM_MODEL "聊天模型名" ""
    askpass LLM_API_KEY "LLM API Key"
    echo ""
    echo "  ── Embedding 模型（Auto-Ontology 的语义检索必需；chat 模型替代不了它）"
    echo "     已验证可用的配置：vLLM + bge-m3 → http://<vllm-host>:8251/v1，模型名 embed，1024 维"
    echo "     ⚠️ 维度必须填对：填错的话向量列宽与模型输出不符，每条向量写入都会失败"
    ask EMBED_BASE_URL "Embedding Base URL（OpenAI 兼容，形如 http://host:8251/v1）" ""
    ask EMBED_MODEL "Embedding 模型名（vLLM 的 --served-model-name）" "embed"
    ask EMBED_DIMENSION "向量维度（bge-m3=1024 / nemotron=2048）" "1024"
    askpass EMBED_API_KEY "Embedding API Key"

    CUBE_SECRET="$(random_hex)"

    cat > .env <<EOF
POSTGRES_USER=${POSTGRES_USER}
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
POSTGRES_DB=${POSTGRES_DB}
ONTOLOGY_DB_NAME=${ONTOLOGY_DB_NAME}
POSTGRES_PORT=5432
POSTGRES_BIND=127.0.0.1
MINIO_ROOT_USER=${MINIO_ROOT_USER}
MINIO_ROOT_PASSWORD=${MINIO_ROOT_PASSWORD}
MINIO_BUCKET=${MINIO_BUCKET}
MINIO_PORT=9000
MINIO_BIND=127.0.0.1
MINIO_CONSOLE_PORT=9001
MINIO_CONSOLE_BIND=127.0.0.1
WEB_PORT=${WEB_PORT}
BACKEND_PORT=8001
BACKEND_BIND=127.0.0.1
CUBE_PORT=4000
CUBE_BIND=127.0.0.1
ADHOC_BIND=127.0.0.1
ADHOC_INGEST_BIND=127.0.0.1
ADHOC_WEB_PORT=3000
PYTHON_API_URL=http://auto-ontology:3001
EOF
    chmod 600 .env
    ok "写入 .env"

    mkdir -p src/backend src/auto-ontology src/cube-unified/cube

    # 后端（embedding 不在这里配——归 Auto-Ontology 管，见下面的 src/auto-ontology/.env）
    sed -e "s|^SECRET_KEY=.*|SECRET_KEY=$(random_hex)|" \
        -e "s|^LLM_BASE_URL=.*|LLM_BASE_URL=${LLM_BASE_URL}|" \
        -e "s|^LLM_API_KEY=.*|LLM_API_KEY=${LLM_API_KEY}|" \
        -e "s|^LLM_MODEL=.*|LLM_MODEL=${LLM_MODEL}|" \
        -e "s|^CUBE_API_SECRET=.*|CUBE_API_SECRET=${CUBE_SECRET}|" \
        templates/backend.env.template > src/backend/.env
    chmod 600 src/backend/.env
    ok "写入 src/backend/.env"

    # Cube（双数据源）
    sed -e "s|^CUBEJS_DB_HOST=.*|CUBEJS_DB_HOST=${DORIS_HOST}|" \
        -e "s|^CUBEJS_DB_PORT=.*|CUBEJS_DB_PORT=${DORIS_PORT}|" \
        -e "s|^CUBEJS_DB_USER=.*|CUBEJS_DB_USER=${DORIS_USER}|" \
        -e "s|^CUBEJS_DB_PASS=.*|CUBEJS_DB_PASS=${DORIS_PASS}|" \
        -e "s|^MOM_DB_HOST=.*|MOM_DB_HOST=${MOM_HOST}|" \
        -e "s|^MOM_DB_PORT=.*|MOM_DB_PORT=${MOM_PORT}|" \
        -e "s|^MOM_DB_NAME=.*|MOM_DB_NAME=${MOM_NAME}|" \
        -e "s|^MOM_DB_USER=.*|MOM_DB_USER=${MOM_USER}|" \
        -e "s|^MOM_DB_PASS=.*|MOM_DB_PASS=\"${MOM_PASS}\"|" \
        -e "s|^CUBEJS_API_SECRET=.*|CUBEJS_API_SECRET=${CUBE_SECRET}|" \
        src/cube-unified/cube/.env.example > src/cube-unified/cube/.env
    chmod 600 src/cube-unified/cube/.env
    ok "写入 src/cube-unified/cube/.env（Doris + MOM 双数据源）"

    # Auto-Ontology：用它自己的 example 打补丁
    cp src/auto-ontology/.env.example src/auto-ontology/.env
    PGPW="$POSTGRES_PASSWORD" AO_DB="$POSTGRES_DB" PGUSER="$POSTGRES_USER" \
    DBASE="$LLM_BASE_URL" DKEY="$LLM_API_KEY" DMODEL="$LLM_MODEL" \
    EBASE="$EMBED_BASE_URL" EKEY="$EMBED_API_KEY" EMODEL="$EMBED_MODEL" EDIM="$EMBED_DIMENSION" \
    AODSN="$AO_DSN" WEBP="$WEB_PORT" \
    python3 - <<'PY' || warn "python3 不可用，请手工编辑 src/auto-ontology/.env"
import os, re, pathlib
p = pathlib.Path("src/auto-ontology/.env")
t = p.read_text(encoding="utf-8")
def put(text, k, v):
    line = f"{k}={v}"
    if re.search(rf"^{k}=.*$", text, re.M):
        return re.sub(rf"^{k}=.*$", line, text, count=1, flags=re.M)
    return text + ("\n" if not text.endswith("\n") else "") + line + "\n"
env = os.environ
for k, v in {
    "POSTGRES_HOST": "postgres", "POSTGRES_PORT": "5432",
    "POSTGRES_USER": env["PGUSER"], "POSTGRES_PASSWORD": env["PGPW"],
    "POSTGRES_DATABASE": env["AO_DB"],
    "APP_URL": f"http://localhost:{env['WEBP']}",
    "DEFAULT_MODELS_ENDPOINT": env["DBASE"],
    "DEFAULT_MODELS_API_KEY": env["DKEY"],
    "DEFAULT_MODELS_MODEL": env["DMODEL"],
    "EMBED_ENDPOINT": env["EBASE"],
    "EMBED_API_KEY": env["EKEY"],
    "EMBED_MODEL": env["EMODEL"],
    # 向量维度：上游默认 2048（NVIDIA nemotron）。bge-m3 是 1024，必须显式写。
    # 上游 Dockerfile 会跑 patches/apply_local_patches.py 把 vector_size 改成读这里 ——
    # 不填就会用 2048，导致每条向量写入都失败（inline embed failed）。
    "EMBED_DIMENSION": env["EDIM"],
    # 临时分析要查的库。格式：mysql://user:pass@host:port/db，多库用逗号分隔。
    # 没有这一行的话 Auto-Ontology 起来了也不知道去查哪个库（/api/connections 为空）。
    "CONNECTION_STRINGS": env["AODSN"],
}.items():
    t = put(t, k, v)
p.write_text(t, encoding="utf-8")
print("  已写入 auto-ontology：PG / LLM / Embedding(含维度) / CONNECTION_STRINGS")
PY
    chmod 600 src/auto-ontology/.env
    ok "写入 src/auto-ontology/.env"
fi

# tar 从 Windows 打包会丢执行位，补回来
chmod +x db/init/01-init.sh docker/backend-entrypoint.sh 2>/dev/null || true

# 四份 .env 里有真实凭据，权限收紧（Windows 打包带不过来）
for f in .env src/backend/.env src/cube-unified/cube/.env src/auto-ontology/.env; do
    [ -f "$f" ] && chmod 600 "$f" 2>/dev/null || true
done

# ── 3. 构建 ──────────────────────────────────────────────
say "[3/6] 构建镜像（首次 20~40 分钟：pip 装 78 个包 + npm + Auto-Ontology）"
$DC build

# ── 4. 启动 ──────────────────────────────────────────────
say "[4/6] 启动"
$DC up -d
echo "  等待服务起来（最多 8 分钟）..."
wait_url() {
    local url="$1" label="$2" n=0
    until curl -fsS --max-time 5 "$url" >/dev/null 2>&1; do
        n=$((n+1)); [ "$n" -ge 96 ] && { warn "$label 480 秒未就绪"; return 1; }
        sleep 5
    done
    ok "$label 就绪"
}
wait_url "http://127.0.0.1:${WEB_PORT:-8080}/healthz" "前端" || true
wait_url "http://127.0.0.1:${BACKEND_PORT:-8001}/api/health" "后端" || true
wait_url "http://127.0.0.1:${CUBE_PORT:-4000}/readyz" "Cube" || true
wait_url "http://127.0.0.1:3001/health/live" "Auto-Ontology" || true
$DC ps

# ── 5. 重建对象索引 + 触发引擎 schema 摄取 ──────────────
say "[5/6] 初始化数据"
echo "  · 元枢对象索引（对象实例从 Doris 抽到 Postgres，约 20 秒）"
if curl -fsS --max-time 300 -X POST "http://127.0.0.1:${BACKEND_PORT:-8001}/api/v1/studio/index/sync" \
        -o /tmp/index-sync.out 2>/dev/null; then
    ok "索引重建完成：$(head -c 200 /tmp/index-sync.out)"
else
    warn "索引重建失败，登录后在「资产目录」点「重建对象索引」，或手工执行："
    warn "  curl -X POST http://127.0.0.1:${BACKEND_PORT:-8001}/api/v1/studio/index/sync"
fi

echo "  · Auto-Ontology 的 schema 摄取（临时分析要靠它才知道有哪些表）"
conns=$(curl -s --max-time 30 "http://127.0.0.1:3001/api/connections" 2>/dev/null || true)
case "$conns" in
    ""|"[]")
        warn "Auto-Ontology 没有注册任何库 —— 检查 src/auto-ontology/.env 的 CONNECTION_STRINGS"
        ;;
    *)
        ok "已注册库：$(echo "$conns" | head -c 240)"
        if curl -fsS --max-time 60 -X POST \
               "http://127.0.0.1:3001/api/semantic-compilation/trigger" -o /tmp/ao-trigger.out 2>/dev/null; then
            ok "摄取任务已提交：$(head -c 120 /tmp/ao-trigger.out)"
            echo "    大库摄取需要几分钟，可在 Auto-Ontology UI 看进度；verify.sh 会检查结果"
        else
            warn "摄取任务提交失败 —— 在 Auto-Ontology UI 里点 Compile 手工触发"
        fi
        ;;
esac

# ── 6. 自检 ──────────────────────────────────────────────
say "[6/6] 自检"
bash scripts/verify.sh || true

cat <<EOF

================ 部署完成 ================
  访问： http://<本机IP>:${WEB_PORT:-8080}
  登录： admin / bonc     ← 首次登录后请立刻改密码

  MinIO 控制台： http://127.0.0.1:${MINIO_CONSOLE_PORT:-9001}   （SSH 隧道访问）

  管理命令：
    $DC ps                 查看状态
    $DC logs -f backend    后端日志
    $DC logs -f cube       指标层日志
    $DC logs -f auto-ontology   临时分析引擎日志
    $DC down               停止（保留数据卷）
    $DC down -v            停止并删除数据（⚠️ 会丢对象索引和平台数据）

  还需要人工做的三件事：
    1. 登录后在「数据接入」补 3 条 Doris 连接的密码（种子库里凭据是空的）
    2. 防火墙/安全组只放行 ${WEB_PORT:-8080}，其余端口保持本机绑定
    3. 上 HTTPS（前置 nginx/caddy 或负载均衡）
==========================================
EOF
