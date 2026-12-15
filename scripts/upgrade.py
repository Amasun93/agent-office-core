#!/usr/bin/env python3
"""Safe zero-conflict upgrade tool for AgentOffice Core users.

1. Atomically backs up data/agent_office.sqlite3 before pulling.
2. Preserves custom_addons/ and data/ untouched.
3. Detects if tracked core files were manually edited and generates a safe AI 3-way merge prompt instead of clobbering user edits.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import db


def _git(*args: str) -> tuple[int, str, str]:
    try:
        r = subprocess.run(
            ["git", "-C", ROOT, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        return r.returncode, (r.stdout or "").rstrip("\r\n"), (r.stderr or "").strip()
    except Exception as exc:
        return 1, "", str(exc)


def backup_sqlite() -> str:
    db_path = db.get_db_path()
    if not os.path.isfile(db_path):
        return ""
    backup_dir = os.path.join(db.get_data_dir(), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = os.path.join(backup_dir, f"pre_upgrade_{ts}.sqlite3")
    src_conn = sqlite3.connect(db_path, timeout=10.0)
    dst_conn = sqlite3.connect(dst)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dst


def build_status() -> dict:
    rc, modified_raw, err = _git("status", "--porcelain", "--untracked-files=no")
    modified_files = []
    if rc == 0 and modified_raw:
        for line in modified_raw.splitlines():
            p = line[3:].strip() if len(line) > 3 else line.strip()
            if p:
                modified_files.append(p)

    addons_dir = os.path.join(ROOT, "custom_addons")
    addons = []
    if os.path.isdir(addons_dir):
        for name in sorted(os.listdir(addons_dir)):
            if os.path.isdir(os.path.join(addons_dir, name)):
                addons.append(name)

    rc_sha, local_sha, _ = _git("rev-parse", "--short", "HEAD")
    is_git_repo = rc_sha == 0
    clean = is_git_repo and len(modified_files) == 0

    ai_merge_prompt = (
        "我之前对工作台源码做过自定义修改，现在想从上游 GitHub 仓库拉取最新版本，请帮我安全合并升级：\n"
        f"当前改动过的追踪文件：{', '.join(modified_files) if modified_files else '无'}\n"
        "请执行以下步骤：\n"
        "1. 先运行 `python scripts/upgrade.py --backup-only` 备份数据库；\n"
        "2. 运行 `git stash push -m 'local-before-upgrade'` 暂存我改过的内核文件，再 `git pull --ff-only origin main`；\n"
        "3. `git stash pop` 并妥善解决冲突，确保保留我自建的功能；如我魔改了内置模块，请运行 `python scripts/fork_plugin.py <模块id>` 移入免冲突的 `custom_addons/` 目录；\n"
        "4. 运行 `python tests/verify_core.py` 和 `python scripts/doctor.py` 验收全部通过后重启服务。"
    )

    return {
        "ok": True,
        "is_git_repo": is_git_repo,
        "local_sha": local_sha if is_git_repo else "",
        "tracked_clean": clean,
        "modified_tracked_files": modified_files,
        "custom_addons": addons,
        "upgrade_cmd": "bash scripts/upgrade.sh",
        "ai_merge_prompt": ai_merge_prompt,
    }


def run_apply(backup_only: bool = False) -> int:
    bpath = backup_sqlite()
    if bpath:
        print(f"[1/3] 已热备份当前数据库至：{bpath}")
    else:
        print("[1/3] 未检测到现有数据库文件，跳过备份。")

    if backup_only:
        return 0

    st = build_status()
    if not st["is_git_repo"]:
        print("[2/3] 当前目录不是 Git 仓库，请通过导出/导入工作台备份完成平滑迁移。")
        return 1

    if not st["tracked_clean"]:
        print("[2/3] 检测到以下内置文件有你的本地修改（为防止覆盖，已安全停止直接拉取）：")
        for f in st["modified_tracked_files"]:
            print(f"   - {f}")
        print("\n建议把下面这段话发给你的 AI 助手执行无损三方合并：\n")
        print(st["ai_merge_prompt"])
        return 2

    print("[2/3] 内核干净，`custom_addons/` 与 `data/` 受保护——正在拉取 GitHub 最新版...")
    rc, out, err = _git("pull", "--ff-only", "origin", "main")
    if rc != 0:
        print(f"拉取失败：{err or out}")
        return rc
    print(out or "Already up to date.")

    print("[3/3] 正在运行环境体检...")
    doc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "doctor.py"), "--only-local"], check=False)
    print("🎉 升级完成！请重启 AgentOffice Core 服务使新版本生效（若使用 systemd：sudo systemctl restart agent-office）。")
    return doc.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentOffice Core 安全无损升级器")
    parser.add_argument("--status", action="store_true", help="输出升级环境检查 JSON")
    parser.add_argument("--apply", action="store_true", help="执行备份并升级代码")
    parser.add_argument("--backup-only", action="store_true", help="仅备份数据库")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(build_status(), ensure_ascii=False, indent=2))
        return 0
    return run_apply(backup_only=args.backup_only)


if __name__ == "__main__":
    raise SystemExit(main())
