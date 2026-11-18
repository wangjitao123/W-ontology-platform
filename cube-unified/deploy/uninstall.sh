#!/usr/bin/env bash
# ============================================================
# BI 看板问数统一部署 —— 卸载
#
# 用法：sudo bash deploy/uninstall.sh [--purge]
#   默认：停服务 + 删 systemd 单元，**保留 /opt/bi-qa**（含 .env，便于回滚）
#   --purge：连安装目录一起删（.env 里的密码也会没，谨慎）
# ============================================================

set -euo pipefail

APP_USER="biqa"
INSTALL_DIR="/opt/bi-qa"
# 反序停：mcp → cube
SERVICES=("bi-qa-fund-mcp" "bi-qa-ar-mcp" "bi-qa-finance-mcp" "bi-qa-inventory-mcp" "bi-qa-sales-mcp" \
          "bi-qa-cube")

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }

[[ $EUID -ne 0 ]] && { echo "请用 root 运行"; exit 1; }

echo "将停止并删除这些服务：${SERVICES[*]}"
for s in "${SERVICES[@]}"; do
    if systemctl list-unit-files | grep -q "^${s}.service"; then
        info "停 $s"
        systemctl stop "$s" 2>/dev/null || true
        systemctl disable "$s" 2>/dev/null || true
        rm -f "/etc/systemd/system/${s}.service"
    fi
done
systemctl daemon-reload
info "systemd 单元已清理"

if [[ "${1:-}" == "--purge" ]]; then
    warn "--purge：删除 $INSTALL_DIR（含 .env，密码会丢）"
    read -r -p "确认删除？输入 yes 继续: " ans
    if [[ "$ans" == "yes" ]]; then
        rm -rf "$INSTALL_DIR"
        info "已删除 $INSTALL_DIR"
        if id "$APP_USER" &>/dev/null; then
            userdel "$APP_USER" 2>/dev/null || true
            info "已删除用户 $APP_USER"
        fi
    else
        info "已取消删除目录"
    fi
else
    info "保留 $INSTALL_DIR（要彻底删除加 --purge）"
fi

echo
echo "完成。"
