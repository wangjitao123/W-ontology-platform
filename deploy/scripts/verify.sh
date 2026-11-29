#!/usr/bin/env bash
# 部署后自检：把每层都点一遍，出问题直接指到具体服务
#
# 只用 curl + docker，不依赖 python/node
set -uo pipefail

cd "$(dirname "$0")/.." 2>/dev/null || true

say()  { printf '\n\033[1;36m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$*"; FAIL=$((FAIL+1)); }
skip() { printf '  \033[33m-\033[0m %s\n' "$*"; }

FAIL=0
WEB_PORT=8080; BACKEND_PORT=8001; CUBE_PORT=4000
[ -f .env ] && set -a && . ./.env && set +a && \
  WEB_PORT="${WEB_PORT:-8080}" && BACKEND_PORT="${BACKEND_PORT:-8001}" && CUBE_PORT="${CUBE_PORT:-4000}"

hit() { # hit <url> <说明> [期望HTTP码]
    local url="$1" label="$2" want="${3:-200}" code
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$url" 2>/dev/null || echo 000)
    if [ "$code" = "$want" ]; then ok "$label  ($code)"; else bad "$label  期望 $want 实得 $code  → $url"; fi
}

say "1. 容器状态"
if command -v docker >/dev/null 2>&1; then
    docker compose ps 2>/dev/null || docker-compose ps 2>/dev/null || skip "compose 不可用"
else
    skip "没有 docker，跳过容器检查"
fi

say "2. 核心服务健康"
hit "http://127.0.0.1:${WEB_PORT}/healthz"          "前端 nginx"
hit "http://127.0.0.1:${BACKEND_PORT}/api/health"   "后端 FastAPI"
hit "http://127.0.0.1:${CUBE_PORT}/readyz"          "Cube 指标层"
hit "http://127.0.0.1:3001/health/live"             "Auto-Ontology（临时分析）"
hit "http://127.0.0.1:3002/health/live"             "Auto-Ontology ingestion"
if curl -fsS --max-time 5 "http://127.0.0.1:${MINIO_PORT:-19000}/minio/health/live" >/dev/null 2>&1; then
    ok "MinIO 对象存储"
else
    bad "MinIO 不通（http://127.0.0.1:${MINIO_PORT:-19000}/minio/health/live）"
fi

say "3. 指标层（读 Cube 目录）"
metrics=$(curl -s --max-time 40 "http://127.0.0.1:${BACKEND_PORT}/api/v1/metrics/health" 2>/dev/null || true)
if echo "$metrics" | grep -q '"ok":true'; then
    cubes=$(echo "$metrics" | grep -o '"cubeCount":[0-9]*' | cut -d: -f2)
    measures=$(echo "$metrics" | grep -o '"measureCount":[0-9]*' | cut -d: -f2)
    ok "cube=${cubes} 指标=${measures}"
    [ "${cubes:-0}" -ge 36 ] || bad "cube 数偏少（期望 ≥36：27 旧 + 9 MOM）"
    [ "${measures:-0}" -ge 174 ] || bad "指标数偏少（期望 ≥174）"
else
    bad "指标层不通：$metrics"
fi

say "4. 两个数据源各抽一个指标实跑"
# Doris（WMS 库存总量）
c1=$(curl -s --max-time 60 -X POST "http://127.0.0.1:${CUBE_PORT}/cubejs-api/v1/load" \
     -H 'Content-Type: application/json' -d '{"query":{"measures":["wms_stock.stock_total"]}}' 2>/dev/null || true)
if echo "$c1" | grep -q 'stock_total'; then
    ok "Doris 数据源：$(echo "$c1" | grep -o '"wms_stock.stock_total":"[^"]*"' | cut -d'"' -f4) 件"
else
    bad "Doris 数据源不通 —— 检查 cube 容器日志：docker compose logs cube | tail -50"
fi
# MOM MySQL（今日完工台数）
c2=$(curl -s --max-time 60 -X POST "http://127.0.0.1:${CUBE_PORT}/cubejs-api/v1/load" \
     -H 'Content-Type: application/json' \
     -d '{"query":{"measures":["mom_output.output_done"],"timeDimensions":[{"dimension":"mom_output.real_end_time","dateRange":"today"}]}}' 2>/dev/null || true)
if echo "$c2" | grep -q 'output_done'; then
    ok "MOM MySQL 数据源：今日完工 $(echo "$c2" | grep -o '"mom_output.output_done":"[^"]*"' | cut -d'"' -f4) 台"
else
    bad "MOM MySQL 数据源不通 —— 检查 cube 的 .env 里 MOM_DB_* 和网络"
fi

say "5. 对象层（读 Postgres）"
stats=$(curl -s --max-time 40 "http://127.0.0.1:${BACKEND_PORT}/api/v1/studio/index/stats" 2>/dev/null || true)
if echo "$stats" | grep -q 'totalRows'; then
    rows=$(echo "$stats" | grep -o '"totalRows":[0-9]*' | cut -d: -f2)
    if [ "${rows:-0}" -gt 0 ]; then ok "对象索引 ${rows} 条"
    else bad "对象索引为空 —— 执行：curl -X POST http://127.0.0.1:${BACKEND_PORT}/api/v1/studio/index/sync"; fi
else
    bad "对象层不通 —— Postgres 或 OBJECT_STORE_URL 有问题：$stats"
fi

say "6. 语义层"
sem=$(curl -s --max-time 40 "http://127.0.0.1:${BACKEND_PORT}/api/v1/semantics/overview" 2>/dev/null || true)
if echo "$sem" | grep -q 'constraints'; then
    total=$(echo "$sem" | grep -o '"total":[0-9]*' | head -1 | cut -d: -f2)
    ok "约束 ${total} 条（种子 44）"
else
    bad "语义层不通：$sem"
fi

say "7. 端到端问一句（走完整链路：前端反代 → 后端 → Cube → MOM）"
ask=$(curl -s --max-time 120 -X POST "http://127.0.0.1:${BACKEND_PORT}/api/v1/ask" \
      -H 'Content-Type: application/json' \
      -d '{"question":"今天总装车间做了多少台","stream":false}' 2>/dev/null || true)
if echo "$ask" | grep -q '"ok":true'; then
    ok "问数：$(echo "$ask" | grep -o '"answer":"[^"]*"' | head -1 | cut -c11-80)"
else
    bad "问数失败：$(echo "$ask" | head -c 200)"
fi

say "8. 临时分析引擎是否真的可查（库注册 + schema 摄取）"
conns=$(curl -s --max-time 30 "http://127.0.0.1:3001/api/connections" 2>/dev/null || true)
if [ -z "$conns" ] || [ "$conns" = "[]" ]; then
    bad "Auto-Ontology 没有注册任何库 → 检查 src/auto-ontology/.env 的 CONNECTION_STRINGS"
else
    ok "已注册库：$(echo "$conns" | head -c 200)"
fi
comp=$(curl -s --max-time 30 "http://127.0.0.1:3001/api/semantic-compilation/status" 2>/dev/null || true)
if [ -n "$comp" ]; then
    ok "编译状态：$(echo "$comp" | head -c 200)"
else
    bad "取不到 semantic-compilation 状态 —— 引擎没起或版本不同"
fi
ad=$(curl -s --max-time 180 -X POST "http://127.0.0.1:${BACKEND_PORT}/api/v1/ask" \
     -H 'Content-Type: application/json' \
     -d '{"question":"最近7天各车间的产能对比一下","stream":false}' 2>/dev/null || true)
if echo "$ad" | grep -q '"reason":"engine_unavailable"'; then
    bad "临时分析仍不可用（engine_unavailable）—— 看 docker compose logs auto-ontology"
elif echo "$ad" | grep -q '"route":"ad_hoc"'; then
    ok "临时分析路径已响应（route=ad_hoc）"
else
    ok "临时分析路径没有报不可用"
fi

say "9. 前端页面"
hit "http://127.0.0.1:${WEB_PORT}/" "首页"
page=$(curl -s --max-time 15 "http://127.0.0.1:${WEB_PORT}/" 2>/dev/null | head -c 2000 || true)
if echo "$page" | grep -qi '<div id="app"'; then ok "SPA 挂载点存在"; else bad "首页不像 SPA（构建产物有问题？）"; fi

say "10. 数据卷"
command -v docker >/dev/null 2>&1 && { docker volume ls 2>/dev/null | grep -E 'pgdata|ontology_data|redis_data|minio_data' || skip "没看到数据卷"; }

echo ""
if [ "$FAIL" -eq 0 ]; then
    printf '\033[32m全部通过\033[0m\n'; exit 0
else
    printf '\033[31m有 %d 项失败，见上面 ✗\033[0m\n' "$FAIL"; exit 1
fi
