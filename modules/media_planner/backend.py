"""Built-in Plugin: Social Media Content Planner (自媒体选题排期)."""

from __future__ import annotations

import re
import secrets
from typing import Any

from core.db import now_str

STAGES = {"idea": "💡 灵感", "scripting": "✍️ 写稿/拍摄", "ready": "📦 待发布", "published": "✅ 已发"}


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_media_planner (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            platform TEXT NOT NULL DEFAULT '小红书',
            stage TEXT NOT NULL DEFAULT 'idea',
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
                rows = conn.execute("SELECT * FROM mod_media_planner ORDER BY updated_at DESC LIMIT 60").fetchall()
                return 200, {"ok": True, "items": [dict(r) for r in rows], "stages": STAGES}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请输入选题灵感"}
        clean = re.sub(r"^(?:帮我)?(?:记个?|加个?|写个)?(?:小红书|抖音|短视频|自媒体)?\s*选题[：:\s]+", "", raw).strip() or raw
        plat = "抖音" if "抖音" in raw else ("B站" if "b站" in raw.lower() else ("公众号" if "公众号" in raw else "小红书"))
        mid = "med_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    "INSERT INTO mod_media_planner(id, title, platform, stage, updated_at, created_at) VALUES (?, ?, ?, 'idea', ?, ?)",
                    (mid, clean[:100], plat, ts, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_media_planner WHERE id = ?", (mid,)).fetchone()
                return 200, {"ok": True, "item": dict(row)}
            finally:
                conn.close()

    def _advance(query, body, user, ctx):
        mid = str(body.get("id") or "").strip()
        order = ["idea", "scripting", "ready", "published"]
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT stage FROM mod_media_planner WHERE id = ?", (mid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "不存在"}
                idx = order.index(row["stage"]) if row["stage"] in order else 0
                nxt = order[min(len(order) - 1, idx + 1)]
                conn.execute("UPDATE mod_media_planner SET stage = ?, updated_at = ? WHERE id = ?", (nxt, now_str(), mid))
                conn.commit()
                return 200, {"ok": True, "stage": nxt}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/advance", _advance)

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT title, platform FROM mod_media_planner WHERE stage != 'published' ORDER BY updated_at DESC LIMIT 5").fetchall()
        return ("待产出自媒体选题：" + "；".join(f"[{r['platform']}]{r['title']}" for r in rows)) if rows else "暂无待发布选题。"

    ctx.set_summary_provider(_summary)
