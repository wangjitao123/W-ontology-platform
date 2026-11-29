#!/bin/bash
# 元枢对象库初始化（在 postgres 容器首次启动时执行一次）
#
# 为什么用 .sh 而不是 .sql：需要按环境变量动态建库。
# docker-entrypoint-initdb.d 里的 .sql 是直接喂给 psql 的，
# psql 不会把容器环境变量自动变成 psql 变量，所以 :'ONTOLOGY_DB_NAME' 会报未定义。
#
# 背景：对象实例（object_index，约 7.5 万行）和对象连线（object_link）
# 存在 Postgres 里 —— 要按 props 的 JSONB 做检索，SQLite 撑不住。
# 表结构由后端自己建（object_store.py 里的 CREATE TABLE IF NOT EXISTS），
# 所以这里只负责：建库 + 装扩展。
#
# 注意：只在数据卷为空时跑一次。卷已存在时改这个文件不生效。
set -euo pipefail

ONTOLOGY_DB_NAME="${ONTOLOGY_DB_NAME:-ontology_objects}"

echo "[init] user=${POSTGRES_USER} default_db=${POSTGRES_DB} ontology_db=${ONTOLOGY_DB_NAME}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
DO \$\$
BEGIN
   IF NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '${ONTOLOGY_DB_NAME}') THEN
      EXECUTE format('CREATE DATABASE %I OWNER %I ENCODING ''UTF8''',
                     '${ONTOLOGY_DB_NAME}', current_user);
      RAISE NOTICE 'created database %', '${ONTOLOGY_DB_NAME}';
   ELSE
      RAISE NOTICE 'database % already exists', '${ONTOLOGY_DB_NAME}';
   END IF;
END
\$\$;
SQL

# pgvector：auto-ontology 的语义检索要用。
# 元枢库也顺手装上，将来加向量检索不用重建库。
# pg_trgm：PRD B05「先精确匹配编码，未命中转名称模糊匹配」会用到。
for db in "$POSTGRES_DB" "$ONTOLOGY_DB_NAME"; do
    echo "[init] extensions on $db"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" -c \
        "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
done

echo "[init] done"
