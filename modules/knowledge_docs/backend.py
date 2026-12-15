"""Built-in Plugin: Personal Knowledge Docs (个人常用资料库)."""

from __future__ import annotations

import re
import secrets

from core.db import now_str


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_knowledge_docs (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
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
                rows = conn.execute("SELECT * FROM mod_knowledge_docs ORDER BY updated_at DESC LIMIT 50").fetchall()
                return 200, {"ok": True, "items": [dict(r) for r in rows]}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请输入或粘贴常用资料"}
        clean = re.sub(r"^(?:帮我)?(?:存入|存进|记入|加进)?资料库[：:\s]+", "", raw).strip() or raw
        title = str(body.get("title") or clean.splitlines()[0][:28] or "常用资料").strip()
        did = "doc_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    "INSERT INTO mod_knowledge_docs(id, title, content, updated_at, created_at) VALUES (?, ?, ?, ?, ?)",
                    (did, title[:60], clean[:4000], ts, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_knowledge_docs WHERE id = ?", (did,)).fetchone()
                return 200, {"ok": True, "doc": dict(row)}
            finally:
                conn.close()

    def _delete(query, body, user, ctx):
        did = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("DELETE FROM mod_knowledge_docs WHERE id = ?", (did,))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/delete", _delete)

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT title, content FROM mod_knowledge_docs ORDER BY updated_at DESC LIMIT 4").fetchall()
        if not rows:
            return "暂无个人常用资料。"
        return "主理人个人资料参考：" + " | ".join(f"《{r['title']}》:{r['content'][:120]}" for r in rows)

    ctx.set_summary_provider(_summary)
