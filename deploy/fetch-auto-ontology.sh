#!/usr/bin/env bash
# 准备 Auto-Ontology 源码树（离线可用），供 build-package.sh 一并打包
#
# 两种模式，自动选择：
#   ① 离线（默认）  从本仓库 deploy/auto-ontology/upstream/ 复制 —— 不联网
#   ② 联网回退      仓库里的 upstream/ 不存在时，才去 GitHub 按固定 commit 拉
#
# 复制后再覆盖本地改动（deploy/auto-ontology/ 下的 Dockerfile / patches / .env）。
#
# 用法：
#   bash deploy/prepare-auto-ontology.sh                    # 落到 ../auto-ontology
#   DEST=/opt/auto-ontology bash deploy/prepare-auto-ontology.sh
#
# 之后：
#   AUTO_ONTOLOGY_DIR=/opt/auto-ontology bash deploy/build-package.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OVERLAY="$REPO_ROOT/deploy/auto-ontology"
VENDORED="$OVERLAY/upstream"
UPSTREAM_URL="https://github.com/NVIDIA/auto-ontology.git"
UPSTREAM_COMMIT="c4495670947eb7b4616f0dd9900e5ced2a48ca1e"   # v1.2.0
DEST="${DEST:-$REPO_ROOT/../auto-ontology}"

log() { printf '  %s\n' "$*"; }

if [ -d "$VENDORED" ] && [ -f "$VENDORED/pyproject.toml" ]; then
  # ── ① 离线模式 ──────────────────────────────────────────
  log "离线模式：从仓库内 vendored 源码复制"
  log "  源: $VENDORED"
  log "  目标: $DEST"
  if [ -e "$DEST" ] && [ -n "$(ls -A "$DEST" 2>/dev/null)" ]; then
    log "目标已存在且非空，拒绝覆盖。先移走或换 DEST。"
    exit 1
  fi
  mkdir -p "$DEST"
  # -a 保留权限；排除运行产物
  rsync -a \
    --exclude='.git' --exclude='node_modules' --exclude='.venv' \
    --exclude='__pycache__' --exclude='.next' \
    "$VENDORED/" "$DEST/"
  log "已复制 $(find "$DEST" -type f | wc -l) 个文件"
else
  # ── ② 联网回退 ──────────────────────────────────────────
  log "仓库内无 vendored 源码，回退到 GitHub（需要能访问 github.com）"
  log "  上游: $UPSTREAM_URL"
  log "  commit: ${UPSTREAM_COMMIT:0:12}"
  if [ -d "$DEST/.git" ]; then
    git -C "$DEST" fetch --quiet origin "$UPSTREAM_COMMIT" || git -C "$DEST" fetch --quiet origin
    git -C "$DEST" checkout --quiet "$UPSTREAM_COMMIT"
  else
    mkdir -p "$(dirname "$DEST")"
    git clone --quiet "$UPSTREAM_URL" "$DEST"
    git -C "$DEST" checkout --quiet "$UPSTREAM_COMMIT"
  fi
  rm -rf "$DEST/.git"
fi

# ── 覆盖本地改动 ───────────────────────────────────────────
install -m 0644 "$OVERLAY/Dockerfile" "$DEST/Dockerfile"
mkdir -p "$DEST/patches"
cp -f "$OVERLAY/patches/"* "$DEST/patches/"
if [ -f "$OVERLAY/.env" ]; then install -m 0600 "$OVERLAY/.env" "$DEST/.env"; fi

log "已覆盖: Dockerfile / patches/ / .env"
log "依赖已 vendored（pyproject 用 path 依赖），构建期不需要访问 GitHub"
log ""
log "下一步："
log "  AUTO_ONTOLOGY_DIR=$DEST bash deploy/build-package.sh"
