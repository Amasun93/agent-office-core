"""AgentOffice Core · Lightweight HTTP Server, REST API & Standard MCP Server."""

from __future__ import annotations

import argparse
import http.cookies
import json
import mimetypes
import os
import posixpath
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from core import (
    cogmem_gherkin,
    cyber_office,
    db,
    hr_workforce,
    im_collab,
    llm_gateway,
)
from core.plugin_loader import PluginManager

WEB_DIR = os.path.join(BASE_DIR, "web")
STATIC_DIR = os.path.join(WEB_DIR, "static")

PLUGIN_MANAGER = PluginManager()


def _get_git_sha() -> str:
    try:
        r = subprocess.run(
            ["git", "-C", BASE_DIR, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        return str(r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def bootstrap_system() -> None:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            db.init_core_schema(conn)
            cogmem_gherkin.init_cogmem_schema(conn)
            hr_workforce.init_hr_schema(conn)
            im_collab.init_im_schema(conn)
            cyber_office.init_office_schema(conn)
            hr_workforce.bootstrap_core_employees(conn)
        finally:
            conn.close()
    PLUGIN_MANAGER.discover_and_load()


def _start_optional_lounge_scheduler() -> None:
    def _loop() -> None:
        while True:
            time.sleep(1800)  # Check every 30 min; only triggers when lounge_mode == 'low_freq'
            try:
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        mode = db.get_setting(conn, "lounge_mode", "manual")
                    finally:
                        conn.close()
                if mode == "low_freq":
                    cyber_office.trigger_lounge_dialogue()
            except Exception:
                pass

    t = threading.Thread(target=_loop, name="aoc_lounge_sched", daemon=True)
    t.start()


def _build_builtin_mcp_tools() -> list[dict[str, Any]]:
    def _t_list_employees(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                emps = hr_workforce.list_employees(conn, include_archived=False)
                return {
                    "ok": True,
                    "count": len(emps),
                    "employees": [
                        {
                            "id": e["id"],
                            "alias": e["alias"],
                            "real_name": e["real_name"],
                            "title": e["title"],
                            "department": e["department_name"],
                            "memory_count": e["memory_count"],
                        }
                        for e in emps
                    ],
                }
            finally:
                conn.close()

    def _t_load_employee(args: dict[str, Any]) -> dict[str, Any]:
        q = str(args.get("employee") or "").strip()
        task = str(args.get("query") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                emp = hr_workforce.get_employee(conn, q)
                if not emp:
                    return {"ok": False, "error": f"未找到数字员工: {q}"}
                rec = cogmem_gherkin.recall_cognition(conn, emp["id"], task or emp["title"], max_items=8)
                return {
                    "ok": True,
                    "badge_header": f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {rec['total_active_count']} 条记忆]",
                    "employee": emp,
                    "total_active_memories": rec["total_active_count"],
                    "recalled_gherkin": rec["prompt_block"],
                }
            finally:
                conn.close()

    def _t_route_task(args: dict[str, Any]) -> dict[str, Any]:
        task = str(args.get("task") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                res = hr_workforce.route_task(conn, task)
                emp = res.get("employee")
                if not emp:
                    return {"ok": False, "error": "无可用数字员工"}
                rec = cogmem_gherkin.recall_cognition(conn, emp["id"], task, max_items=6)
                return {
                    "ok": True,
                    "matched_keywords": res["matched_keywords"],
                    "fallback_to_secretary": res["fallback_to_secretary"],
                    "employee": {"id": emp["id"], "alias": emp["alias"], "title": emp["title"]},
                    "recalled_gherkin": rec["prompt_block"],
                }
            finally:
                conn.close()

    def _t_remember_encounter(args: dict[str, Any]) -> dict[str, Any]:
        q = str(args.get("employee") or "").strip()
        title = str(args.get("title") or "").strip()
        raw_text = str(args.get("content") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                emp = hr_workforce.get_employee(conn, q)
                if not emp:
                    return {"ok": False, "error": f"未找到数字员工: {q}"}
                enc = cogmem_gherkin.capture_encounter(
                    conn,
                    agent_id=emp["id"],
                    title=title or raw_text[:30],
                    raw_text=raw_text,
                    source_type="mcp_capture",
                )
                return {"ok": True, "employee": emp["alias"], "encounter": enc}
            finally:
                conn.close()

    def _t_distill(args: dict[str, Any]) -> dict[str, Any]:
        q = str(args.get("employee") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                emp = hr_workforce.get_employee(conn, q)
                if not emp:
                    return {"ok": False, "error": f"未找到数字员工: {q}"}
                return cogmem_gherkin.reflect_and_distill(conn, emp["id"], allow_llm=True)
            finally:
                conn.close()

    def _t_create_ticket(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return im_collab.create_handoff_ticket(
                    conn,
                    title=str(args.get("title") or ""),
                    from_actor=str(args.get("from_actor") or "mcp"),
                    to_agent_identifier=str(args.get("to_agent") or ""),
                    detail=str(args.get("detail") or ""),
                )
            finally:
                conn.close()

    def _t_onboard_market(args: dict[str, Any]) -> dict[str, Any]:
        tkey = str(args.get("template_key") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return hr_workforce.onboard_from_market(conn, tkey)
            finally:
                conn.close()

    return [
        {
            "name": "list_digital_employees",
            "description": "列出当前在岗数字员工花名册与各自激活记忆总数",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list_employees,
        },
        {
            "name": "load_digital_employee",
            "description": "激活指定数字员工并按任务关键词通过 FTS5 + 概念网扩散检索 Gherkin 长期记忆",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "employee": {"type": "string", "description": "花名或ID，如 阿秘 / 阿招 / 阿报 / 阿课 / 阿论 / 阿模 / 阿闲"},
                    "query": {"type": "string", "description": "当前任务上下文关键词"},
                },
                "required": ["employee"],
            },
            "handler": _t_load_employee,
        },
        {
            "name": "route_task_to_employee",
            "description": "根据自然语言任务描述自动分诊路由到最匹配的数字员工",
            "inputSchema": {
                "type": "object",
                "properties": {"task": {"type": "string", "description": "任务描述"}},
                "required": ["task"],
            },
            "handler": _t_route_task,
        },
        {
            "name": "remember_gherkin_encounter",
            "description": "为指定数字员工捕获一条原始工作经历 (Encounter) 供后续蒸馏",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "employee": {"type": "string"},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["employee", "content"],
            },
            "handler": _t_remember_encounter,
        },
        {
            "name": "distill_employee_memories",
            "description": "将指定员工未整理的工作经历 (Encounter) 蒸馏为 Gherkin 原则或做法",
            "inputSchema": {
                "type": "object",
                "properties": {"employee": {"type": "string"}},
                "required": ["employee"],
            },
            "handler": _t_distill,
        },
        {
            "name": "create_handoff_ticket",
            "description": "创建跨岗位交接工单并推送至赛博办公室与 IM 工单中心",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "to_agent": {"type": "string", "description": "接收员工花名或ID"},
                    "detail": {"type": "string"},
                    "from_actor": {"type": "string"},
                },
                "required": ["title", "to_agent", "detail"],
            },
            "handler": _t_create_ticket,
        },
        {
            "name": "onboard_market_template",
            "description": "从数字人才市场按模板键或花名一键招募数字员工上岗",
            "inputSchema": {
                "type": "object",
                "properties": {"template_key": {"type": "string", "description": "如 mkt_abao / mkt_ake / mkt_alun / mkt_amo / mkt_axian 或花名"}},
                "required": ["template_key"],
            },
            "handler": _t_onboard_market,
        },
    ]


class AgentOfficeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep stdout clean

    def _send_json(self, status: int, data: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, status: int, content: bytes, content_type: str, cache: str = "no-cache") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(content)

    def _send_file(self, filepath: str) -> None:
        if not os.path.isfile(filepath):
            self._send_json(404, {"ok": False, "error": "Not found"})
            return
        ctype, _ = mimetypes.guess_type(filepath)
        if filepath.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif filepath.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif filepath.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        with open(filepath, "rb") as f:
            data = f.read()
        cache = "no-store" if filepath.endswith(".html") else "public, max-age=300"
        self._send_bytes(200, data, ctype, cache=cache)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 4 * 1024 * 1024:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _get_cookie_token(self) -> str:
        raw_cookie = self.headers.get("Cookie") or ""
        if not raw_cookie:
            return ""
        c = http.cookies.SimpleCookie()
        try:
            c.load(raw_cookie)
            if "aoc_session" in c:
                return c["aoc_session"].value
        except Exception:
            pass
        return ""

    def _current_user(self) -> dict[str, Any] | None:
        tok = self._get_cookie_token()
        if not tok:
            return None
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return db.get_user_by_session(conn, tok)
            finally:
                conn.close()

    def _require_auth(self) -> dict[str, Any] | None:
        u = self._current_user()
        if not u:
            self._send_json(401, {"ok": False, "error": "请先登录"})
            return None
        return u

    def _is_https_request(self) -> bool:
        xfp = str(self.headers.get("X-Forwarded-Proto") or "").lower()
        return xfp == "https"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)

        # HTML pages
        if path in ("/", "/index.html"):
            return self._send_file(os.path.join(WEB_DIR, "index.html"))
        if path in ("/im", "/im.html"):
            return self._send_file(os.path.join(WEB_DIR, "im.html"))
        if path in ("/tv", "/tv.html"):
            return self._send_file(os.path.join(WEB_DIR, "tv.html"))
        if path in ("/office", "/office.html"):
            return self._send_file(os.path.join(WEB_DIR, "office.html"))

        # Static assets
        if path.startswith("/static/"):
            rel = posixpath.normpath(path[len("/static/"):]).lstrip("/")
            if ".." in rel.split("/"):
                return self._send_json(403, {"ok": False, "error": "Forbidden"})
            return self._send_file(os.path.join(STATIC_DIR, rel))

        if path == "/api/health":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    sname = db.get_setting(conn, "studio_name", "我的数字工作室")
                    emp_cnt = len(hr_workforce.list_employees(conn, include_archived=False))
                finally:
                    conn.close()
            return self._send_json(
                200,
                {
                    "ok": True,
                    "version": "1.0.0",
                    "studio_name": sname,
                    "active_employees": emp_cnt,
                    "llm_configured": llm_gateway.is_llm_ready("primary"),
                    "plugins_loaded": len(PLUGIN_MANAGER.plugins),
                    "git_sha": _get_git_sha(),
                },
            )

        if path == "/api/auth/me":
            u = self._current_user()
            return self._send_json(200, {"ok": True, "authenticated": bool(u), "user": u})

        # Authenticated routes below
        user = self._require_auth()
        if not user:
            return

        if path == "/api/bootstrap":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    settings = db.get_all_settings(conn)
                    settings.pop("mcp_token", None)
                    employees = hr_workforce.list_employees(conn, include_archived=False)
                    market = hr_workforce.list_market_templates(conn)
                    office = cyber_office.build_office_snapshot(conn)
                    pending_approvals = len(cogmem_gherkin.list_approval_queue(conn, status="pending"))
                    human_msg_cnt = int(
                        conn.execute("SELECT COUNT(*) FROM im_messages WHERE sender_type = 'human'").fetchone()[0]
                    )
                    plugins_list = PLUGIN_MANAGER.list_plugins(conn)
                finally:
                    conn.close()
            step_profile = bool(not user.get("must_change_pwd") or settings.get("studio_name", "我的数字工作室") != "我的数字工作室")
            step_llm = bool(llm_gateway.is_llm_ready("primary"))
            step_hire = len(employees) > 4
            step_chat = human_msg_cnt > 0
            onboarding_progress = {
                "step_profile": step_profile,
                "step_llm": step_llm,
                "step_hire": step_hire,
                "step_chat": step_chat,
                "done_count": sum(1 for x in (step_profile, step_llm, step_hire, step_chat) if x),
            }
            return self._send_json(
                200,
                {
                    "ok": True,
                    "settings": settings,
                    "employees": employees,
                    "market": market,
                    "plugins": plugins_list,
                    "office": office,
                    "pending_approvals": pending_approvals,
                    "onboarding_progress": onboarding_progress,
                },
            )

        if path == "/api/plugins":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "plugins": PLUGIN_MANAGER.list_plugins(conn)})
                finally:
                    conn.close()

        if path == "/api/plugins/toggle":
            pid = str(body.get("plugin_id") or "").strip()
            enabled = bool(body.get("enabled", True))
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = PLUGIN_MANAGER.set_plugin_enabled(conn, pid, enabled)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path.startswith("/api/ext/"):
            rest = path[len("/api/ext/"):]
            parts = rest.split("/", 1)
            pid = parts[0]
            sub = "/" + (parts[1] if len(parts) > 1 else "")
            status, payload, ctype = PLUGIN_MANAGER.dispatch_route("GET", pid, sub, query, {}, user)
            if ctype != "application/json":
                return self._send_bytes(status, str(payload).encode("utf-8"), ctype)
            return self._send_json(status, payload)

        if path == "/api/llm/config":
            cfg = llm_gateway.get_public_llm_config()
            cfg["ok"] = True
            return self._send_json(200, cfg)

        if path == "/api/employees":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "employees": hr_workforce.list_employees(conn)})
                finally:
                    conn.close()

        if path == "/api/market":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "templates": hr_workforce.list_market_templates(conn)})
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/memories"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            "memories": cogmem_gherkin.list_memories(conn, aid),
                            "encounters": cogmem_gherkin.list_encounters(conn, aid),
                            "edges": cogmem_gherkin.list_edges(conn, aid),
                        },
                    )
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/export-template"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    tpl = hr_workforce.export_employee_as_template(conn, aid)
                    if not tpl:
                        return self._send_json(404, {"ok": False, "error": "员工不存在"})
                    return self._send_json(200, {"ok": True, "template": tpl})
                finally:
                    conn.close()

        if path == "/api/approvals":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "items": cogmem_gherkin.list_approval_queue(conn)})
                finally:
                    conn.close()

        if path == "/api/im/rooms":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "rooms": im_collab.list_rooms_for_user(conn, user["username"])})
                finally:
                    conn.close()

        if path == "/api/im/messages":
            rid = str((query.get("room_id") or [""])[0]).strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    ok, msgs, err = im_collab.get_room_messages(conn, rid, user["username"])
                    if not ok:
                        return self._send_json(403, {"ok": False, "error": err})
                    return self._send_json(200, {"ok": True, "messages": msgs})
                finally:
                    conn.close()

        if path == "/api/tickets":
            st_filter = str((query.get("status") or [""])[0]).strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "tickets": im_collab.list_tickets(conn, status=st_filter)})
                finally:
                    conn.close()

        if path == "/api/office/snapshot":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    snap = cyber_office.build_office_snapshot(conn)
                    snap["ok"] = True
                    return self._send_json(200, snap)
                finally:
                    conn.close()

        return self._send_json(404, {"ok": False, "error": f"Unknown GET endpoint: {path}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        body = self._read_json_body()

        # Standard JSON-RPC 2.0 MCP Server (supports local/trusted calls or Bearer token)
        if path == "/mcp":
            return self._handle_mcp(body)

        if path == "/api/auth/login":
            uname = str(body.get("username") or "").strip()
            pwd = str(body.get("password") or "")
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    user = db.authenticate_user(conn, uname, pwd)
                    if not user:
                        return self._send_json(401, {"ok": False, "error": "账号或密码错误"})
                    token = db.create_session(conn, user["id"], user["username"])
                finally:
                    conn.close()
            secure_attr = "; Secure" if self._is_https_request() else ""
            cookie_val = f"aoc_session={token}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax{secure_attr}"
            return self._send_json(200, {"ok": True, "user": user}, extra_headers=[("Set-Cookie", cookie_val)])

        if path == "/api/auth/logout":
            tok = self._get_cookie_token()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    db.revoke_session(conn, tok)
                finally:
                    conn.close()
            return self._send_json(
                200,
                {"ok": True},
                extra_headers=[("Set-Cookie", "aoc_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")],
            )

        user = self._require_auth()
        if not user:
            return

        if path == "/api/auth/presence":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    updated = db.update_user_profile(
                        conn,
                        user["id"],
                        presence_status=body.get("presence_status"),
                        presence_note=body.get("presence_note"),
                    )
                    return self._send_json(200, {"ok": True, "user": updated})
                finally:
                    conn.close()

        if path == "/api/auth/password":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    ok, msg = db.change_user_password(
                        conn, user["id"], str(body.get("old_password") or ""), str(body.get("new_password") or "")
                    )
                    return self._send_json(200 if ok else 400, {"ok": ok, "message": msg, "error": "" if ok else msg})
                finally:
                    conn.close()

        if path == "/api/settings":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    if body.get("studio_name"):
                        db.set_setting(conn, "studio_name", str(body["studio_name"]).strip()[:40])
                    if body.get("lounge_mode") in ("manual", "low_freq", "off"):
                        db.set_setting(conn, "lounge_mode", str(body["lounge_mode"]))
                    if body.get("onboarding_completed") in ("0", "1"):
                        db.set_setting(conn, "onboarding_completed", str(body["onboarding_completed"]))
                    if body.get("onboarding_checklist_dismissed") in ("0", "1"):
                        db.set_setting(conn, "onboarding_checklist_dismissed", str(body["onboarding_checklist_dismissed"]))
                    if body.get("display_name"):
                        db.update_user_profile(conn, user["id"], display_name=str(body["display_name"]))
                    conn.commit()
                    return self._send_json(200, {"ok": True})
                finally:
                    conn.close()

        if path == "/api/llm/config":
            saved = llm_gateway.save_llm_config(body)
            saved["ok"] = True
            return self._send_json(200, saved)

        if path == "/api/llm/test":
            res = llm_gateway.test_provider_connection(
                str(body.get("provider") or "deepseek"),
                api_key_override=str(body.get("api_key") or ""),
                base_url_override=str(body.get("base_url") or ""),
                model_override=str(body.get("model") or ""),
            )
            return self._send_json(200, res)

        if path == "/api/plugins/toggle":
            pid = str(body.get("plugin_id") or "").strip()
            enabled = bool(body.get("enabled", True))
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = PLUGIN_MANAGER.set_plugin_enabled(conn, pid, enabled)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path.startswith("/api/ext/"):
            rest = path[len("/api/ext/"):]
            parts = rest.split("/", 1)
            pid = parts[0]
            sub = "/" + (parts[1] if len(parts) > 1 else "")
            status, payload, _ = PLUGIN_MANAGER.dispatch_route("POST", pid, sub, query, body, user)
            return self._send_json(status, payload)

        if path == "/api/workforce/route":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.route_task(conn, str(body.get("task") or ""))
                    res["ok"] = True
                    return self._send_json(200, res)
                finally:
                    conn.close()

        if path == "/api/workforce/chat-recruit":
            prompt_text = str(body.get("prompt") or "").strip()
            confirm_install = bool(body.get("confirm", False))
            if not prompt_text:
                return self._send_json(400, {"ok": False, "error": "用一句话描述想招的人吧，比如：招个盯快递售后的客服"})
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    existing_aliases = {e["alias"] for e in hr_workforce.list_employees(conn, include_archived=True)}
                finally:
                    conn.close()
            draft = hr_workforce.chat_generate_employee_draft(prompt_text, existing_aliases)
            if not confirm_install:
                return self._send_json(200, {"ok": True, "draft": draft})
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.recruit_custom_employee(
                        conn, draft, actor_username=user["username"], use_llm_polish=False
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/workforce/recruit":
            use_polish = bool(body.get("use_llm_polish", True))
            polished_data = hr_workforce.polish_custom_jd_via_llm(body) if use_polish else {}
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.recruit_custom_employee(
                        conn,
                        body,
                        actor_username=user["username"],
                        use_llm_polish=False,
                        polished_data=polished_data,
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/market/onboard":
            tkey = str(body.get("template_key") or "").strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.onboard_from_market(conn, tkey, actor_username=user["username"])
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/market/onboard-batch":
            tkeys = body.get("template_keys") or []
            if not isinstance(tkeys, list):
                return self._send_json(400, {"ok": False, "error": "template_keys 必须为数组"})
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.onboard_batch_from_market(conn, tkeys, actor_username=user["username"])
                    return self._send_json(200, res)
                finally:
                    conn.close()

        if path == "/api/market/import":
            tpl = body.get("template")
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.import_market_template(conn, tpl, actor_username=user["username"])
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/archive"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.archive_employee(conn, aid)
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/memories"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = cogmem_gherkin.upsert_memory(
                        conn,
                        agent_id=aid,
                        title=str(body.get("title") or "自定义规则"),
                        content=str(body.get("content") or ""),
                        tier=str(body.get("tier") or "procedure"),
                        origin="instance_learned",
                    )
                    return self._send_json(200, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and "/memories/" in path and path.endswith("/deactivate"):
            parts = path.split("/")
            aid, mid = parts[3], parts[5]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = cogmem_gherkin.deactivate_memory(conn, aid, mid)
                    return self._send_json(200, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/encounters"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    enc = cogmem_gherkin.capture_encounter(
                        conn,
                        agent_id=aid,
                        title=str(body.get("title") or "工作经历"),
                        raw_text=str(body.get("raw_text") or ""),
                        source_type=str(body.get("source_type") or "manual_note"),
                    )
                    return self._send_json(200, {"ok": True, "encounter": enc})
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/reflect"):
            aid = path.split("/")[3]
            res = cogmem_gherkin.reflect_and_distill_with_lock(db.DB_LOCK, db.get_db, aid, allow_llm=True)
            return self._send_json(200, res)

        if path.startswith("/api/approvals/") and path.endswith("/decide"):
            qid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = cogmem_gherkin.decide_approval(
                        conn, qid, str(body.get("decision") or "reject"), actor_name=user["username"]
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/im/groups":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    room = im_collab.create_group_room(
                        conn,
                        str(body.get("title") or "协作群"),
                        body.get("members") or [],
                        user["username"],
                    )
                    return self._send_json(200, {"ok": True, "room": room})
                finally:
                    conn.close()

        if path == "/api/im/send":
            res = im_collab.send_chat_and_reply(
                room_id=str(body.get("room_id") or "grp:all-team"),
                user_text=str(body.get("content") or ""),
                username=user["username"],
                display_name=user["display_name"],
                slot=str(body.get("slot") or "primary"),
                plugin_context_fn=PLUGIN_MANAGER.build_agent_plugin_context,
                plugin_manager=PLUGIN_MANAGER,
            )
            return self._send_json(200 if res.get("ok") else 400, res)

        if path == "/api/tickets":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = im_collab.create_handoff_ticket(
                        conn,
                        title=str(body.get("title") or ""),
                        from_actor=user["display_name"],
                        to_agent_identifier=str(body.get("to_agent") or ""),
                        detail=str(body.get("detail") or ""),
                        created_by=user["username"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/tickets/") and path.endswith("/action"):
            tid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = im_collab.act_on_ticket(
                        conn,
                        tid,
                        str(body.get("action") or ""),
                        note=str(body.get("note") or ""),
                        actor=user["display_name"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/office/lounge/trigger":
            res = cyber_office.trigger_lounge_dialogue()
            return self._send_json(200 if res.get("ok") else 400, res)

        return self._send_json(404, {"ok": False, "error": f"Unknown POST endpoint: {path}"})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        body = self._read_json_body()
        user = self._require_auth()
        if not user:
            return
        if path.startswith("/api/employees/"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = hr_workforce.update_employee(conn, aid, body)
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()
        return self._send_json(404, {"ok": False, "error": "Unknown PUT endpoint"})

    def _handle_mcp(self, rpc: dict[str, Any]) -> None:
        req_id = rpc.get("id")
        method = str(rpc.get("method") or "").strip()
        params = rpc.get("params") or {}

        all_tools = _build_builtin_mcp_tools() + PLUGIN_MANAGER.collect_mcp_tools()
        tool_map = {t["name"]: t for t in all_tools}

        if method == "initialize":
            return self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "serverInfo": {"name": "agent-office-core", "version": "1.0.0"},
                        "capabilities": {"tools": {}},
                    },
                },
            )
        if method == "notifications/initialized":
            return self._send_json(200, {"jsonrpc": "2.0", "id": req_id, "result": {}})
        if method == "tools/list":
            listed = [
                {"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                for t in all_tools
            ]
            return self._send_json(200, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": listed}})
        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            tool = tool_map.get(tname)
            if not tool:
                return self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}},
                )
            try:
                out = tool["handler"](targs if isinstance(targs, dict) else {})
                return self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}]},
                    },
                )
            except Exception as exc:
                return self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}},
                )
        return self._send_json(
            200,
            {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}},
        )


def run_server(host: str, port: int) -> None:
    bootstrap_system()
    _start_optional_lounge_scheduler()
    srv = ThreadingHTTPServer((host, port), AgentOfficeHandler)
    print(f"AgentOffice Core v1.0.0 running at http://{host}:{port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AgentOffice Core Server")
    parser.add_argument("--host", default=os.environ.get("AGENT_OFFICE_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AGENT_OFFICE_PORT", "3100")))
    args = parser.parse_args()
    run_server(args.host, args.port)
