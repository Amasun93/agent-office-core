"""Built-in Plugin: Meeting Notes & Voice Transcript Summarizer."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

from core import cogmem_gherkin, llm_gateway
from core.db import now_str


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_meeting_notes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            summary TEXT NOT NULL,
            decisions_json TEXT NOT NULL DEFAULT '[]',
            todos_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _extract_meeting(raw_text: str) -> dict[str, Any]:
    clean = re.sub(r"^(?:帮我)?(?:整理|记一下|存成|存为)?(?:会议纪要|语音纪要|开会记录)[：:\s]*", "", str(raw_text or "").strip()).strip()
    if not clean:
        clean = str(raw_text or "").strip()
    lines = [ln.strip() for ln in re.split(r"[。\n；;]+", clean) if ln.strip()]
    title = (lines[0][:26] if lines else "会议纪要").strip("：:")
    decisions = [ln for ln in lines if any(k in ln for k in ("决定", "确认", "定下", "拍板", "通过", "同意"))][:4]
    todos = [ln for ln in lines if any(k in ln for k in ("需要", "之前", "周", "明天", "安排", "跟进", "做完", "准备", "对接", "提交"))][:5]
    if not todos and len(lines) > 1:
        todos = lines[1:3]
    summary = "；".join(lines[:3])[:220] or clean[:180]

    if len(clean) >= 20 and llm_gateway.is_llm_ready("primary"):
        res = llm_gateway.chat_completion(
            [
                {
                    "role": "system",
                    "content": '请把这段会议记录或语音转写提炼成大白话纪要，严格输出 JSON：{"title":"简短标题","summary":"80字内核心结论","decisions":["拍板事项1"],"todos":["行动待办1"]}',
                },
                {"role": "user", "content": clean[:3000]},
            ],
            slot="primary",
            temperature=0.3,
            max_tokens=700,
            timeout=25,
        )
        if res.get("ok"):
            parsed = cogmem_gherkin._extract_json_obj(str(res.get("content") or ""))
            if isinstance(parsed, dict) and parsed.get("summary"):
                title = str(parsed.get("title") or title)[:40]
                summary = str(parsed.get("summary") or summary)[:300]
                if isinstance(parsed.get("decisions"), list):
                    decisions = [str(x).strip() for x in parsed["decisions"] if str(x).strip()][:5]
                if isinstance(parsed.get("todos"), list):
                    todos = [str(x).strip() for x in parsed["todos"] if str(x).strip()][:6]

    return {"title": title, "raw_text": clean, "summary": summary, "decisions": decisions, "todos": todos}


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
                rows = conn.execute("SELECT * FROM mod_meeting_notes ORDER BY created_at DESC LIMIT 40").fetchall()
                items = []
                for r in rows:
                    d = dict(r)
                    d["decisions"] = json.loads(d.pop("decisions_json", "[]") or "[]")
                    d["todos"] = json.loads(d.pop("todos_json", "[]") or "[]")
                    items.append(d)
                return 200, {"ok": True, "items": items}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or body.get("raw_text") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请粘贴会议记录或语音转写文字"}
        ext = _extract_meeting(raw)
        mid = "mtg_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    """
                    INSERT INTO mod_meeting_notes(id, title, raw_text, summary, decisions_json, todos_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        ext["title"],
                        ext["raw_text"],
                        ext["summary"],
                        json.dumps(ext["decisions"], ensure_ascii=False),
                        json.dumps(ext["todos"], ensure_ascii=False),
                        ts,
                    ),
                )
                conn.commit()
                return 200, {
                    "ok": True,
                    "meeting": {
                        "id": mid,
                        "title": ext["title"],
                        "summary": ext["summary"],
                        "decisions": ext["decisions"],
                        "todos": ext["todos"],
                        "created_at": ts,
                    },
                }
            finally:
                conn.close()

    def _sync_todos(query, body, user, ctx):
        mid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT todos_json FROM mod_meeting_notes WHERE id = ?", (mid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "纪要不存在"}
                todos = json.loads(str(row["todos_json"] or "[]"))
                from modules.schedule_todos.backend import _quick_create
                added = 0
                for td in todos:
                    _quick_create(conn, str(td))
                    added += 1
                return 200, {"ok": True, "added": added}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/sync-todos", _sync_todos)

    def _summary(conn) -> str:
        _ensure_table(conn)
        rows = conn.execute("SELECT title, summary FROM mod_meeting_notes ORDER BY created_at DESC LIMIT 3").fetchall()
        if not rows:
            return "暂无会议纪要。"
        return "近期会议纪要：" + "；".join(f"《{r['title']}》({r['summary'][:36]})" for r in rows)

    ctx.set_summary_provider(_summary)
