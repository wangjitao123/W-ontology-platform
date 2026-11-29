#!/usr/bin/env bash
# 还原 Auto-Ontology（临时分析引擎）源码到本地，供 build-package.sh 一并打包
#
# 为什么需要这个脚本：
#   Auto-Ontology 是 NVIDIA 的开源项目（Apache-2.0），不是我们自己的代码。
#   仓库里只放"叠加在上游之上的本地改动"（deploy/auto-ontology/）：
#     · Dockerfile     加了 patches/ 的 COPY + 构建期打补丁（147 → 159 行）
#     · patches/       DeepSeek / bge-m3 兼容补丁（否则接内网模型会直接不可用）
#     · .env           预置的 Postgres / embedding / CONNECTION_STRINGS 配置
#   上游源码用这个脚本按固定 commit 拉取，保证可复现。
#
# 用法：
#   bash deploy/fetch-auto-ontology.sh                 # 拉到 ../auto-ontology
#   DEST=/opt/auto-ontology bash deploy/fetch-auto-ontology.sh
#
# 之后：
#   AUTO_ONTOLOGY_DIR=/opt/auto-ontology bash deploy/build-package.sh
#
# 注意：
#   · 需要能访问 github.com（git 协议）。目标机不通时，在能联网的机器上执行本脚本后
#     把整个目录拷过去，或按 docs/部署实施记录.md §7.1 的三条路径之一处理。
#   · 上游 commit 写死在此处；升级时改 UPSTREAM_COMMIT 并重新验证 patches/apply_local_patches.py。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UPSTREAM_URL="https://github.com/NVIDIA/auto-ontology.git"
UPSTREAM_COMMIT="c4495670947eb7b4616f0dd9900e5ced2a48ca1e"   # v1.2.0
DEST="${DEST:-$REPO_ROOT/../auto-ontology}"
OVERLAY="$REPO_ROOT/deploy/auto-ontology"

log() { printf '  %s\n' "$*"; }

log "上游:   $UPSTREAM_URL"
log "commit: ${UPSTREAM_COMMIT:0:12}"
log "目标:   $DEST"

if [ -d "$DEST/.git" ]; then
  log "目录已存在，切换 commit"
  git -C "$DEST" fetch --quiet origin "$UPSTREAM_COMMIT" || git -C "$DEST" fetch --quiet origin
  git -C "$DEST" checkout --quiet "$UPSTREAM_COMMIT"
else
  mkdir -p "$(dirname "$DEST")"
  git clone --quiet "$UPSTREAM_URL" "$DEST"
  git -C "$DEST" checkout --quiet "$UPSTREAM_COMMIT"
fi

# ── 覆盖上本地改动 ─────────────────────────────────────────
install -m 0644 "$OVERLAY/Dockerfile" "$DEST/Dockerfile"
mkdir -p "$DEST/patches"
cp -f "$OVERLAY/patches/"* "$DEST/patches/"
[ -f "$OVERLAY/.env" ] && install -m 0600 "$OVERLAY/.env" "$DEST/.env"

log "已覆盖: Dockerfile / patches/ / .env"
log "完成。下一步："
log "  AUTO_ONTOLOGY_DIR=$DEST bash deploy/build-package.sh"
