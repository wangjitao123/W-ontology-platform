# Cube 语义层（指标层，双数据源：Doris + 整车 MOM MySQL）
#
# 模型目录：/cube/model（cube.js 里 schemaPath: 'model'）
# 部署时把宿主的 src/cube-unified/cube/model 绑定进来 —— 元枢后端的
# 「指标定义」会往 model/cubes/*.yml 写文件，写进镜像等于写在只读层。
FROM node:24-bookworm-slim

ENV NODE_ENV=production \
    TZ=Asia/Shanghai \
    NODE_OPTIONS=--max-old-space-size=1536

WORKDIR /cube

# 先只拷 package.json 装依赖，利用层缓存
COPY src/cube-unified/cube/package.json /cube/package.json
# 没有 package-lock.json（原项目用 junction 复用安装），所以用 npm install
RUN npm config set registry https://registry.npmmirror.com && `n    npm install --omit=dev --no-audit --no-fund

COPY src/cube-unified/cube/ /cube/

EXPOSE 4000

HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=20 \
    CMD node -e "require('http').get('http://127.0.0.1:4000/readyz',r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1))"

CMD ["node", "node_modules/@cubejs-backend/server/bin/server"]
