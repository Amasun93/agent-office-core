#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

python3 "$SCRIPT_DIR/upgrade.py" --apply
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q '^agent-office.service'; then
  echo "🔄 检测到 systemd 服务，正在平滑重启 agent-office..."
  systemctl restart agent-office
  sleep 2
  python3 "$SCRIPT_DIR/doctor.py"
fi
