#!/usr/bin/env bash
set -euo pipefail

# AgentOffice Core · One-Click Remote Cloud Server Deployment Script
# Preserves remote data/ SQLite database and custom_addons/, sets up systemd auto-start,
# auto-configures Caddy HTTPS when DOMAIN is provided, and verifies /api/health.
#
# Usage example:
#   HOST=1.2.3.4 USER=root PORT=22 APP_PORT=3100 bash scripts/deploy_remote.sh
#   HOST=1.2.3.4 DOMAIN=office.example.com bash scripts/deploy_remote.sh

HOST="${HOST:-${1:-}}"
USER="${USER:-root}"
SSH_PORT="${PORT:-22}"
APP_PORT="${APP_PORT:-3100}"
REMOTE_DIR="${REMOTE_DIR:-/opt/agent-office-core}"
DOMAIN="${DOMAIN:-}"

if [[ -z "$HOST" ]]; then
  echo "Usage: HOST=<server_ip> [USER=root] [PORT=22] [APP_PORT=3100] [DOMAIN=example.com] bash scripts/deploy_remote.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SSH_OPTS=(-p "$SSH_PORT" -o StrictHostKeyChecking=accept-new)

echo "🏗️ [1/5] 检查远程主机 SSH 连通性 ($USER@$HOST:$SSH_PORT)..."
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "python3 --version && mkdir -p '$REMOTE_DIR/data' '$REMOTE_DIR/custom_addons'"

echo "📦 [2/5] 同步代码至 $REMOTE_DIR（保留远端 data/ 数据库与 custom_addons/ 用户扩展）..."
tar -C "$REPO_ROOT" \
  --exclude='data' \
  --exclude='custom_addons' \
  --exclude='.git' \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='.pytest_cache' \
  -czf - . | ssh "${SSH_OPTS[@]}" "$USER@$HOST" "tar -C '$REMOTE_DIR' -xzf -"

echo "⚙️ [3/5] 配置 systemd 常驻服务 (agent-office.service)..."
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "cat > /etc/systemd/system/agent-office.service <<'EOF'
[Unit]
Description=AgentOffice Core Digital Workforce Studio
After=network.target

[Service]
Type=simple
WorkingDirectory=$REMOTE_DIR
ExecStart=/usr/bin/env python3 $REMOTE_DIR/server.py --host 0.0.0.0 --port $APP_PORT
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable agent-office
systemctl restart agent-office"

if [[ -n "$DOMAIN" ]]; then
  echo "🔐 [4/5] 检测到域名 $DOMAIN，自动部署 Caddy 反向代理并签发 HTTPS 证书..."
  ssh "${SSH_OPTS[@]}" "$USER@$HOST" "set -e
if ! command -v caddy >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update -y && apt-get install -y caddy
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y 'dnf-command(copr)' && dnf copr enable -y @caddy/caddy && dnf install -y caddy
  fi
fi
if command -v caddy >/dev/null 2>&1; then
  cat > /etc/caddy/Caddyfile <<CADDYEOF
$DOMAIN {
  reverse_proxy 127.0.0.1:$APP_PORT
}
CADDYEOF
  systemctl enable caddy
  systemctl restart caddy
  (command -v ufw >/dev/null 2>&1 && ufw allow 80/tcp && ufw allow 443/tcp || true)
  echo '✅ Caddy HTTPS 已就绪：https://$DOMAIN'
else
  echo '⚠️ 未能自动安装 Caddy，请手动反代 https://$DOMAIN -> 127.0.0.1:$APP_PORT'
fi"
else
  echo "🔓 [4/5] 未配置域名，放行防火墙端口 $APP_PORT（若存在 ufw/firewalld）..."
  ssh "${SSH_OPTS[@]}" "$USER@$HOST" "(command -v ufw >/dev/null 2>&1 && ufw allow $APP_PORT/tcp || true); (command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --add-port=$APP_PORT/tcp --permanent && firewall-cmd --reload || true)"
fi

echo "✅ [5/5] 验收线上健康状态..."
sleep 2
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "curl -fsS http://127.0.0.1:$APP_PORT/api/health"
echo ""
if [[ -n "$DOMAIN" ]]; then
  echo "🎉 上架完成！HTTPS 访问地址：https://$DOMAIN （默认账号 admin / admin123，请立即改密并配置 AI Key）"
else
  echo "🎉 上架完成！访问地址：http://$HOST:$APP_PORT （默认账号 admin / admin123，公网环境请立即改密）"
fi
