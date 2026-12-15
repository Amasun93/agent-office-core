"""Schedule & Todos Plugin v2.4: Secretary Chat Driver, Calendar Views, Dida365 & Multi-IM/ICS Sync."""

from __future__ import annotations

import base64
import datetime as dt
import html
import json
import re
import secrets
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from core.chat_actions import parse_natural_date_time
from core.db import DB_LOCK, get_db, get_setting, now_str, set_setting

_UA = "AgentOffice-Core/2.4"
_DIDA_AUTH_URL = "https://dida365.com/oauth/authorize"
_DIDA_TOKEN_URL = "https://dida365.com/oauth/token"
_DIDA_API_BASE = "https://api.dida365.com/open/v1"


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mod_schedule_todos (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'todo',
            title TEXT NOT NULL,
            due_date TEXT NOT NULL DEFAULT '',
            due_time TEXT NOT NULL DEFAULT '',
            due_label TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'normal',
            status TEXT NOT NULL DEFAULT 'todo',
            done INTEGER NOT NULL DEFAULT 0,
            owner_alias TEXT NOT NULL DEFAULT '阿秘',
            created_by TEXT NOT NULL DEFAULT 'admin',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS mod_schedule_chat_logs (
            id TEXT PRIMARY KEY,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            actions_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        """
    )
    existing_cols = {
        str(r["name"])
        for r in conn.execute("PRAGMA table_info(mod_schedule_todos)").fetchall()
    }
    extra_cols = [
        ("kind", "TEXT NOT NULL DEFAULT 'todo'"),
        ("due_time", "TEXT NOT NULL DEFAULT ''"),
        ("due_label", "TEXT NOT NULL DEFAULT ''"),
        ("status", "TEXT NOT NULL DEFAULT 'todo'"),
        ("done", "INTEGER NOT NULL DEFAULT 0"),
        ("owner_alias", "TEXT NOT NULL DEFAULT '阿秘'"),
        ("created_by", "TEXT NOT NULL DEFAULT 'admin'"),
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
        ("end_date", "TEXT NOT NULL DEFAULT ''"),
        ("end_time", "TEXT NOT NULL DEFAULT ''"),
        ("all_day", "INTEGER NOT NULL DEFAULT 0"),
        ("category", "TEXT NOT NULL DEFAULT '日常'"),
        ("note", "TEXT NOT NULL DEFAULT ''"),
        ("dida_task_id", "TEXT NOT NULL DEFAULT ''"),
        ("dida_project_id", "TEXT NOT NULL DEFAULT ''"),
        ("dida_etag", "TEXT NOT NULL DEFAULT ''"),
        ("dida_modified_time", "TEXT NOT NULL DEFAULT ''"),
        ("external_uid", "TEXT NOT NULL DEFAULT ''"),
        ("source", "TEXT NOT NULL DEFAULT 'local'"),
    ]
    for col, spec in extra_cols:
        if col not in existing_cols:
            conn.execute(f"ALTER TABLE mod_schedule_todos ADD COLUMN {col} {spec}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mod_sched_status ON mod_schedule_todos(status, due_date)")
    conn.execute("UPDATE mod_schedule_todos SET status = 'done' WHERE done = 1 AND status != 'done'")
    conn.commit()


def _infer_category(text: str) -> str:
    t = str(text or "")
    for cat, kws in (
        ("会议", ("会", "评审", "对齐", "沟通", "电话", "采访")),
        ("客户", ("客户", "交付", "报价", "方案", "签约", "回访", "发货", "寄出")),
        ("学习", ("学习", "论文", "课程", "调研", "看书", "复盘", "资料")),
        ("财务", ("开票", "对账", "付款", "收款", "报销", "预算", "关账")),
        ("生活", ("体检", "家人", "出差", "机票", "酒店", "运动", "休息")),
    ):
        if any(k in t for k in kws):
            return cat
    return "工作"


def _extract_time_hhmm(text: str) -> str:
    m = re.search(r"(\d{1,2})\s*[:：点时]\s*(\d{1,2})?", str(text or ""))
    if not m:
        return ""
    hh = int(m.group(1))
    mm = int(m.group(2) or 0)
    if ("下午" in text or "晚上" in text or "傍晚" in text) and 1 <= hh <= 11:
        hh += 12
    hh = max(0, min(23, hh))
    mm = max(0, min(59, mm))
    return f"{hh:02d}:{mm:02d}"


def _norm_item(r: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(r)
    is_done = d.get("status") == "done" or bool(d.get("done"))
    d["status"] = "done" if is_done else "todo"
    d["done"] = is_done
    d["kind"] = d.get("kind") or ("schedule" if (d.get("due_date") or d.get("due_time")) else "todo")
    d["all_day"] = bool(d.get("all_day"))
    return d


def _list_items(
    conn: sqlite3.Connection,
    *,
    start: str = "",
    end: str = "",
    status: str = "",
    q: str = "",
) -> list[dict[str, Any]]:
    _init_schema(conn)
    sql = "SELECT * FROM mod_schedule_todos WHERE 1=1"
    params: list[Any] = []
    if status in ("todo", "done"):
        sql += " AND status = ?"
        params.append(status)
    if start:
        sql += " AND (due_date = '' OR due_date >= ?)"
        params.append(start)
    if end:
        sql += " AND (due_date = '' OR due_date <= ?)"
        params.append(end)
    rows = conn.execute(
        sql + " ORDER BY CASE WHEN status='todo' THEN 0 ELSE 1 END, CASE WHEN due_date='' THEN 1 ELSE 0 END, due_date ASC, due_time ASC, created_at DESC LIMIT 300",
        params,
    ).fetchall()
    items = [_norm_item(r) for r in rows]
    if q:
        ql = q.lower()
        items = [it for it in items if ql in (it["title"] + " " + it.get("note", "") + " " + it.get("category", "")).lower()]
    return items


def _ensure_tokens(conn: sqlite3.Connection) -> tuple[str, str]:
    ics_tok = get_setting(conn, "sched_ics_token", "")
    if not ics_tok:
        ics_tok = secrets.token_hex(12)
        set_setting(conn, "sched_ics_token", ics_tok)
    hook_tok = get_setting(conn, "sched_hook_token", "")
    if not hook_tok:
        hook_tok = secrets.token_hex(12)
        set_setting(conn, "sched_hook_token", hook_tok)
    conn.commit()
    return ics_tok, hook_tok


def _build_base_url(host: str) -> str:
    clean = str(host or "").strip() or "127.0.0.1:3100"
    scheme = "http" if clean.startswith(("127.", "localhost", "192.168.", "10.")) or ":" in clean else "https"
    return f"{scheme}://{clean}"


def _stats_for_items(items: list[dict[str, Any]]) -> dict[str, int]:
    today = dt.date.today().strftime("%Y-%m-%d")
    week_end = (dt.date.today() + dt.timedelta(days=7)).strftime("%Y-%m-%d")
    pending = [it for it in items if it["status"] == "todo"]
    return {
        "pending": len(pending),
        "done": sum(1 for it in items if it["status"] == "done"),
        "today": sum(1 for it in pending if it.get("due_date") == today),
        "week": sum(1 for it in pending if today <= str(it.get("due_date") or "") <= week_end),
    }


def _dida_request(method: str, url: str, token: str = "", data: Any = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    hdrs = {"User-Agent": _UA, "Accept": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    raw_bytes = None
    if data is not None:
        if isinstance(data, (bytes, bytearray)):
            raw_bytes = bytes(data)
        elif isinstance(data, str):
            raw_bytes = data.encode("utf-8")
        else:
            raw_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=raw_bytes, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(txt) if txt else {}
            except Exception:
                return resp.status, {"raw": txt}
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(txt) if txt else {"error": str(e)}
        except Exception:
            return e.code, {"error": txt or str(e)}
    except Exception as exc:
        return 0, {"error": str(exc)}


def _to_dida_date(due_date: str, due_time: str = "") -> str:
    if not due_date:
        return ""
    hhmm = due_time or "09:00"
    return f"{due_date}T{hhmm}:00+0800"


def _from_dida_date(raw: str) -> tuple[str, str]:
    s = str(raw or "").strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2}))?", s)
    if not m:
        return "", ""
    return m.group(1), m.group(2) or ""


def _create_quick_item(conn: sqlite3.Connection, text: str, *, owner_alias: str = "阿秘", created_by: str = "admin", source: str = "local") -> dict[str, Any]:
    _init_schema(conn)
    clean = str(text or "").strip()
    if not clean:
        return {"ok": False, "error": "日程内容不能为空"}
    dt_info = parse_natural_date_time(clean)
    due_date = str(dt_info.get("date") or "") if dt_info.get("has_date_or_time") else ""
    due_time = str(dt_info.get("time") or "") or _extract_time_hhmm(clean)
    kind = str(dt_info.get("kind") or ("schedule" if (due_date or due_time) else "todo"))
    due_label = f"{due_date} {due_time}".strip() or "待办"
    priority = "high" if any(k in clean for k in ("紧急", "重要", "务必", "优先", "截止")) else "normal"
    title = re.sub(r"^(?:请|帮我|让阿秘|提醒我|安排一下|新建日程|记个待办)[:：\s]*", "", clean).strip() or clean
    sid = "sch_" + secrets.token_hex(5)
    ts = now_str()
    cat = _infer_category(clean)
    conn.execute(
        """
        INSERT INTO mod_schedule_todos(
            id, kind, title, due_date, due_time, due_label, priority, status, done, category, owner_alias, created_by, source, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'todo', 0, ?, ?, ?, ?, ?, ?)
        """,
        (sid, kind, title[:180], due_date, due_time, due_label, priority, cat, owner_alias, created_by, source, ts, ts),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM mod_schedule_todos WHERE id = ?", (sid,)).fetchone()
    return {"ok": True, "item": _norm_item(row)}


def _secretary_handle_turn(conn: sqlite3.Connection, text: str, username: str) -> tuple[str, list[dict[str, Any]]]:
    _init_schema(conn)
    clean = str(text or "").strip()
    actions: list[dict[str, Any]] = []
    badge = "[📋 阿秘（秦秘）日程秘书]"

    all_items = _list_items(conn)
    pending = [it for it in all_items if it["status"] == "todo"]
    today_s = dt.date.today().strftime("%Y-%m-%d")
    week_s = (dt.date.today() + dt.timedelta(days=7)).strftime("%Y-%m-%d")

    # 1. Query / Daily or Weekly Briefing
    if any(k in clean for k in ("有什么", "日程汇总", "今日安排", "今天安排", "本周安排", "看看待办", "查一下", "哪些待办")):
        scope = pending
        scope_lbl = "当前待办"
        if "今天" in clean or "今日" in clean:
            scope = [it for it in pending if it["due_date"] == today_s]
            scope_lbl = f"今日（{today_s}）"
        elif "本周" in clean or "这周" in clean:
            scope = [it for it in pending if today_s <= it["due_date"] <= week_s]
            scope_lbl = "未来 7 天"
        if not scope:
            return f"{badge}\n{scope_lbl}暂时清零，没有未完成安排。需要我帮你新建一条吗？", actions
        lines = [f"{badge}\n为你整理好{scope_lbl}（共 {len(scope)} 项）："]
        for idx, it in enumerate(scope[:8], start=1):
            when = f"{it['due_date']} {it['due_time']}".strip() or it.get("due_label") or "待定时间"
            lines.append(f"{idx}. [{it.get('category','日常')}] {it['title']} · {when}")
        return "\n".join(lines), actions

    # 2. Complete / Done
    if any(k in clean for k in ("完成", "搞定", "做完了", "划掉", "打勾")):
        target_kw = re.sub(r"^(?:把|将|帮我把|帮我)?|(?:标为|标记为|已完成|完成了|搞定了|做完了|划掉|打勾|吧|！|。)", "", clean).strip()
        matched = None
        for it in pending:
            if target_kw and (target_kw in it["title"] or any(w in it["title"] for w in re.split(r"[\s,，]+", target_kw) if len(w) >= 2)):
                matched = it
                break
        if matched:
            conn.execute("UPDATE mod_schedule_todos SET status = 'done', done = 1, updated_at = ? WHERE id = ?", (now_str(), matched["id"]))
            conn.commit()
            actions.append({"type": "done", "id": matched["id"], "title": matched["title"]})
            return f"{badge}\n已把「{matched['title']}」划入已完成列表。", actions
        return f"{badge}\n当前待办里没精准匹配到「{target_kw or clean}」，你可以直接告诉我完整关键词，或在右侧清单点勾选框。", actions

    # 3. Cancel / Delete
    if any(k in clean for k in ("取消", "删掉", "删除")):
        target_kw = re.sub(r"^(?:把|将|帮我)?|(?:取消|删掉|删除|吧|！|。)", "", clean).strip()
        matched = next((it for it in all_items if target_kw and target_kw in it["title"]), None)
        if matched:
            conn.execute("DELETE FROM mod_schedule_todos WHERE id = ?", (matched["id"],))
            conn.commit()
            actions.append({"type": "delete", "id": matched["id"], "title": matched["title"]})
            return f"{badge}\n已取消并移除「{matched['title']}」。", actions

    # 4. Reschedule
    if any(k in clean for k in ("改到", "挪到", "推迟到", "改期到", "延期到")):
        dt_info = parse_natural_date_time(clean)
        new_date = str(dt_info.get("date") or today_s)
        new_time = str(dt_info.get("time") or "") or _extract_time_hhmm(clean)
        new_label = f"{new_date} {new_time}".strip()
        kw_part = re.split(r"改到|挪到|推迟到|改期到|延期到", clean)[0]
        kw_part = re.sub(r"^(?:把|将|帮我把|帮我)\s*", "", kw_part).strip()
        matched = next((it for it in pending if kw_part and kw_part in it["title"]), None)
        if not matched and len(pending) == 1:
            matched = pending[0]
        if matched:
            conn.execute(
                "UPDATE mod_schedule_todos SET due_date = ?, due_time = ?, due_label = ?, updated_at = ? WHERE id = ?",
                (new_date, new_time or matched.get("due_time", ""), new_label, now_str(), matched["id"]),
            )
            conn.commit()
            actions.append({"type": "reschedule", "id": matched["id"], "title": matched["title"], "due_date": new_date})
            return f"{badge}\n已将「{matched['title']}」调整到 {new_date} {new_time or ''}（{new_label}）。".strip(), actions

    # 5. Default: Create Schedule / Todo
    res = _create_quick_item(conn, clean, created_by=username, source="secretary")
    if res.get("ok"):
        it = res["item"]
        actions.append({"type": "create", "id": it["id"], "title": it["title"]})
        when = f"{it['due_date']} {it['due_time']}".strip() or it["due_label"]
        return f"{badge}\n已记入日历：「{it['title']}」\n• 时间：{when}\n• 分类：{it['category']}　• 优先级：{'高优' if it['priority']=='high' else '常规'}\n需要同步到滴答清单或群机器人时，点右上「🔗 同步与订阅」即可。", actions
    return f"{badge}\n没听明白要安排什么事，你可以直接说：“明天下午3点提醒我审方案”。", actions


def _parse_ics_events(ics_text: str) -> list[dict[str, str]]:
    unfolded = re.sub(r"\r?\n[ \t]", "", ics_text or "")
    events: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    for line in unfolded.splitlines():
        s = line.strip()
        if s == "BEGIN:VEVENT":
            cur = {}
        elif s == "END:VEVENT" and cur is not None:
            if cur.get("SUMMARY"):
                events.append(cur)
            cur = None
        elif cur is not None and ":" in s:
            k_raw, v = s.split(":", 1)
            k = k_raw.split(";")[0].upper()
            cur[k] = v.replace("\\n", " ").replace("\\,", ",").strip()
    return events


def render_ics_calendar(token: str) -> tuple[int, str]:
    """Public read-only webcal/ICS feed authenticated by sched_ics_token."""
    with DB_LOCK:
        conn = get_db()
        try:
            _init_schema(conn)
            ics_tok, _ = _ensure_tokens(conn)
            if not token or not secrets.compare_digest(token.strip(), ics_tok):
                return 403, "Invalid calendar subscription token"
            studio_name = get_setting(conn, "studio_name", "我的数字工作室")
            items = _list_items(conn, status="todo")
        finally:
            conn.close()

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{studio_name}//AgentOffice Schedule v2.4//CN",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{studio_name} · 工作日程",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    for it in items:
        d = str(it.get("due_date") or dt.date.today().strftime("%Y-%m-%d")).replace("-", "")
        if len(d) != 8 or not d.isdigit():
            d = dt.date.today().strftime("%Y%m%d")
        t = str(it.get("due_time") or "").replace(":", "")
        summary = str(it["title"]).replace("\n", " ").replace(",", "\\,").replace(";", "\\;")
        note = str(it.get("note") or f"负责：{it.get('owner_alias','阿秘')} · 分类：{it.get('category','日常')}").replace("\n", "\\n")
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{it['id']}@agentoffice.local")
        lines.append(f"DTSTAMP:{dt.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}")
        if len(t) == 4 and t.isdigit() and not it.get("all_day"):
            lines.append(f"DTSTART;TZID=Asia/Shanghai:{d}T{t}00")
            try:
                start_dt = dt.datetime.strptime(d + t, "%Y%m%d%H%M")
                end_dt = start_dt + dt.timedelta(hours=1)
                lines.append(f"DTEND;TZID=Asia/Shanghai:{end_dt.strftime('%Y%m%dT%H%M%S')}")
            except Exception:
                pass
        else:
            lines.append(f"DTSTART;VALUE=DATE:{d}")
        lines.append(f"SUMMARY:{summary}")
        lines.append(f"DESCRIPTION:{note}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return 200, "\r\n".join(lines) + "\r\n"


def handle_public_webhook(token: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Public IM/Shortcut/Zapier webhook for injecting schedule items into AgentOffice."""
    text = str((body or {}).get("text") or (body or {}).get("title") or (body or {}).get("content") or "").strip()
    source = str((body or {}).get("source") or "im_hook").strip()[:24]
    with DB_LOCK:
        conn = get_db()
        try:
            _init_schema(conn)
            _, hook_tok = _ensure_tokens(conn)
            if not token or not secrets.compare_digest(token.strip(), hook_tok):
                return 403, {"ok": False, "error": "Invalid webhook token"}
            if not text:
                return 400, {"ok": False, "error": "Missing text/title in payload"}
            res = _create_quick_item(conn, text, created_by="webhook", source=source)
            return 200, {"ok": True, "item": res.get("item")}
        finally:
            conn.close()


def handle_dida_oauth_callback(query: dict[str, list[str]], host: str) -> tuple[int, str, str]:
    code = (query.get("code") or [""])[0].strip()
    state = (query.get("state") or [""])[0].strip()
    err = (query.get("error") or [""])[0].strip()
    if err:
        return 400, f"<h3>滴答清单授权取消或失败：{html.escape(err)}</h3>", "text/html; charset=utf-8"
    if not code:
        return 400, "<h3>缺少授权 code</h3>", "text/html; charset=utf-8"

    with DB_LOCK:
        conn = get_db()
        try:
            saved_state = get_setting(conn, "sched_dida_oauth_state", "")
            cid = get_setting(conn, "sched_dida_client_id", "")
            csec = get_setting(conn, "sched_dida_client_secret", "")
        finally:
            conn.close()

    if saved_state and state and not secrets.compare_digest(saved_state, state):
        return 403, "<h3>OAuth state 校验失败</h3>", "text/html; charset=utf-8"
    if not cid or not csec:
        return 400, "<h3>请先在工作台填好滴答清单 Client ID 与 Client Secret</h3>", "text/html; charset=utf-8"

    redirect_uri = f"{_build_base_url(host)}/api/ext/schedule_todos/dida/callback"
    basic = base64.b64encode(f"{cid}:{csec}".encode("utf-8")).decode("ascii")
    form = urllib.parse.urlencode(
        {
            "code": code,
            "grant_type": "authorization_code",
            "scope": "tasks:read tasks:write",
            "redirect_uri": redirect_uri,
        }
    )
    st, tok_res = _dida_request(
        "POST",
        _DIDA_TOKEN_URL,
        data=form,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    access_token = str((tok_res or {}).get("access_token") or "").strip()
    if st != 200 or not access_token:
        return 502, f"<h3>换取滴答清单 Token 失败：{html.escape(json.dumps(tok_res, ensure_ascii=False))}</h3>", "text/html; charset=utf-8"

    with DB_LOCK:
        conn = get_db()
        try:
            set_setting(conn, "sched_dida_access_token", access_token)
            set_setting(conn, "sched_dida_oauth_state", "")
            conn.commit()
        finally:
            conn.close()

    body_html = (
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'/>"
        "<body style='font-family:system-ui;padding:36px;text-align:center;color:#0f172a;'>"
        "<h2>✅ 滴答清单已授权连通！</h2>"
        "<p style='color:#64748b;'>可以关闭此窗口并回到工作台挑选同步清单、点击双向同步。</p>"
        "<script>setTimeout(()=>window.close(), 1800);</script></body></html>"
    )
    return 200, body_html, "text/html; charset=utf-8"


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _init_schema(conn)
        finally:
            conn.close()

    def get_items(query, body, user, ctx):
        start = (query.get("start") or [""])[0].strip()
        end = (query.get("end") or [""])[0].strip()
        status = (query.get("status") or [""])[0].strip()
        q = (query.get("q") or [""])[0].strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                all_items = _list_items(conn)
                filtered = _list_items(conn, start=start, end=end, status=status, q=q)
                return 200, {"ok": True, "items": filtered, "stats": _stats_for_items(all_items)}
            finally:
                conn.close()

    def post_quick(query, body, user, ctx):
        text = str((body or {}).get("text") or (body or {}).get("title") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "写一句要安排的事情吧，比如：明天下午3点开会"}
        owner = str((body or {}).get("owner_alias") or "阿秘").strip() or "阿秘"
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                res = _create_quick_item(conn, text, owner_alias=owner, created_by=(user or {}).get("username", "admin"))
                items = _list_items(conn)
                return 200, {"ok": True, "item": res["item"], "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def post_save(query, body, user, ctx):
        b = body or {}
        iid = str(b.get("id") or "").strip()
        title = str(b.get("title") or "").strip()
        if not iid and not title:
            return 400, {"ok": False, "error": "请填写日程标题"}
        due_date = str(b.get("due_date") or "").strip()
        due_time = str(b.get("due_time") or "").strip()
        end_date = str(b.get("end_date") or due_date).strip()
        end_time = str(b.get("end_time") or "").strip()
        all_day = 1 if b.get("all_day") else 0
        priority = "high" if b.get("priority") == "high" else "normal"
        category = str(b.get("category") or _infer_category(title)).strip()[:16] or "日常"
        owner = str(b.get("owner_alias") or "阿秘").strip()[:24] or "阿秘"
        note = str(b.get("note") or "").strip()[:400]
        status = "done" if b.get("status") == "done" else "todo"
        due_label = str(b.get("due_label") or due_date or "待定时间").strip()
        ts = now_str()

        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                if iid:
                    row = conn.execute("SELECT * FROM mod_schedule_todos WHERE id = ?", (iid,)).fetchone()
                    if not row:
                        return 404, {"ok": False, "error": "日程不存在"}
                    conn.execute(
                        """
                        UPDATE mod_schedule_todos
                        SET kind=?, title=?, due_date=?, due_time=?, end_date=?, end_time=?, all_day=?,
                            due_label=?, priority=?, category=?, owner_alias=?, note=?, status=?, done=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            "schedule" if (due_date or due_time) else "todo",
                            title or row["title"],
                            due_date,
                            due_time,
                            end_date,
                            end_time,
                            all_day,
                            due_label,
                            priority,
                            category,
                            owner,
                            note,
                            status,
                            1 if status == "done" else 0,
                            ts,
                            iid,
                        ),
                    )
                else:
                    iid = "sch_" + secrets.token_hex(5)
                    conn.execute(
                        """
                        INSERT INTO mod_schedule_todos(
                            id, kind, title, due_date, due_time, end_date, end_time, all_day,
                            due_label, priority, status, done, category, owner_alias, note, created_by, source, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', ?, ?)
                        """,
                        (
                            iid,
                            "schedule" if (due_date or due_time) else "todo",
                            title[:180],
                            due_date,
                            due_time,
                            end_date,
                            end_time,
                            all_day,
                            due_label,
                            priority,
                            status,
                            1 if status == "done" else 0,
                            category,
                            owner,
                            note,
                            (user or {}).get("username", "admin"),
                            ts,
                            ts,
                        ),
                    )
                conn.commit()
                items = _list_items(conn)
                saved = next((x for x in items if x["id"] == iid), None)
                return 200, {"ok": True, "item": saved, "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def post_toggle(query, body, user, ctx):
        sid = str((body or {}).get("id") or "").strip()
        if not sid:
            return 400, {"ok": False, "error": "缺少 id"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                row = conn.execute("SELECT status FROM mod_schedule_todos WHERE id = ?", (sid,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "条目不存在"}
                nxt = "done" if row["status"] != "done" else "todo"
                conn.execute("UPDATE mod_schedule_todos SET status = ?, done = ?, updated_at = ? WHERE id = ?", (nxt, 1 if nxt == "done" else 0, now_str(), sid))
                conn.commit()
                items = _list_items(conn)
                return 200, {"ok": True, "status": nxt, "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def post_delete(query, body, user, ctx):
        sid = str((body or {}).get("id") or "").strip()
        if not sid:
            return 400, {"ok": False, "error": "缺少 id"}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                conn.execute("DELETE FROM mod_schedule_todos WHERE id = ?", (sid,))
                conn.commit()
                items = _list_items(conn)
                return 200, {"ok": True, "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def get_secretary_history(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                rows = conn.execute("SELECT * FROM mod_schedule_chat_logs ORDER BY created_at ASC LIMIT 60").fetchall()
                msgs = [dict(r) for r in rows]
                return 200, {"ok": True, "messages": msgs}
            finally:
                conn.close()

    def post_secretary_chat(query, body, user, ctx):
        text = str((body or {}).get("text") or (body or {}).get("content") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "和阿秘说一句想安排、改期或查询的事吧"}
        uname = (user or {}).get("username", "admin")
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                ts_u = now_str()
                conn.execute(
                    "INSERT INTO mod_schedule_chat_logs(id, role, content, actions_json, created_at) VALUES (?, 'user', ?, '[]', ?)",
                    ("sc_" + secrets.token_hex(5), text[:500], ts_u),
                )
                reply, actions = _secretary_handle_turn(conn, text, uname)
                conn.execute(
                    "INSERT INTO mod_schedule_chat_logs(id, role, content, actions_json, created_at) VALUES (?, 'secretary', ?, ?, ?)",
                    ("sc_" + secrets.token_hex(5), reply, json.dumps(actions, ensure_ascii=False), now_str()),
                )
                conn.commit()
                rows = conn.execute("SELECT * FROM mod_schedule_chat_logs ORDER BY created_at ASC LIMIT 60").fetchall()
                items = _list_items(conn)
                return 200, {
                    "ok": True,
                    "reply": reply,
                    "actions": actions,
                    "messages": [dict(r) for r in rows],
                    "items": items,
                    "stats": _stats_for_items(items),
                }
            finally:
                conn.close()

    def get_integrations(query, body, user, ctx):
        host = (query.get("_host") or ["127.0.0.1:3100"])[0]
        base = _build_base_url(host)
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                ics_tok, hook_tok = _ensure_tokens(conn)
                cid = get_setting(conn, "sched_dida_client_id", "")
                csec = get_setting(conn, "sched_dida_client_secret", "")
                at = get_setting(conn, "sched_dida_access_token", "")
                return 200, {
                    "ok": True,
                    "dida_connected": bool(at),
                    "dida_client_id": cid,
                    "dida_has_secret": bool(csec),
                    "dida_has_token": bool(at),
                    "dida_target_project_id": get_setting(conn, "sched_dida_target_project_id", ""),
                    "dida_target_project_name": get_setting(conn, "sched_dida_target_project_name", "工作日程"),
                    "dida_last_sync_at": get_setting(conn, "sched_dida_last_sync_at", ""),
                    "dida_last_sync_summary": get_setting(conn, "sched_dida_last_sync_summary", ""),
                    "dida_redirect_uri": f"{base}/api/ext/schedule_todos/dida/callback",
                    "ics_subscribe_url": f"{base}/api/calendar.ics?token={ics_tok}",
                    "hook_url": f"{base}/api/hooks/schedule?token={hook_tok}",
                    "external_ics_url": get_setting(conn, "sched_external_ics_url", ""),
                    "im_webhook_url": get_setting(conn, "sched_im_webhook_url", ""),
                }
            finally:
                conn.close()

    def post_integrations(query, body, user, ctx):
        b = body or {}
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                _ensure_tokens(conn)
                mapping = {
                    "dida_client_id": "sched_dida_client_id",
                    "dida_client_secret": "sched_dida_client_secret",
                    "dida_access_token": "sched_dida_access_token",
                    "dida_target_project_id": "sched_dida_target_project_id",
                    "dida_target_project_name": "sched_dida_target_project_name",
                    "external_ics_url": "sched_external_ics_url",
                    "im_webhook_url": "sched_im_webhook_url",
                }
                for bk, sk in mapping.items():
                    if bk in b and b[bk] is not None:
                        val = str(b[bk]).strip()
                        if bk in ("dida_client_secret", "dida_access_token") and val == "":
                            continue
                        set_setting(conn, sk, val)
                if b.get("rotate_tokens"):
                    set_setting(conn, "sched_ics_token", secrets.token_hex(12))
                    set_setting(conn, "sched_hook_token", secrets.token_hex(12))
                conn.commit()
            finally:
                conn.close()
        return get_integrations(query, body, user, ctx)

    def get_dida_auth_url(query, body, user, ctx):
        host = (query.get("_host") or ["127.0.0.1:3100"])[0]
        base = _build_base_url(host)
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                cid = get_setting(conn, "sched_dida_client_id", "")
                if not cid:
                    return 400, {"ok": False, "error": "请先保存滴答清单 Client ID"}
                state = secrets.token_hex(10)
                set_setting(conn, "sched_dida_oauth_state", state)
                conn.commit()
            finally:
                conn.close()
        qs = urllib.parse.urlencode(
            {
                "client_id": cid,
                "scope": "tasks:read tasks:write",
                "state": state,
                "redirect_uri": f"{base}/api/ext/schedule_todos/dida/callback",
                "response_type": "code",
            }
        )
        return 200, {"ok": True, "auth_url": f"{_DIDA_AUTH_URL}?{qs}"}

    def get_dida_projects(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                at = get_setting(conn, "sched_dida_access_token", "")
            finally:
                conn.close()
        if not at:
            return 400, {"ok": False, "error": "尚未连接滴答清单，请先完成 OAuth 授权或填入 Token"}
        st, res = _dida_request("GET", f"{_DIDA_API_BASE}/project", token=at)
        if st != 200 or not isinstance(res, list):
            return 502, {"ok": False, "error": f"拉取滴答清单项目失败：{res}"}
        projects = [{"id": str(p.get("id") or ""), "name": str(p.get("name") or "")} for p in res if not p.get("closed")]
        return 200, {"ok": True, "projects": projects}

    def post_dida_sync(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                at = get_setting(conn, "sched_dida_access_token", "")
                pid = get_setting(conn, "sched_dida_target_project_id", "")
                pname = get_setting(conn, "sched_dida_target_project_name", "工作日程")
                local_items = _list_items(conn)
            finally:
                conn.close()
        if not at:
            return 400, {"ok": False, "error": "尚未连接滴答清单"}

        # Ensure target project ID outside lock
        if not pid:
            st_p, plist = _dida_request("GET", f"{_DIDA_API_BASE}/project", token=at)
            if st_p != 200 or not isinstance(plist, list):
                return 502, {"ok": False, "error": f"读取滴答清单列表失败：{plist}"}
            hit = next((p for p in plist if str(p.get("name") or "") == pname), None)
            if hit:
                pid = str(hit["id"])
            elif plist:
                pid = str(plist[0]["id"])
                pname = str(plist[0].get("name") or pname)
            if pid:
                with DB_LOCK:
                    conn = get_db()
                    try:
                        set_setting(conn, "sched_dida_target_project_id", pid)
                        set_setting(conn, "sched_dida_target_project_name", pname)
                        conn.commit()
                    finally:
                        conn.close()
        if not pid:
            return 400, {"ok": False, "error": "未找到可用滴答清单项目，请先在滴答清单建一个列表"}

        st_d, pdata = _dida_request("GET", f"{_DIDA_API_BASE}/project/{pid}/data", token=at)
        if st_d != 200 or not isinstance(pdata, dict):
            return 502, {"ok": False, "error": f"拉取滴答任务失败：{pdata}"}
        remote_tasks = list(pdata.get("tasks") or [])
        remote_by_id = {str(t.get("id")): t for t in remote_tasks if t.get("id")}

        pushed = 0
        pulled = 0
        ts = now_str()

        # Push unlinked local items to Dida outside lock
        created_links: list[tuple[str, str, str]] = []
        for it in local_items:
            if it.get("dida_task_id") or it["status"] == "done":
                continue
            payload: dict[str, Any] = {
                "projectId": pid,
                "title": it["title"],
                "content": it.get("note") or "",
                "priority": 5 if it["priority"] == "high" else 1,
                "isAllDay": bool(it.get("all_day")),
            }
            if it.get("due_date"):
                payload["startDate"] = _to_dida_date(it["due_date"], it.get("due_time") or "09:00")
                payload["dueDate"] = payload["startDate"]
            st_c, created = _dida_request("POST", f"{_DIDA_API_BASE}/task", token=at, data=payload)
            if st_c in (200, 201) and isinstance(created, dict) and created.get("id"):
                created_links.append((it["id"], str(created["id"]), str(created.get("etag") or "")))
                pushed += 1

        # Apply updates & pull remote tasks inside lock
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                for lid, tid, etag in created_links:
                    conn.execute(
                        "UPDATE mod_schedule_todos SET dida_task_id=?, dida_project_id=?, dida_etag=?, updated_at=? WHERE id=?",
                        (tid, pid, etag, ts, lid),
                    )
                local_by_dida = {
                    str(r["dida_task_id"]): dict(r)
                    for r in conn.execute("SELECT * FROM mod_schedule_todos WHERE dida_task_id != ''").fetchall()
                }
                for rt in remote_tasks:
                    rtid = str(rt.get("id") or "")
                    if not rtid:
                        continue
                    r_status = "done" if int(rt.get("status") or 0) == 2 else "todo"
                    r_title = str(rt.get("title") or "").strip() or "滴答事项"
                    r_date, r_time = _from_dida_date(str(rt.get("startDate") or rt.get("dueDate") or ""))
                    if rtid in local_by_dida:
                        lid = local_by_dida[rtid]["id"]
                        conn.execute(
                            "UPDATE mod_schedule_todos SET title=?, status=?, due_date=?, due_time=?, dida_etag=?, updated_at=? WHERE id=?",
                            (r_title, r_status, r_date or local_by_dida[rtid]["due_date"], r_time, str(rt.get("etag") or ""), ts, lid),
                        )
                    elif r_status == "todo":
                        nid = "sch_" + secrets.token_hex(5)
                        conn.execute(
                            """
                            INSERT INTO mod_schedule_todos(
                                id, title, due_date, due_time, due_label, priority, status, category,
                                owner_alias, note, dida_task_id, dida_project_id, dida_etag, created_by, source, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, 'todo', ?, '阿秘', ?, ?, ?, ?, 'dida', 'dida', ?, ?)
                            """,
                            (
                                nid,
                                r_title[:180],
                                r_date,
                                r_time,
                                r_date or "滴答导入",
                                "high" if int(rt.get("priority") or 0) >= 5 else "normal",
                                _infer_category(r_title),
                                str(rt.get("content") or "")[:300],
                                rtid,
                                pid,
                                str(rt.get("etag") or ""),
                                ts,
                                ts,
                            ),
                        )
                        pulled += 1
                summary = f"已推送 {pushed} 条到「{pname}」，拉取新增 {pulled} 条"
                set_setting(conn, "sched_dida_last_sync_at", ts)
                set_setting(conn, "sched_dida_last_sync_summary", summary)
                conn.commit()
                items = _list_items(conn)
                return 200, {"ok": True, "summary": summary, "pushed": pushed, "pulled": pulled, "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def post_ics_pull(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                url = str((body or {}).get("url") or get_setting(conn, "sched_external_ics_url", "")).strip()
            finally:
                conn.close()
        if not url.startswith(("http://", "https://", "webcal://")):
            return 400, {"ok": False, "error": "请填写真实的外部 .ics 订阅链接（http/https/webcal）"}
        fetch_url = "https://" + url[len("webcal://"):] if url.startswith("webcal://") else url
        req = urllib.request.Request(fetch_url, headers={"User-Agent": _UA})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw_ics = resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            return 502, {"ok": False, "error": f"拉取外部日历失败：{exc}"}

        events = _parse_ics_events(raw_ics)
        imported = 0
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _init_schema(conn)
                for ev in events[:120]:
                    uid = ev.get("UID") or f"ics_{abs(hash(ev.get('SUMMARY','') + ev.get('DTSTART','')))}"
                    dt_raw = ev.get("DTSTART", "")
                    m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?", dt_raw)
                    d_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""
                    t_str = f"{m.group(4)}:{m.group(5)}" if m and m.group(4) else ""
                    exists = conn.execute("SELECT id FROM mod_schedule_todos WHERE external_uid = ?", (uid,)).fetchone()
                    if exists:
                        conn.execute(
                            "UPDATE mod_schedule_todos SET title=?, due_date=?, due_time=?, updated_at=? WHERE id=?",
                            (ev["SUMMARY"][:180], d_str, t_str, ts, exists["id"]),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO mod_schedule_todos(
                                id, title, due_date, due_time, due_label, priority, status, category,
                                owner_alias, note, external_uid, created_by, source, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, 'normal', 'todo', ?, '阿秘', ?, ?, 'ics_pull', 'ics', ?, ?)
                            """,
                            (
                                "sch_" + secrets.token_hex(5),
                                ev["SUMMARY"][:180],
                                d_str,
                                t_str,
                                d_str or "外部日历",
                                _infer_category(ev["SUMMARY"]),
                                str(ev.get("DESCRIPTION") or "")[:300],
                                uid,
                                ts,
                                ts,
                            ),
                        )
                        imported += 1
                conn.commit()
                items = _list_items(conn)
                return 200, {"ok": True, "imported": imported, "total_parsed": len(events), "items": items, "stats": _stats_for_items(items)}
            finally:
                conn.close()

    def post_im_push_brief(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                webhook = str((body or {}).get("webhook_url") or get_setting(conn, "sched_im_webhook_url", "")).strip()
                studio = get_setting(conn, "studio_name", "我的数字工作室")
                items = [it for it in _list_items(conn, status="todo")][:10]
            finally:
                conn.close()
        if not webhook.startswith(("http://", "https://")):
            return 400, {"ok": False, "error": "请先填写飞书 / 钉钉 / 企业微信自定义机器人 Webhook 地址"}
        today_s = dt.date.today().strftime("%Y-%m-%d")
        lines = [f"📅 {studio} · 今日日程简报（{today_s}）"]
        if not items:
            lines.append("当前暂无待办日程，祝工作顺心！")
        else:
            for i, it in enumerate(items[:8], start=1):
                when = f"{it.get('due_date','')} {it.get('due_time','')}".strip() or it.get("due_label") or "待定"
                lines.append(f"{i}. {it['title']}（{when}）")
        msg = "\n".join(lines)

        # Detect DingTalk / Feishu / WeCom JSON schema cleanly
        if "feishu.cn" in webhook or "larksuite" in webhook:
            payload = {"msg_type": "text", "content": {"text": msg}}
        elif "qyapi.weixin.qq.com" in webhook:
            payload = {"msgtype": "text", "text": {"content": msg}}
        else:
            payload = {"msgtype": "text", "text": {"content": msg}}

        st, res = _dida_request("POST", webhook, data=payload)
        if st in (200, 201, 204):
            return 200, {"ok": True, "message": "已向群机器人发送今日日程简报", "response": res}
        return 502, {"ok": False, "error": f"推送失败（HTTP {st}）：{res}"}

    def summary(conn: sqlite3.Connection) -> str:
        items = _list_items(conn, status="todo")
        if not items:
            return "暂无待办日程"
        top = "; ".join(f"{x['title']}({x['due_date'] or x['due_label']})" for x in items[:5])
        return f"待办共 {len(items)} 项：{top}"

    def mcp_add(args: dict[str, Any]) -> dict[str, Any]:
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                return _create_quick_item(conn, str((args or {}).get("text") or ""), source="mcp")
            finally:
                conn.close()

    ctx.route("GET", "/items", get_items)
    ctx.route("POST", "/quick", post_quick)
    ctx.route("POST", "/save", post_save)
    ctx.route("POST", "/toggle", post_toggle)
    ctx.route("POST", "/delete", post_delete)
    ctx.route("GET", "/secretary-history", get_secretary_history)
    ctx.route("POST", "/secretary-chat", post_secretary_chat)
    ctx.route("GET", "/integrations", get_integrations)
    ctx.route("POST", "/integrations", post_integrations)
    ctx.route("GET", "/dida/auth-url", get_dida_auth_url)
    ctx.route("GET", "/dida/projects", get_dida_projects)
    ctx.route("POST", "/dida/sync", post_dida_sync)
    ctx.route("POST", "/ics/pull", post_ics_pull)
    ctx.route("POST", "/im-push-brief", post_im_push_brief)
    ctx.set_summary_provider(summary)
    ctx.register_tool(
        name="schedule_add_quick",
        description="添加一条自然语言日程或待办到日历面板（自动识别日期时间）。",
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "例如：明天下午3点开客户沟通会"}},
            "required": ["text"],
        },
        handler=mcp_add,
    )
