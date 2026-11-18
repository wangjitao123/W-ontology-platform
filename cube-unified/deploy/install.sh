#!/usr/bin/env bash
# ============================================================
# BI 看板问数 —— 统一 Linux 部署
# 1 个统一 Cube（:4000，五套模型共存） + 5 个 MCP
#
# 用法：
#   tar xzf bi-qa-unified-<日期>.tar.gz
#   cd bi-qa
#   sudo bash deploy/install.sh
#
# 装的服务（6 个）：
#   bi-qa-cube              统一 Cube 语义层      :4000 （内部，不对外）
#   bi-qa-sales-mcp         销售 MCP              :8504 （Dify）
#   bi-qa-inventory-mcp     库存 MCP              :8506 （Dify）
#   bi-qa-finance-mcp       财务 MCP              :8502 （Dify）
#   bi-qa-ar-mcp            应收 MCP              :8508 （Dify）
#   bi-qa-fund-mcp          资金 MCP              :8510 （Dify）
#
# 幂等：重复运行安全；不会覆盖已有的 .env / cube/.env
# ============================================================

set -euo pipefail

APP_NAME="bi-qa"
APP_USER="biqa"
INSTALL_DIR="/opt/${APP_NAME}"
CUBE_SVC="bi-qa-cube"
MCP_SVCS=("bi-qa-sales-mcp" "bi-qa-inventory-mcp" "bi-qa-finance-mcp" "bi-qa-ar-mcp" "bi-qa-fund-mcp")
CUBE_PORT=4000
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

[[ $EUID -ne 0 ]] && { error "请用 root 运行：sudo bash deploy/install.sh"; exit 1; }

# ---------- 1. Python ----------
info "检查 Python 版本（需要 3.10+）..."
PYTHON_BIN=""
for candidate in python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" &>/dev/null; then
        ver=$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || continue
        major=${ver%%.*}; minor=${ver##*.}
        if [[ "$major" -eq 3 && "$minor" -ge 10 ]]; then
            PYTHON_BIN="$candidate"; info "找到 $candidate (Python $ver)"; break
        fi
    fi
done
[[ -z "$PYTHON_BIN" ]] && { error "未找到 Python 3.10+"; exit 1; }
"$PYTHON_BIN" -c 'import venv' &>/dev/null || { error "缺少 venv 模块（apt install -y python3-venv）"; exit 1; }

# ---------- 2. Node.js ----------
info "检查 Node.js 版本（需要 18+）..."
NODE_BIN=""
if command -v node &>/dev/null; then
    ver=$(node -v | sed 's/^v//')
    major=${ver%%.*}
    if [[ "$major" -ge 18 ]]; then
        NODE_BIN="$(command -v node)"; info "找到 node v$ver"
    else
        warn "node v$ver 太老（需要 18+）"
    fi
fi
if [[ -z "$NODE_BIN" ]]; then
    error "未找到 Node.js 18+，Cube 语义层需要它。安装方式："
    error "  CentOS/RHEL:  curl -fsSL https://rpm.nodesource.com/setup_20.x | bash - && yum install -y nodejs"
    error "  Ubuntu/Debian: curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt install -y nodejs"
    exit 1
fi
command -v npm &>/dev/null || { error "有 node 但没有 npm"; exit 1; }

# ---------- 3. 运行用户 ----------
if id "$APP_USER" &>/dev/null; then
    info "用户 $APP_USER 已存在"
else
    useradd --system --no-create-home --shell /sbin/nologin "$APP_USER"
    info "创建系统用户 $APP_USER"
fi

# ---------- 4. 复制代码 ----------
info "复制代码到 $INSTALL_DIR ..."
mkdir -p "$INSTALL_DIR"
if command -v rsync &>/dev/null; then
    rsync -a --delete \
        --exclude 'venv' --exclude 'node_modules' --exclude '__pycache__' \
        --exclude '.env' --exclude 'vendor' --exclude 'output' \
        --exclude '*.pyc' --exclude '.npm-cache' --exclude '.cubestore' \
        "$SRC_DIR"/ "$INSTALL_DIR"/
else
    cp -rf "$SRC_DIR"/. "$INSTALL_DIR"/
    rm -rf "$INSTALL_DIR"/venv "$INSTALL_DIR"/output "$INSTALL_DIR"/cube/node_modules
    find "$INSTALL_DIR" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
fi

# ---------- 5. Python 依赖（一个 venv 供全部 MCP 共用） ----------
if [[ ! -d "$INSTALL_DIR/venv" ]]; then
    info "创建虚拟环境..."
    "$PYTHON_BIN" -m venv "$INSTALL_DIR/venv"
fi
info "安装 Python 依赖（几分钟）..."
PIP_INDEX="${PIP_INDEX_URL:-}"
PIP_ARGS=(-q)
[[ -n "$PIP_INDEX" ]] && PIP_ARGS+=(-i "$PIP_INDEX")
"$INSTALL_DIR/venv/bin/pip" install --upgrade pip "${PIP_ARGS[@]}"
"$INSTALL_DIR/venv/bin/pip" install "${PIP_ARGS[@]}" \
    mcp==1.30.0 jsonschema pymysql requests pyyaml python-dotenv
"$INSTALL_DIR/venv/bin/python" -c "
from mcp.server.fastmcp import FastMCP
import pymysql, yaml, requests, dotenv, jsonschema
print('  ✓ MCP 侧依赖全部可用')
" || { error "MCP 依赖安装失败"; exit 1; }

# ---------- 6. Cube 依赖（npm install） ----------
info "安装 Cube 依赖（npm install，几分钟）..."
NPM_REGISTRY="${NPM_REGISTRY:-}"
NPM_ARGS=(install --no-audit --no-fund)
[[ -n "$NPM_REGISTRY" ]] && { info "使用 npm 源: $NPM_REGISTRY"; NPM_ARGS+=(--registry "$NPM_REGISTRY"); }
cd "$INSTALL_DIR/cube"
set +e
npm "${NPM_ARGS[@]}" > /tmp/bi-qa-npm.log 2>&1
NPM_RC=$?
set -e
tail -5 /tmp/bi-qa-npm.log
if [[ $NPM_RC -ne 0 ]]; then
    warn "npm install 失败（退出码 $NPM_RC）。"
    warn "  国内源：NPM_REGISTRY=https://registry.npmmirror.com sudo -E bash deploy/install.sh"
    warn "  离线：能联网的机器 npm install 后把 cube/node_modules 整个拷过来"
    error "Cube 装不起来，部署中止"
    exit 1
fi
if [[ ! -f "$INSTALL_DIR/cube/node_modules/@cubejs-backend/native/index.node" ]]; then
    warn "缺少 @cubejs-backend/native（postinstall 可能失败）—— Cube 启动会崩"
    warn "  手动补：cd $INSTALL_DIR/cube && npm rebuild @cubejs-backend/native"
fi
cd "$INSTALL_DIR"

# ---------- 7. 配置文件 ----------
SECRET=""
if [[ -f "$INSTALL_DIR/.env" ]]; then
    SECRET=$(sed -n 's/^[[:space:]]*CUBEJS_API_SECRET=//p' "$INSTALL_DIR/.env" | head -1 | tr -d '[:space:]')
fi
if [[ -z "$SECRET" ]]; then
    # od 精确取 24 字节（不用 head 截断式写法，SIGPIPE+pipefail 会带走脚本）
    SECRET=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    info "生成新的 CUBEJS_API_SECRET"
fi

if [[ ! -f "$INSTALL_DIR/.env" ]]; then
    info "生成共享 .env（五个 MCP 共用：LLM / Cube 地址 / secret）"
    cp "$INSTALL_DIR/deploy/env.example" "$INSTALL_DIR/.env"
    sed -i "s|^CUBEJS_API_SECRET=.*|CUBEJS_API_SECRET=${SECRET}|" "$INSTALL_DIR/.env"
    chmod 600 "$INSTALL_DIR/.env"
    warn "请确认 $INSTALL_DIR/.env 里的 LLM 地址"
else
    info ".env 已存在，跳过（保留你的配置）"
    sed -i "s|^CUBEJS_API_SECRET=.*|CUBEJS_API_SECRET=${SECRET}|" "$INSTALL_DIR/.env" || true
fi

if [[ ! -f "$INSTALL_DIR/cube/.env" ]]; then
    info "生成 Cube 配置 cube/.env"
    cp "$INSTALL_DIR/deploy/cube.env.example" "$INSTALL_DIR/cube/.env"
    sed -i "s|^CUBEJS_API_SECRET=.*|CUBEJS_API_SECRET=${SECRET}|" "$INSTALL_DIR/cube/.env"
    chmod 600 "$INSTALL_DIR/cube/.env"
    warn "请确认 $INSTALL_DIR/cube/.env 里的 Doris 连接"
else
    info "cube/.env 已存在，跳过"
    sed -i "s|^CUBEJS_API_SECRET=.*|CUBEJS_API_SECRET=${SECRET}|" "$INSTALL_DIR/cube/.env" || true
fi

chown -R "$APP_USER:$APP_USER" "$INSTALL_DIR"

# ---------- 8. systemd ----------
info "安装 systemd 服务（1 cube + 5 mcp）..."
UNITS=("$CUBE_SVC" "${MCP_SVCS[@]}")
for u in "${UNITS[@]}"; do
    cp "$INSTALL_DIR/deploy/${u}.service" "/etc/systemd/system/${u}.service"
done
systemctl daemon-reload
for u in "${UNITS[@]}"; do systemctl enable "$u" >/dev/null; done

# ---------- 9. 启动 ----------
info "启动统一 Cube..."
systemctl restart "$CUBE_SVC"
info "等 Cube 就绪（首次编译五套模型，约 30~90 秒）..."
CUBE_OK=0
for i in $(seq 1 40); do
    sleep 3
    if curl -sf -m 5 "http://127.0.0.1:${CUBE_PORT}/cubejs-api/v1/meta" -o /dev/null 2>/dev/null; then
        CUBE_OK=1; info "Cube 就绪（等了 $((i*3)) 秒）"; break
    fi
done
if [[ "$CUBE_OK" != "1" ]]; then
    error "Cube 起不来，看日志："
    journalctl -u "$CUBE_SVC" -n 40 --no-pager
    exit 1
fi

info "启动 5 个 MCP 服务..."
for u in "${MCP_SVCS[@]}"; do systemctl restart "$u"; done
sleep 4

# ---------- 10. 结果 ----------
echo
echo "============================================================"
echo -e "${GREEN}  部署完成${NC}"
echo "============================================================"
echo "  安装目录: $INSTALL_DIR（cube/ + sales/ + inventory/ + finance/ + ar/ + fund/）"
echo
for u in "${UNITS[@]}"; do
    if systemctl is-active --quiet "$u"; then
        echo -e "  ${GREEN}●${NC} $u  运行中"
    else
        echo -e "  ${RED}●${NC} $u  未运行  ← journalctl -u $u -n 30 --no-pager"
    fi
done
echo
echo "  Dify 接入（传输: Streamable HTTP）:"
while read -r iface ip; do
    [[ -z "$ip" ]] && continue
    case "$iface" in
        docker*|br-*|veth*|virbr*|cni*|flannel*|cali*|tun*|tap*|lo) continue ;;
    esac
    echo "    销售 :8504/mcp  库存 :8506/mcp  财务 :8502/mcp  应收 :8508/mcp  资金 :8510/mcp   （网卡: $iface）"
    break
done < <(ip -4 addr show scope global 2>/dev/null | awk '
    /^[0-9]+: /{ iface=$2; sub(/:$/, "", iface) }
    /inet /{ ip=$2; sub(/\/.*/, "", ip); if (iface != "") print iface, ip }
')
echo
echo "  常用命令:"
echo "    systemctl status  bi-qa-sales-mcp"
echo "    systemctl restart bi-qa-cube     # 改模型 yml 后重启（五套共用）"
echo "    journalctl -u bi-qa-cube -f"
echo
echo "  ⚠️ 安全提醒:"
echo "     Cube dev 模式无鉴权，${CUBE_PORT} 不要对外放行。"
echo "     只放行 8502/8504/8506/8508/8510（Dify 调用）。"
echo
echo "  下一步:"
echo "     对账: cd $INSTALL_DIR/sales && ../venv/bin/python verify_metrics.py"
echo "           cd $INSTALL_DIR/inventory && ../venv/bin/python verify_metrics.py"
echo "           cd $INSTALL_DIR/ar && ../venv/bin/python verify_metrics.py"
echo "           cd $INSTALL_DIR/fund && ../venv/bin/python verify_metrics.py"
echo "============================================================"
