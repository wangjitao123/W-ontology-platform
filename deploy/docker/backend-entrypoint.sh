#!/bin/sh
# 后端启动入口：负责「第一次启动时把种子库铺到数据卷」。
#
# 为什么需要这一步：
#   SQLite 元数据库（对象类型、约束、绑定、版本、指标定义审计）如果放在镜像里，
#   容器一重建就回滚到镜像状态，用户改的东西全丢。所以放 /data 命名卷，
#   镜像里只在 /opt/seed 留一份种子。
#
# 两种情况会用到种子：
#   1. 全新部署（卷是空的）
#   2. 显式设了 RESEED_DB=1（用于「我要回到出厂状态」）
set -eu

DB_PATH="${ONTOLOGY_DB_PATH:-/data/ontology.db}"
SEED_PATH="/opt/seed/ontology.db"

mkdir -p "$(dirname "$DB_PATH")"

if [ "${RESEED_DB:-0}" = "1" ] && [ -f "$SEED_PATH" ]; then
    echo "[entrypoint] RESEED_DB=1，用种子覆盖 $DB_PATH"
    cp -f "$SEED_PATH" "$DB_PATH"
elif [ ! -f "$DB_PATH" ]; then
    if [ -f "$SEED_PATH" ]; then
        echo "[entrypoint] 数据卷为空，铺种子库 → $DB_PATH"
        cp -f "$SEED_PATH" "$DB_PATH"
    else
        echo "[entrypoint] 警告：没有种子库，将启动一个空库（需要重新建模）"
    fi
else
    echo "[entrypoint] 复用已有数据库 $DB_PATH"
fi

# 种子库内容：14 个对象类型 / 92 属性 / 44 条口径约束 / 8 个指标绑定 / 3 条 Doris 连接。
# 连接凭据是空的（vault://REPLACE_ME），登录后到「数据接入」补密码即可。
# 对象实例（7.5 万条）不在种子里，部署后调一次 /studio/index/sync 从 Doris 重建。
echo "[entrypoint] 启动：$*"
exec "$@"
