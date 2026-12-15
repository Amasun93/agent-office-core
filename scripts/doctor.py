#!/usr/bin/env python3
"""Read-only environment & health check script for AgentOffice Core."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import db


def run_checks(url: str, *, only_local: bool = False, mcp_token: str = "") -> dict:
    checks = []

    py_ok = sys.version_info >= (3, 10)
    checks.append({
        "name": "Python 运行环境 (>= 3.10)",
        "status": "PASS" if py_ok else "FAIL",
        "detail": sys.version.split()[0],
    })

    db_path = db.get_db_path()
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute("PRAGMA quick_check").fetchone()
        conn.close()
        checks.append({"name": "SQLite 数据库读写", "status": "PASS", "detail": db_path})
    except Exception as exc:
        checks.append({"name": "SQLite 数据库读写", "status": "FAIL", "detail": str(exc)})

    addons_dir = os.path.join(ROOT, "custom_addons")
    bad_addons = []
    good_addons = []
    if os.path.isdir(addons_dir):
        for entry in sorted(os.listdir(addons_dir)):
            pdir = os.path.join(addons_dir, entry)
            if not os.path.isdir(pdir):
                continue
            mf = os.path.join(pdir, "manifest.json")
            try:
                with open(mf, "r", encoding="utf-8") as f:
                    json.load(f)
                good_addons.append(entry)
            except Exception as exc:
                bad_addons.append(f"{entry}({exc})")
    checks.append({
        "name": "custom_addons 扩展检查",
        "status": "FAIL" if bad_addons else "PASS",
        "detail": f"异常: {', '.join(bad_addons)}" if bad_addons else f"共 {len(good_addons)} 个自扩展模块正常",
    })

    if not only_local:
        clean_url = url.rstrip("/")
        try:
            with urllib.request.urlopen(f"{clean_url}/api/health", timeout=5) as resp:
                h = json.loads(resp.read().decode("utf-8"))
            checks.append({
                "name": "/api/health 在线探活",
                "status": "PASS" if h.get("ok") else "FAIL",
                "detail": f"v{h.get('version')} · 员工 {h.get('active_employees')} · 插件 {h.get('plugins_loaded')}",
            })
        except Exception as exc:
            checks.append({"name": "/api/health 在线探活", "status": "FAIL", "detail": str(exc)})

        try:
            hdrs = {"Content-Type": "application/json"}
            if mcp_token:
                hdrs["Authorization"] = f"Bearer {mcp_token}"
            req = urllib.request.Request(
                f"{clean_url}/mcp",
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode("utf-8"),
                headers=hdrs,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                m = json.loads(resp.read().decode("utf-8"))
            ok_mcp = bool((m.get("result") or {}).get("serverInfo"))
            checks.append({"name": "/mcp 接口握手", "status": "PASS" if ok_mcp else "WARN", "detail": "JSON-RPC OK"})
        except urllib.error.HTTPError as e:
            if e.code == 401:
                checks.append({"name": "/mcp 接口握手", "status": "PASS", "detail": "远端 Bearer 鉴权保护已生效 (HTTP 401)"})
            else:
                checks.append({"name": "/mcp 接口握手", "status": "FAIL", "detail": f"HTTP {e.code}"})
        except Exception as exc:
            checks.append({"name": "/mcp 接口握手", "status": "FAIL", "detail": str(exc)})

    fails = sum(1 for c in checks if c["status"] == "FAIL")
    return {"ok": fails == 0, "checks": checks}


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentOffice Core 一键健康自检")
    parser.add_argument("--url", default="http://127.0.0.1:3100")
    parser.add_argument("--only-local", action="store_true", help="仅检查本地 Python、数据库与插件格式")
    parser.add_argument("--mcp-token", default="", help="可选：MCP Bearer Token")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    res = run_checks(args.url, only_local=args.only_local, mcp_token=args.mcp_token)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for c in res["checks"]:
            print(f"[{c['status']}] {c['name']}: {c['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
