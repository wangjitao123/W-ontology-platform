#!/usr/bin/env bash
# 备份：平台元数据 + 对象库 + Cube 模型 + MinIO 文件 + 配置
#
# 四样东西要分别备，理由：
#   backend 的 SQLite（ontology.db）  对象类型、属性、44 条约束、证据、绑定、指标口径审计
#   Postgres 的 ontology_objects      7.5 万条对象实例 + 5.6 万条连线（可从 Doris 重建，但要 20 秒 × 全量抽取）
#   cube model 的 *.yml               指标口径（唯一真相，丢了最难恢复）
#   minio 桶                          文档构建/知识库的文件实体
#
# 用法：
#   bash scripts/backup.sh                  # 备份到 ./backups/<时间戳>/
#   bash scripts/backup.sh /mnt/nfs/bak     # 备份到指定目录
set -euo pipefail

cd "$(dirname "$0")/.."
OUT="${1:-./backups/$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$OUT"

[ -f .env ] && set -a && . ./.env && set +a

DC="docker compose"
docker compose version >/dev/null 2>&1 || DC="docker-compose"

echo "备份到 $OUT"

echo -n "  1/6 ontology.db (SQLite 元数据) ... "
$DC cp backend:/data/ontology.db "$OUT/ontology.db" 2>/dev/null && echo ok || echo "失败"

echo -n "  2/6 ontology_objects (Postgres dump) ... "
$DC exec -T postgres pg_dump -U "${POSTGRES_USER:-postgres}" -d "${ONTOLOGY_DB_NAME:-ontology_objects}" \
    --no-owner --no-acl > "$OUT/ontology_objects.sql" 2>/dev/null && echo ok || echo 失败

echo -n "  3/6 全实例 dump ... "
$DC exec -T postgres pg_dumpall -U "${POSTGRES_USER:-postgres}" \
    > "$OUT/all_databases.sql" 2>/dev/null && echo ok || echo 失败

echo -n "  4/6 cube model (指标口径真相) ... "
tar czf "$OUT/cube-model.tar.gz" -C src/cube-unified/cube model && echo ok || echo 失败

echo -n "  5/6 MinIO 桶 ${MINIO_BUCKET:-ontology-docs} ... "
if $DC run --rm --entrypoint sh minio-init -c \
     "mc alias set local http://minio:9000 '${MINIO_ROOT_USER}' '${MINIO_ROOT_PASSWORD}' >/dev/null 2>&1 && \
      mc mirror --quiet local/${MINIO_BUCKET:-ontology-docs} /tmp/m && \
      tar czf - -C /tmp m" > "$OUT/minio-bucket.tar.gz" 2>/dev/null; then echo ok; else echo "跳过（桶为空或 MinIO 未运行）"; fi

echo -n "  6/6 env 配置（含密钥）... "
tar czf "$OUT/env.tar.gz" .env src/backend/.env src/cube-unified/cube/.env src/auto-ontology/.env 2>/dev/null \
    && echo ok || echo 部分缺失

chmod -R go-rwx "$OUT"
echo ""
echo "完成：$OUT"
du -sh "$OUT" 2>/dev/null || true
echo ""
echo "⚠️  env.tar.gz 里有数据库 / LLM / MinIO 的密钥，单独保管，别和 SQL dump 放一起。"
echo "⚠️  对象索引（ontology_objects）也可以不备 —— 部署后用 /studio/index/sync 从 Doris 重建。"
