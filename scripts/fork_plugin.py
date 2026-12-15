#!/usr/bin/env python3
"""Fork an official built-in plugin into git-ignored custom_addons/ for conflict-free customization."""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.plugin_loader import PluginManager


def main() -> int:
    parser = argparse.ArgumentParser(description="复制官方插件到 custom_addons/ 进行免冲突二次开发")
    parser.add_argument("plugin_id", help="例如 schedule_todos / easy_ledger / project_board")
    parser.add_argument("--force", action="store_true", help="如果 custom_addons 下已有同名插件，覆盖它")
    args = parser.parse_args()

    pm = PluginManager()
    res = pm.fork_official_to_custom_addons(args.plugin_id, force=args.force)
    print(res.get("message") or res.get("error"))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
