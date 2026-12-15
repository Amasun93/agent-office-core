"""Built-in Plugin: Lightweight Project Board."""

from __future__ import annotations

import re
import secrets
from typing import Any

from core.db import now_str

STAGES = ("idea", "doing", "waiting", "done")
STAGE_LABELS = {"idea": "💡 想法", "doing": "🔨 进行中", "waiting": "⏳ 等反馈", "done": "✅ 已搞定"}


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_project_board (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT 'idea',
            owner_alias TEXT NOT NULL DEFAULT '我',
            note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_table(conn)
        finally:
            conn.close()

    def _list(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                rows = conn.execute("SELECT * FROM mod_project_board ORDER BY updated_at DESC LIMIT 60").fetchall()
                return 200, {"ok": True, "items": [dict(r) for r in rows], "stage_labels": STAGE_LABELS}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or body.get("title") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请输入项目名称或一句话描述"}
        clean = re.sub(r"^(?:帮我)?(?:新开|新建|加一个?|记个?)\s*项目[：:\s]+", "", raw).strip() or raw
        m_owner = re.search(r"(阿[\u4e00-\u9fff])", clean)
        owner = m_owner.group(1) if m_owner else "阿秘"
        stage = "doing" if any(k in clean for k in ("开始做", "正在", "推进中")) else "idea"
        pid = "prj_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    "INSERT INTO mod_project_board(id, title, stage, owner_alias, note, updated_at, created_at) VALUES (?, ?, ?, ?, '', ?, ?)",
                    (pid, clean[:80], stage, owner, ts, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_project_board WHERE id = ?", (pid,)).fetchone()
                return 200, {"ok": True, "project": dict(row)}
            finally:
                conn.close()

    def _move(query, body, user, ctx):
        pid = str(body.get("id") or "").strip()
        stage = str(body.get("stage") or "").strip()
        if stage not in STAGES:
            return 400, {"ok": False, "error": "无效状态"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("UPDATE mod_project_board SET stage = ?, updated_at = ? WHERE id = ?", (stage, now_str(), pid))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    def _delete(query, body, user, ctx):
        pid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("DELETE FROM mod_project_board WHERE id = ?", (pid,))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/move", _move)
    ctx.route("POST", "/delete", _delete)

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT title, stage FROM mod_project_board WHERE stage != 'done' ORDER BY updated_at DESC LIMIT 6").fetchall()
        if not rows:
            return "推进看板暂无进行中项目。"
        return "在推项目：" + "；".join(f"{r['title']}({STAGE_LABELS.get(r['stage'], r['stage'])})" for r in rows)

    ctx.set_summary_provider(_summary)
