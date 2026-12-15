"""Built-in Plugin: Client Leads & Follow-ups (客户与询单本)."""

from __future__ import annotations

import re
import secrets
from typing import Any

from core.chat_actions import parse_natural_date_time
from core.db import now_str

STATUS_LABELS = {"inquiring": "咨询中", "quoted": "已报价", "won": "已成交", "followup": "待回访"}


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_client_leads (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT '闲鱼',
            need_summary TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'inquiring',
            next_followup TEXT NOT NULL DEFAULT '',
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
                rows = conn.execute("SELECT * FROM mod_client_leads ORDER BY updated_at DESC LIMIT 60").fetchall()
                return 200, {"ok": True, "items": [dict(r) for r in rows], "status_labels": STATUS_LABELS}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请输入客户信息，比如：记个客户王哥，问界M7支架"}
        clean = re.sub(r"^(?:帮我)?(?:记个?|新增|记录)?(?:客户|买家|询单|线索)[：:\s]+", "", raw).strip() or raw
        head = re.split(r"[，,：:\s]+", clean)[0][:18] or "新客户"
        channel = "小红书" if "小红书" in clean else ("微信" if "微信" in clean else ("国企/校方" if any(k in clean for k in ("国企", "学校", "老师", "合作")) else "闲鱼"))
        status = "quoted" if ("报价" in clean or "报了" in clean) else ("won" if any(k in clean for k in ("成交", "拍了", "付款")) else "inquiring")
        dt = parse_natural_date_time(clean)
        followup = dt["date"] if dt["has_date_or_time"] else ""
        lid = "cld_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    """
                    INSERT INTO mod_client_leads(id, name, channel, need_summary, status, next_followup, updated_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (lid, head, channel, clean[:140], status, followup, ts, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_client_leads WHERE id = ?", (lid,)).fetchone()
                return 200, {"ok": True, "lead": dict(row)}
            finally:
                conn.close()

    def _set_status(query, body, user, ctx):
        lid = str(body.get("id") or "").strip()
        st = str(body.get("status") or "").strip()
        if st not in STATUS_LABELS:
            return 400, {"ok": False, "error": "无效状态"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("UPDATE mod_client_leads SET status = ?, updated_at = ? WHERE id = ?", (st, now_str(), lid))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/status", _set_status)

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT name, status, need_summary FROM mod_client_leads WHERE status != 'won' ORDER BY updated_at DESC LIMIT 5").fetchall()
        if not rows:
            return "当前没有待跟进的客户询单。"
        return "待跟进客户：" + "；".join(f"{r['name']}({STATUS_LABELS.get(r['status'], r['status'])})" for r in rows)

    ctx.set_summary_provider(_summary)
