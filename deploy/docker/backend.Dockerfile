# 元枢后端（FastAPI）
#
# 构建上下文是**部署包根目录**（compose 里 context: .），
# 因为要同时拷 src/backend 和 db/seed/ontology.db。
#
# 两个注意点：
#   1. 依赖用 requirements-deploy.txt（78 个包，从开发机 pip freeze 生成）。
#      仓库原来的 requirements.txt 缺 fitz/pymssql/pymysql/pyyaml/python-pptx/
#      oracledb/paramiko，照着装会在导入时报 ModuleNotFoundError。
#   2. SQLite 元数据库放 /data 卷，镜像里只在 /opt/seed 存一份种子。
#      容器重建不回滚数据；想回出厂状态用 RESEED_DB=1。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# build-essential/libpq-dev：给没有 manylinux wheel 的包兜底编译
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libpq-dev curl tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY src/requirements-deploy.txt /tmp/requirements-deploy.txt
RUN pip install --upgrade pip && pip install -r /tmp/requirements-deploy.txt

COPY src/backend/ /app/
COPY db/seed/ontology.db /opt/seed/ontology.db
COPY docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint.sh
RUN chmod +x /usr/local/bin/backend-entrypoint.sh

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8001/api/health || exit 1

ENTRYPOINT ["/usr/local/bin/backend-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
