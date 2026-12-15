"""Quick Notes & Todo Sample Business Plugin for AgentOffice Core."""

from __future__ import annotations

import secrets
from typing import Any

from core.db import now_str


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_quick_notes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '待办',
            priority TEXT NOT NULL DEFAULT 'normal',
            done INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL DEFAULT 'admin',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    cnt = int(conn.execute("SELECT COUNT(*) FROM mod_quick_notes").fetchone()[0])
    if cnt == 0:
        ts = now_str()
        conn.execute(
            """
            INSERT INTO mod_quick_notes(id, title, category, priority, done, note, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, ?, 'system', ?, ?)
            """,
            (
                "qn_seed_1",
                "前往「⚙️ 模型与系统后台」填入 DeepSeek 或豆包 API Key 并测试连通",
                "系统上手",
                "high",
                "填完后即可解锁全部数字员工实时推理、Gherkin 蒸馏与阿招定制招人",
                ts,
                ts,
            ),
        )
        conn.execute(
            """
            INSERT INTO mod_quick_notes(id, title, category, priority, done, note, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, ?, 'system', ?, ?)
            """,
            (
                "qn_seed_2",
                "去「👥 团队与人才市场」按需一键上岗需要的专职员工",
                "系统上手",
                "normal",
                "出厂已预置阿报(国企汇报)、阿课(课程)、阿论(科创论文)、阿模(3D打印)、阿闲(闲鱼)等11个模板",
                ts,
                ts,
            ),
        )
    conn.commit()


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_table(conn)
        finally:
            conn.close()

    def handle_list(query: dict, body: dict, user: dict, ctx) -> tuple[int, dict[str, Any]]:
        cat = str((query.get("category") or [""])[0] or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                sql = "SELECT * FROM mod_quick_notes"
                params: list[Any] = []
                if cat and cat != "all":
                    sql += " WHERE category = ?"
                    params.append(cat)
                sql += " ORDER BY done ASC, CASE priority WHEN 'high' THEN 0 ELSE 1 END, created_at DESC"
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
                for r in rows:
                    r["done"] = bool(r["done"])
            finally:
                conn.close()
        return 200, {"ok": True, "items": rows}

    def handle_create(query: dict, body: dict, user: dict, ctx) -> tuple[int, dict[str, Any]]:
        title = str(body.get("title") or "").strip()[:120]
        if not title:
            return 400, {"ok": False, "error": "标题不能为空"}
        category = str(body.get("category") or "待办").strip()[:24] or "待办"
        priority = "high" if str(body.get("priority") or "") == "high" else "normal"
        note = str(body.get("note") or "").strip()[:500]
        nid = "qn_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    """
                    INSERT INTO mod_quick_notes(id, title, category, priority, done, note, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)
                    """,
                    (nid, title, category, priority, note, user["username"], ts, ts),
                )
                conn.commit()
                row = dict(conn.execute("SELECT * FROM mod_quick_notes WHERE id = ?", (nid,)).fetchone())
                row["done"] = bool(row["done"])
            finally:
                conn.close()
        return 200, {"ok": True, "item": row}

    def handle_toggle(query: dict, body: dict, user: dict, ctx) -> tuple[int, dict[str, Any]]:
        nid = str(body.get("id") or "").strip()
        if not nid:
            return 400, {"ok": False, "error": "缺少 id"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT done FROM mod_quick_notes WHERE id = ?", (nid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "记录不存在"}
                next_done = 0 if int(row["done"]) else 1
                conn.execute("UPDATE mod_quick_notes SET done = ?, updated_at = ? WHERE id = ?", (next_done, now_str(), nid))
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "id": nid, "done": bool(next_done)}

    def handle_delete(query: dict, body: dict, user: dict, ctx) -> tuple[int, dict[str, Any]]:
        nid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("DELETE FROM mod_quick_notes WHERE id = ?", (nid,))
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True}

    ctx.route("GET", "/items", handle_list)
    ctx.route("POST", "/items", handle_create)
    ctx.route("POST", "/toggle", handle_toggle)
    ctx.route("POST", "/delete", handle_delete)

    def mcp_list_notes(args: dict[str, Any]) -> dict[str, Any]:
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                rows = [dict(r) for r in conn.execute("SELECT id, title, category, priority, done, note FROM mod_quick_notes ORDER BY done ASC, created_at DESC LIMIT 30").fetchall()]
                return {"ok": True, "items": rows}
            finally:
                conn.close()

    def mcp_add_note(args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "title is required"}
        cat = str(args.get("category") or "待办").strip()[:24]
        prio = "high" if str(args.get("priority") or "") == "high" else "normal"
        note = str(args.get("note") or "").strip()[:500]
        nid = "qn_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    "INSERT INTO mod_quick_notes(id, title, category, priority, done, note, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, 'mcp', ?, ?)",
                    (nid, title, cat, prio, note, ts, ts),
                )
                conn.commit()
            finally:
                conn.close()
        return {"ok": True, "id": nid, "title": title}

    ctx.register_tool(
        name="list_quick_notes",
        description="列出工作台「待办与灵感板」插件中的当前待办与灵感记录",
        input_schema={"type": "object", "properties": {}},
        handler=mcp_list_notes,
    )
    ctx.register_tool(
        name="add_quick_note",
        description="往工作台「待办与灵感板」插件新增一条待办或灵感",
        input_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "待办或灵感标题"},
                "category": {"type": "string", "description": "分类，如 待办 / 灵感 / 业务"},
                "priority": {"type": "string", "description": "normal 或 high"},
                "note": {"type": "string", "description": "补充说明"},
            },
            "required": ["title"],
        },
        handler=mcp_add_note,
    )

    def summary_fn(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT title, category, priority FROM mod_quick_notes WHERE done = 0 ORDER BY CASE priority WHEN 'high' THEN 0 ELSE 1 END, created_at DESC LIMIT 5").fetchall()
        if not rows:
            return "当前无未完成待办。"
        return "未完成待办：" + "；".join(f"[{r['category']}] {r['title']}" for r in rows)

    ctx.set_summary_provider(summary_fn)
