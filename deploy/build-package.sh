#!/usr/bin/env bash
# 从本仓库组装出可交付的 Linux 部署包
#
# 为什么需要这个脚本：deploy/ 里只放"脚本产不出来的东西"（Dockerfile、install.sh、
# compose 定义、种子库）。app 代码永远从仓库当前版本取，所以部署包不可能和代码漂移。
#
# 用法：
#   bash deploy/build-package.sh                    # 用仓库当前版本
#   AUTO_ONTOLOGY_DIR=/path/to/auto-ontology \
#     bash deploy/build-package.sh                  # 附带临时分析引擎
#   OUT=/tmp/mypkg.tar.gz bash deploy/build-package.sh
#
# 产物默认落在仓库根目录：ontology-deploy-YYYYMMDD-HHMM.tar.gz

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_DIR="$REPO_ROOT/deploy"
STAMP="$(date +%Y%m%d-%H%M)"
OUT="${OUT:-$REPO_ROOT/ontology-deploy-$STAMP.tar.gz}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

log() { printf '  %s\n' "$*"; }

log "仓库根目录: $REPO_ROOT"

# ── 目录骨架 ────────────────────────────────────────────────
mkdir -p "$WORK/ontology-deploy/src"
PKG="$WORK/ontology-deploy"

for d in db docker scripts templates systemd; do
  [ -d "$DEPLOY_DIR/$d" ] && cp -r "$DEPLOY_DIR/$d" "$PKG/$d"
done
for f in docker-compose.yml .env .env.example MANIFEST.txt README.md; do
  [ -f "$DEPLOY_DIR/$f" ] && cp "$DEPLOY_DIR/$f" "$PKG/$f"
done

# ── app 代码：永远取仓库当前版本 ─────────────────────────────
copy_tree() {  # copy_tree <源目录> <包内相对路径>
  local src="$1" rel="$2"
  if [ ! -d "$src" ]; then log "跳过（不存在）: $src"; return 0; fi
  mkdir -p "$PKG/src/$rel"
  rsync -a --delete \
    --exclude='node_modules' --exclude='.venv' --exclude='venv' \
    --exclude='__pycache__' --exclude='.cubestore' --exclude='dist' \
    --exclude='*.db' --exclude='*.log' --exclude='.pytest_cache' \
    "$src/" "$PKG/src/$rel/"
  log "打包 src/$rel"
}

copy_tree "$REPO_ROOT/backend"        backend
copy_tree "$REPO_ROOT/frontend"       frontend
copy_tree "$REPO_ROOT/cube-unified"   cube-unified
copy_tree "$REPO_ROOT/docs"           docs
copy_tree "$REPO_ROOT/scripts"        scripts

# 种子库单独放（上面排除了 *.db）
mkdir -p "$PKG/db/seed"
[ -f "$REPO_ROOT/backend/ontology.db" ] && cp "$REPO_ROOT/backend/ontology.db" "$PKG/db/seed/ontology.db"

# ── 可选：临时分析引擎（第三方，按需并入）───────────────────
if [ -n "${AUTO_ONTOLOGY_DIR:-}" ] && [ -d "${AUTO_ONTOLOGY_DIR}" ]; then
  log "并入 Auto-Ontology: $AUTO_ONTOLOGY_DIR"
  mkdir -p "$PKG/src/auto-ontology"
  rsync -a --delete \
    --exclude='node_modules' --exclude='.venv' --exclude='__pycache__' \
    --exclude='.git' --exclude='.next' \
    "$AUTO_ONTOLOGY_DIR/" "$PKG/src/auto-ontology/"
else
  log "未提供 AUTO_ONTOLOGY_DIR —— 部署包不含临时分析引擎（_all 服务会拉不到镜像）"
  log "  需要在目标机：docker compose -f docker-compose.yml up -d --scale auto-ontology=0"
  # 让 compose 能启动：写一个 skip 标记，install.sh 会读取
  : > "$PKG/.no-adhoc"
fi

# ── 权限与校验 ──────────────────────────────────────────────
chmod +x "$PKG/scripts/"*.sh 2>/dev/null || true
[ -f "$PKG/backend-entrypoint.sh" ] && chmod +x "$PKG/backend-entrypoint.sh" || true
find "$PKG/docker" -name '*.sh' -exec chmod +x {} \; 2>/dev/null || true

( cd "$WORK" && find ontology-deploy -type f -print0 | sort -z | xargs -0 sha256sum > ontology-deploy/MANIFEST.sha256 )

# ── 打包 ────────────────────────────────────────────────────
( cd "$WORK" && tar czf "$OUT" ontology-deploy )

log "完成: $OUT"
log "大小: $(du -h "$OUT" | cut -f1)"
log "文件数: $(tar tzf "$OUT" | wc -l)"
