#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PORT="${AGENT_OFFICE_PORT:-3100}"
HOST="${AGENT_OFFICE_HOST:-0.0.0.0}"

# Detect local LAN IP for mobile access (macOS & Linux)
LAN_IP=""
if command -v ipconfig >/dev/null 2>&1; then
  LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
fi
if [ -z "$LAN_IP" ] && command -v hostname >/dev/null 2>&1; then
  LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
fi

echo "=================================================="
echo "  AgentOffice Core 启动中 (Python 零依赖模式)"
echo "  本机工作台: http://127.0.0.1:${PORT}/"
if [ -n "$LAN_IP" ]; then
  echo "  手机端 IM : http://${LAN_IP}:${PORT}/im"
  echo "  办公室大屏: http://${LAN_IP}:${PORT}/tv"
fi
echo "  默认管理员: admin / admin123 (登录后请及时改密)"
echo "=================================================="

exec python3 server.py --host "$HOST" --port "$PORT"
