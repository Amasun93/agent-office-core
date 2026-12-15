"""Built-in Plugin: Schedule & Todos (日程与待办) with natural Chinese date parsing."""

from __future__ import annotations

import datetime
import re
import secrets
from typing import Any

from core.chat_actions import parse_natural_date_time
from core.db import now_str


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_schedule_todos (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'todo',
            title TEXT NOT NULL,
            due_date TEXT NOT NULL DEFAULT '',
            due_time TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'normal',
            done INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            created_at TEXT NOT NULL
        )
        """
    )
    # One-time seamless migration from legacy mod_quick_notes if present
    legacy = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='mod_quick_notes'"
    ).fetchone()
    if legacy:
        cnt = int(conn.execute("SELECT COUNT(*) FROM mod_schedule_todos").fetchone()[0])
        if cnt == 0:
            rows = conn.execute("SELECT * FROM mod_quick_notes").fetchall()
            for r in rows:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO mod_schedule_todos(id, kind, title, due_date, due_time, priority, done, source, created_at)
                    VALUES (?, 'todo', ?, '', '', ?, ?, 'migrated', ?)
                    """,
                    (str(r["id"]), str(r["title"]), str(r["priority"] or "normal"), int(r["done"] or 0), str(r["created_at"])),
                )
    conn.commit()


def _quick_create(conn, raw_text: str) -> dict[str, Any]:
    _ensure_table(conn)
    clean = re.sub(
        r"^(?:帮我)?(?:记一条?|加一条?|记录|新建|安排)?\s*(?:待办|日程|提醒我?)[：:\s]*",
        "",
        str(raw_text or "").strip(),
    ).strip()
    if not clean:
        clean = str(raw_text or "").strip()
    dt = parse_natural_date_time(clean)
    prio = "high" if any(k in clean for k in ("紧急", "重要", "务必", "优先", "马上")) else "normal"
    kind = "schedule" if dt["has_date_or_time"] else "todo"
    item_id = "st_" + secrets.token_hex(4)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO mod_schedule_todos(id, kind, title, due_date, due_time, priority, done, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, 'dialog', ?)
        """,
        (item_id, kind, clean[:120], dt["date"] if dt["has_date_or_time"] else "", dt["time"], prio, ts),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM mod_schedule_todos WHERE id = ?", (item_id,)).fetchone()
    d = dict(row)
    d["done"] = bool(d["done"])
    return d


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_table(conn)
        finally:
            conn.close()

    def _list_items(query, body, user, ctx):
        kind_filter = str((query.get("kind") or ["all"])[0]).strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                sql = "SELECT * FROM mod_schedule_todos"
                params: list[Any] = []
                if kind_filter in ("schedule", "todo"):
                    sql += " WHERE kind = ?"
                    params.append(kind_filter)
                sql += " ORDER BY done ASC, CASE WHEN due_date = '' THEN 1 ELSE 0 END, due_date ASC, due_time ASC, created_at DESC LIMIT 80"
                rows = conn.execute(sql, params).fetchall()
                items = []
                for r in rows:
                    d = dict(r)
                    d["done"] = bool(d["done"])
                    items.append(d)
                today = datetime.date.today().strftime("%Y-%m-%d")
                return 200, {"ok": True, "items": items, "today": today}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        text = str(body.get("text") or body.get("title") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "输入一句话即可添加，比如：明天下午3点开评审会"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                item = _quick_create(conn, text)
                return 200, {"ok": True, "item": item}
            finally:
                conn.close()

    def _toggle(query, body, user, ctx):
        iid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT done FROM mod_schedule_todos WHERE id = ?", (iid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "条目不存在"}
                nv = 0 if int(row["done"]) else 1
                conn.execute("UPDATE mod_schedule_todos SET done = ? WHERE id = ?", (nv, iid))
                conn.commit()
                return 200, {"ok": True, "done": bool(nv)}
            finally:
                conn.close()

    def _delete(query, body, user, ctx):
        iid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("DELETE FROM mod_schedule_todos WHERE id = ?", (iid,))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list_items)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/toggle", _toggle)
    ctx.route("POST", "/delete", _delete)

    ctx.register_tool(
        name="schedule_add_quick",
        description="用一句自然语言添加日程或待办事项。",
        input_schema={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
        handler=lambda args: (lambda fn: fn())(lambda: _quick({}, args, {}, ctx)[1]),
    )

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute(
            "SELECT kind, title, due_date, due_time FROM mod_schedule_todos WHERE done = 0 ORDER BY due_date ASC, created_at DESC LIMIT 6"
        ).fetchall()
        if not rows:
            return "当前没有未完成的日程或待办。"
        parts = []
        for r in rows:
            when = f"({r['due_date']} {r['due_time']})".strip() if r["due_date"] else ""
            parts.append(f"{r['title']}{when}")
        return f"待处理日程/待办共 {len(rows)} 条：" + "；".join(parts)

    ctx.set_summary_provider(_summary)
