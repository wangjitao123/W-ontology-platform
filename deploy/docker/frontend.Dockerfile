# 前端（Vue 3 + Vite）→ nginx 静态托管
#
# ⚠️ 构建命令必须是 `npx vite build`，不能用 `npm run build`。
#    后者是 `vue-tsc -b && vite build`，而这个项目有 253 个历史遗留的
#    TypeScript 类型错误，vue-tsc 会直接失败。全项目一直用
#    `node_modules/.bin/vite build` 出包，这里保持一致。
FROM node:20-bookworm-slim AS build

WORKDIR /app

COPY src/frontend/package.json src/frontend/package-lock.json* /app/
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund

COPY src/frontend/ /app/

ENV NODE_OPTIONS=--max-old-space-size=4096
RUN npx vite build

FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1/healthz >/dev/null 2>&1 || exit 1

CMD ["nginx", "-g", "daemon off;"]
