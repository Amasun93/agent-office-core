#!/usr/bin/env bash
set -euo pipefail

# 腾讯云 Ubuntu / Debian 一键安装 systemd 常驻服务脚本
# 用法: sudo bash scripts/install_systemd.sh

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="agent-office-core"
PORT="${AGENT_OFFICE_PORT:-3100}"
RUN_USER="${SUDO_USER:-$(whoami)}"

cat >/etc/systemd/system/${SERVICE_NAME}.service <<EOF
[Unit]
Description=AgentOffice Core Digital Workforce Server
After=network.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${ROOT_DIR}
Environment=AGENT_OFFICE_HOST=0.0.0.0
Environment=AGENT_OFFICE_PORT=${PORT}
ExecStart=/usr/bin/python3 ${ROOT_DIR}/server.py --host 0.0.0.0 --port ${PORT}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"
systemctl status "${SERVICE_NAME}" --no-pager || true

echo ""
echo "部署完成！请确认云服务器安全组已放行 TCP ${PORT} 端口。"
echo "访问地址: http://<你的公网IP>:${PORT}/  |  手机端: http://<你的公网IP>:${PORT}/im"
