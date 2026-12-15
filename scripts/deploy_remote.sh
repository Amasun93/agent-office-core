#!/usr/bin/env bash
set -euo pipefail

# AgentOffice Core · One-Click Remote Cloud Server Deployment Script
# Preserves remote data/ SQLite database, sets up systemd auto-start, and verifies /api/health.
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
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "python3 --version && mkdir -p '$REMOTE_DIR/data'"

echo "📦 [2/5] 同步代码至 $REMOTE_DIR（跳过本地 data/、.git/ 与缓存）..."
tar -C "$REPO_ROOT" \
  --exclude='data' \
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
  echo "🌐 [4/5] 检测到域名 $DOMAIN，如服务器已装 Nginx 请补充反代到 127.0.0.1:$APP_PORT（或运行 certbot 签发 HTTPS）。"
else
  echo "🔓 [4/5] 未配置域名，尝试放行防火墙端口 $APP_PORT（若存在 ufw/firewalld）..."
  ssh "${SSH_OPTS[@]}" "$USER@$HOST" "(command -v ufw >/dev/null 2>&1 && ufw allow $APP_PORT/tcp || true); (command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --add-port=$APP_PORT/tcp --permanent && firewall-cmd --reload || true)"
fi

echo "✅ [5/5] 验收线上健康状态..."
sleep 2
ssh "${SSH_OPTS[@]}" "$USER@$HOST" "curl -fsS http://127.0.0.1:$APP_PORT/api/health"
echo ""
echo "🎉 上架完成！现在可以打开：http://$HOST:$APP_PORT （默认账号 admin / admin123，登录后请立即改密并填入 AI Key）"
