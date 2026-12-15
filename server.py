"""AgentOffice Core · Lightweight HTTP Server, REST API & Standard MCP Server."""

from __future__ import annotations

import argparse
import hmac
import http.cookies
import json
import mimetypes
import os
import posixpath
import secrets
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
    auto_review,
    byoa_dispatch,
    capability_hub,
    cogmem_gherkin,
    custom_builder,
    cyber_office,
    db,
    hr_workforce,
    iam_collab,
    im_collab,
    llm_balances,
    llm_gateway,
    mcp_hub,
    work_items,
    org_capabilities,
    shared_inbox,
    studio_os,
    upgrade_manager,
)
from core.plugin_loader import PluginManager

WEB_DIR = os.path.join(BASE_DIR, "web")
STATIC_DIR = os.path.join(WEB_DIR, "static")

PLUGIN_MANAGER = PluginManager()
_ACTIVE_SERVER: ThreadingHTTPServer | None = None


def schedule_graceful_restart(delay_sec: float = 1.0) -> None:
    """Gracefully shut down HTTP server and re-exec updated server process after delay."""
    def _worker() -> None:
        time.sleep(delay_sec)
        try:
            if _ACTIVE_SERVER is not None:
                _ACTIVE_SERVER.shutdown()
                _ACTIVE_SERVER.server_close()
        except Exception:
            pass
        try:
            if os.name == "nt":
                subprocess.Popen([sys.executable, *sys.argv], cwd=db.BASE_DIR)
                os._exit(0)
            else:
                os.execv(sys.executable, [sys.executable, *sys.argv])
        except Exception:
            os._exit(0)

    threading.Thread(target=_worker, name="aoc_graceful_restart", daemon=True).start()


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
            iam_collab.init_iam_schema(conn)
            mcp_hub.init_mcp_hub_schema(conn)
            byoa_dispatch.init_byoa_schema(conn)
            shared_inbox.init_shared_inbox_schema(conn)
            auto_review.init_auto_review_schema(conn)
            cogmem_gherkin.init_cogmem_schema(conn)
            hr_workforce.init_hr_schema(conn)
            im_collab.init_im_schema(conn)
            cyber_office.init_office_schema(conn)
            studio_os.init_studio_os_schema(conn)
            work_items.init_work_items_schema(conn)
            hr_workforce.bootstrap_core_employees(conn)
            org_capabilities.bootstrap_capabilities(conn)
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


def _start_optional_review_scheduler() -> None:
    def _loop() -> None:
        import datetime as _dt
        while True:
            time.sleep(60)
            try:
                now = _dt.datetime.now()
                if now.hour != 22 or now.minute != 30:
                    continue
                today_s = now.strftime("%Y-%m-%d")
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        en = db.get_setting(conn, "auto_review_enabled", "1") == "1"
                        last_d = db.get_setting(conn, "last_auto_review_date", "")
                        if not en or last_d == today_s:
                            continue
                        db.set_setting(conn, "last_auto_review_date", today_s)
                        conn.commit()
                    finally:
                        conn.close()
                auto_review.run_auto_review(allow_llm=True, period_type="daily")
            except Exception:
                pass

    t = threading.Thread(target=_loop, name="aoc_review_sched", daemon=True)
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
                emp_id = emp["id"]
            finally:
                conn.close()
        return cogmem_gherkin.reflect_and_distill_with_lock(db.DB_LOCK, db.get_db, emp_id, allow_llm=True)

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

    def _t_log_changelog(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                entry = studio_os.log_changelog_entry(
                    conn,
                    title=str(args.get("title") or "自定义进化更新"),
                    items=args.get("items") or [str(args.get("summary") or "完成一次工作台自进化")],
                    version=str(args.get("version") or ""),
                    author=str(args.get("author") or "外部AI辅助定制"),
                )
                return {"ok": True, "entry": entry}
            finally:
                conn.close()

    def _t_list_suites(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return {
                    "ok": True,
                    "suites": org_capabilities.list_department_suites(conn, PLUGIN_MANAGER),
                    "workflows": org_capabilities.list_workflows(conn),
                }
            finally:
                conn.close()

    def _t_activate_suite(args: dict[str, Any]) -> dict[str, Any]:
        sid = str(args.get("suite_id") or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return org_capabilities.activate_department_suite(conn, PLUGIN_MANAGER, sid)
            finally:
                conn.close()

    def _t_list_workflows(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                return {"ok": True, "workflows": org_capabilities.list_workflows(conn)}
            finally:
                conn.close()

    def _t_list_workflow_runs(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                runs = org_capabilities.list_workflow_runs(
                    conn,
                    workflow_id=str(args.get("workflow_id") or ""),
                    status=str(args.get("status") or ""),
                    limit=int(args.get("limit") or 30),
                )
                return {"ok": True, "runs": runs}
            finally:
                conn.close()

    def _t_start_workflow_run(args: dict[str, Any]) -> dict[str, Any]:
        return org_capabilities.start_workflow_run(
            PLUGIN_MANAGER,
            str(args.get("workflow_id") or "").strip(),
            title=str(args.get("title") or "").strip(),
            context_note=str(args.get("context_note") or args.get("task") or "").strip(),
            username="mcp",
            display_name="MCP 协同发起",
        )

    def _t_advance_workflow_run(args: dict[str, Any]) -> dict[str, Any]:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                ridx = args.get("reject_to_index")
                return org_capabilities.advance_workflow_run(
                    conn,
                    str(args.get("run_id") or "").strip(),
                    str(args.get("action") or "complete").strip(),
                    note=str(args.get("note") or ""),
                    reject_to_index=int(ridx) if ridx is not None else None,
                    actor_username="mcp",
                    actor_display="MCP 协同推进",
                )
            finally:
                conn.close()

    def _t_get_ai_provider_balances(args: dict[str, Any]) -> dict[str, Any]:
        return llm_balances.get_llm_balances(force_refresh=bool(args.get("refresh", False)))

    def _t_list_work_items(args: dict[str, Any]) -> dict[str, Any]:
        a = args or {}
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                items = work_items.list_work_items(
                    conn,
                    status=str(a.get("status") or "").strip(),
                    q=str(a.get("q") or "").strip(),
                    source=str(a.get("source") or "").strip(),
                    limit=int(a.get("limit") or 50),
                )
                return {"ok": True, "items": items, "counts": work_items.get_counts(conn)}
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
        {
            "name": "log_studio_changelog",
            "description": "写入一条工作台自进化版本说明记录（修改插件、员工、工作流或界面后调用）",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "version": {"type": "string"},
                    "author": {"type": "string"},
                    "items": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["title"],
            },
            "handler": _t_log_changelog,
        },
        {
            "name": "list_department_suites",
            "description": "列出预制部门套件与已成型工作流列表",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list_suites,
        },
        {
            "name": "activate_department_suite",
            "description": "一键开张指定预制部门（配齐员工、配套工作模块与成型工作流）",
            "inputSchema": {
                "type": "object",
                "properties": {"suite_id": {"type": "string", "description": "如 suite_commerce_fin / suite_maker / suite_media / suite_gov_edu"}},
                "required": ["suite_id"],
            },
            "handler": _t_activate_suite,
        },
        {
            "name": "list_workflows",
            "description": "列出所有成型工作流、步骤连线拓扑与同源 SOP 操作手册",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list_workflows,
        },
        {
            "name": "list_workflow_runs",
            "description": "查看正在运行或已完结的业务工作流流转单进度",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "string"},
                    "status": {"type": "string", "description": "running / waiting_approval / completed / cancelled"},
                    "limit": {"type": "integer"},
                },
            },
            "handler": _t_list_workflow_runs,
        },
        {
            "name": "start_workflow_run",
            "description": "按指定工作流发起一条可追踪进度的业务流转单",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "workflow_id": {"type": "string"},
                    "title": {"type": "string"},
                    "context_note": {"type": "string"},
                },
                "required": ["workflow_id"],
            },
            "handler": _t_start_workflow_run,
        },
        {
            "name": "advance_workflow_run",
            "description": "推进、审批放行或打回循环指定工作流流转单（打回会自动记入对应数字员工经验）",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "run_id": {"type": "string"},
                    "action": {"type": "string", "description": "complete / approve / reject / cancel"},
                    "note": {"type": "string"},
                    "reject_to_index": {"type": "integer"},
                },
                "required": ["run_id", "action"],
            },
            "handler": _t_advance_workflow_run,
        },
        {
            "name": "get_ai_provider_balances",
            "description": "查询工作台已配置的各大模型 API 密钥账户余额、可用状态、低余额预警与本台累计 Token 消耗",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "refresh": {"type": "boolean", "description": "是否跳过 5 分钟缓存并实时并发刷新"},
                },
            },
            "handler": _t_get_ai_provider_balances,
        },
        {
            "name": "list_work_items",
            "description": "列出工作台统一工作项推进中枢的任务列表与待拍板/推进中计数",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "waiting_you / running / done / archived / active"},
                    "source": {"type": "string", "description": "chat / ticket / workflow / byoa / manual"},
                    "q": {"type": "string", "description": "按标题、负责人或编号筛选"},
                    "limit": {"type": "integer"},
                },
            },
            "handler": _t_list_work_items,
        },
    ]


_LOGIN_LOCK = threading.Lock()
_LOGIN_FAILS: dict[str, list[float]] = {}
_LOGIN_WINDOW_SEC = 300.0
_LOGIN_MAX_FAILS = 5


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
        cache = "no-store"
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

    def _client_ip(self) -> str:
        xff = str(self.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            return xff.split(",")[0].strip()
        return str((self.client_address or ("127.0.0.1", 0))[0])

    def _is_loopback_request(self) -> bool:
        if self.headers.get("X-Forwarded-For"):
            return False
        ip = str((self.client_address or ("", 0))[0])
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _extract_bearer_token(self, query: dict[str, list[str]]) -> str:
        auth_hdr = str(self.headers.get("Authorization") or "").strip()
        if auth_hdr.lower().startswith("bearer "):
            return auth_hdr[7:].strip()
        if self.headers.get("X-MCP-Token"):
            return str(self.headers.get("X-MCP-Token") or "").strip()
        return str((query.get("token") or [""])[0]).strip()

    def _require_byoa_actor(self, query: dict[str, list[str]]) -> dict[str, Any] | None:
        u = self._current_user()
        if u:
            return {"username": u["username"], "role": u["role"], "display_name": u["display_name"]}
        tok = self._extract_bearer_token(query)
        if tok:
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    auth = mcp_hub.authenticate_mcp_token(conn, tok)
                finally:
                    conn.close()
            if auth and ("byoa" in auth.get("scopes", set()) or "admin" in auth.get("scopes", set())):
                return {"username": auth["username"], "role": auth["role"], "display_name": auth["label"]}
        self._send_json(401, {"ok": False, "error": "需要登录态或具备 BYOA 权限的 Bearer Token"})
        return None

    def _build_mcp_client_info(self, conn, username: str = "admin") -> dict[str, Any]:
        host = str(self.headers.get("Host") or "127.0.0.1:3100").strip()
        scheme = "https" if self._is_https_request() else "http"
        mcp_url = f"{scheme}://{host}/mcp"
        byoa_script_url = f"{scheme}://{host}/api/byoa/script"
        mcp_token = iam_collab.ensure_user_mcp_token(conn, username)
        allow_local = db.get_setting(conn, "mcp_allow_local_notoken", "1") == "1"
        cfg_obj = {
            "mcpServers": {
                "agent-office-core": {
                    "serverUrl": mcp_url,
                    "headers": {
                        "Authorization": f"Bearer {mcp_token}",
                    },
                }
            }
        }
        ai_setup_prompt = (
            f"请帮我把我电脑上的 AI 客户端连接到我的数字工作室：\n"
            f"1. 将以下 MCP Server 配置写入我的 MCP 配置文件：\n{json.dumps(cfg_obj, ensure_ascii=False, indent=2)}\n"
            f"2. 连接成功后调用 `list_digital_employees` 验证连通；\n"
            f"3. 如需把这台电脑绑定为 24 小时可跨端派活的 BYOA 算力节点，请运行：\n"
            f"`python scripts/byoa_agent.py --server {scheme}://{host} --token {mcp_token} --device-id home-pc --name 我的主力电脑`"
        )
        byoa_ai_setup_prompt = (
            f"请帮我把这台电脑接入我的数字工作室「BYOA 本机算力中心」({scheme}://{host})，让我手机或外网随时能给这台电脑派活：\n\n"
            f"1. 先检查当前目录是否已有 `scripts/byoa_agent.py`；如果没有，请执行以下命令从我的工作台安全下载最新节点脚本：\n"
            f"   curl -fsSL -H \"Authorization: Bearer {mcp_token}\" \"{byoa_script_url}\" -o byoa_agent.py\n"
            f"2. 运行本机环境体检（查看这台电脑装了哪些可直接执行任务的 AI 引擎）：\n"
            f"   python3 byoa_agent.py --detect  （Windows 若无 python3 请改用 python）\n"
            f"3. 按体检结果帮我选最合适的运行模式并解释给我听：\n"
            f"   - 若有 `codex` / `claude` / `vecli` CLI，可直接使用订阅或 Coding Plan 额度，传 `--runner codex` / `claude` / `vecli`（或默认 `auto`）；\n"
            f"   - 若是 Mac mini 等本机已开启 Ollama，传 `--runner ollama` 走本地免费算力；\n"
            f"   - 若只有国产大模型 API Key，可设置环境变量 `BYOA_LLM_BASE_URL` 与 `BYOA_LLM_API_KEY` 后走 `--runner openai_env`；\n"
            f"   - 注意：普通豆包网页版/App 没有命令行接口，不支持无头拉取执行；如要走字节系推荐改用火山方舟 Coding Plan（`vecli`/`codex`）或搭配 TRAE CN 接 MCP；仅看本机目录/文件回执也可直接用 `--runner builtin`。\n"
            f"4. 先跑一次单次自检验证连通：`python3 byoa_agent.py --server {scheme}://{host} --token {mcp_token} --device-id my-computer --name 我的电脑 --workspace . --once`\n"
            f"5. 确认工作台显示绿灯在线后，再询问我是否需要帮我设成后台常驻或开机自启（Mac 用 launchd / 后台 nohup，Windows 用计划任务）。\n\n"
            f"（附：如你的 AI 客户端支持 MCP，也可顺手接入工作台：\n{json.dumps(cfg_obj, ensure_ascii=False, indent=2)}）"
        )
        return {
            "ok": True,
            "mcp_url": mcp_url,
            "byoa_script_url": byoa_script_url,
            "mcp_token": mcp_token,
            "allow_local_notoken": allow_local,
            "config_json": json.dumps(cfg_obj, ensure_ascii=False, indent=2),
            "ai_setup_prompt": ai_setup_prompt,
            "byoa_ai_setup_prompt": byoa_ai_setup_prompt,
            "doctor_cmd": f"python scripts/doctor.py --url {scheme}://{host} --mcp-token {mcp_token}",
            "byoa_cmd": f"python scripts/byoa_agent.py --server {scheme}://{host} --token {mcp_token} --device-id my-computer --name 我的电脑",
        }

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
                    "version": studio_os.APP_VERSION,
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

        if path == "/api/calendar.ics":
            from modules.schedule_todos import backend as sched_mod
            tok = str((query.get("token") or [""])[0]).strip()
            st, body_txt = sched_mod.render_ics_calendar(tok)
            if st != 200:
                return self._send_bytes(st, body_txt.encode("utf-8"), "text/plain; charset=utf-8")
            return self._send_bytes(200, body_txt.encode("utf-8"), "text/calendar; charset=utf-8")

        if path == "/api/ext/schedule_todos/dida/callback":
            from modules.schedule_todos import backend as sched_mod
            st, html_txt, ctype = sched_mod.handle_dida_oauth_callback(query, self.headers.get("Host") or "127.0.0.1:3100")
            return self._send_bytes(st, html_txt.encode("utf-8"), ctype)

        # Authenticated routes below
        if path == "/api/hooks/schedule":
            from modules.schedule_todos import backend as sched_mod
            tok = str((query.get("token") or [""])[0] or self.headers.get("X-Hook-Token") or "").strip()
            st, res = sched_mod.handle_public_webhook(tok, body)
            return self._send_json(st, res)

        if path == "/api/byoa/script":
            actor = self._require_byoa_actor(query)
            if not actor:
                return
            script_path = os.path.join(BASE_DIR, "scripts", "byoa_agent.py")
            if not os.path.isfile(script_path):
                return self._send_json(404, {"ok": False, "error": "byoa_agent.py 不存在"})
            with open(script_path, "rb") as sf:
                raw_script = sf.read()
            return self._send_bytes(200, raw_script, "text/x-python; charset=utf-8")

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
                    departments = org_capabilities.list_department_suites(conn, PLUGIN_MANAGER)
                    office_tree = org_capabilities.build_sidebar_office_tree(conn, PLUGIN_MANAGER)
                    workflows = org_capabilities.list_workflows(conn)
                    workflow_runs = org_capabilities.list_workflow_runs(conn, limit=25)
                    changelog_info = studio_os.list_changelog(conn, limit=5)
                    cached_upg = upgrade_manager.get_cached_check(conn)
                    chat_engines = byoa_dispatch.build_chat_engine_catalog(conn)
                    work_counts = work_items.get_counts(conn)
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
                    "app_version": f"v{studio_os.APP_VERSION}",
                    "latest_version": changelog_info["latest_version"],
                    "has_upstream_update": bool(cached_upg.get("has_update")),
                    "settings": settings,
                    "employees": employees,
                    "market": market,
                    "plugins": plugins_list,
                    "departments": departments,
                    "office_tree": office_tree,
                    "workflows": workflows,
                    "workflow_runs": workflow_runs,
                    "office": office,
                    "pending_approvals": pending_approvals,
                    "onboarding_progress": onboarding_progress,
                    "chat_engines": chat_engines,
                    "work_counts": work_counts,
                    "public_default_pwd_risk": bool(user.get("must_change_pwd") and not self._is_loopback_request()),
                },
            )

        if path == "/api/chat/engines":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, byoa_dispatch.build_chat_engine_catalog(conn))
                finally:
                    conn.close()

        if path == "/api/departments":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            "departments": org_capabilities.list_department_suites(conn, PLUGIN_MANAGER),
                            "office_tree": org_capabilities.build_sidebar_office_tree(conn, PLUGIN_MANAGER),
                        },
                    )
                finally:
                    conn.close()

        if path == "/api/workflows":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            "workflows": org_capabilities.list_workflows(conn),
                            "workflow_runs": org_capabilities.list_workflow_runs(conn, limit=30),
                        },
                    )
                finally:
                    conn.close()

        if path == "/api/work-items":
            st = (query.get("status") or [""])[0].strip()
            q_txt = (query.get("q") or [""])[0].strip()
            src = (query.get("source") or [""])[0].strip()
            lim = int((query.get("limit") or ["80"])[0] or 80)
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            "items": work_items.list_work_items(conn, status=st, q=q_txt, source=src, limit=lim),
                            "counts": work_items.get_counts(conn),
                        },
                    )
                finally:
                    conn.close()

        if path.startswith("/api/work-items/"):
            wk_id = unquote(path.split("/")[3] if len(path.split("/")) > 3 else "").strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    item = work_items.get_detail(conn, wk_id)
                    if not item:
                        return self._send_json(404, {"ok": False, "error": "工作项不存在"})
                    return self._send_json(200, {"ok": True, "work_item": item})
                finally:
                    conn.close()

        if path == "/api/workflow-runs":
            wf_filter = str((query.get("workflow_id") or [""])[0]).strip()
            st_filter = str((query.get("status") or [""])[0]).strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "runs": org_capabilities.list_workflow_runs(conn, workflow_id=wf_filter, status=st_filter)})
                finally:
                    conn.close()

        if path == "/api/changelog":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    data = studio_os.list_changelog(conn)
                    data["ok"] = True
                    return self._send_json(200, data)
                finally:
                    conn.close()

        if path == "/api/deploy-captain/info":
            return self._send_json(200, studio_os.get_deploy_captain_info(self.headers.get("Host") or ""))

        if path == "/api/mcp/client-config":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, self._build_mcp_client_info(conn, user["username"]))
                finally:
                    conn.close()

        if path == "/api/mcp/overview":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    info = self._build_mcp_client_info(conn, user["username"])
                    info["scoped_keys"] = mcp_hub.list_scoped_mcp_keys(conn)
                    info["logs"] = mcp_hub.list_mcp_call_logs(conn, limit=50)
                    return self._send_json(200, info)
                finally:
                    conn.close()

        if path == "/api/byoa/overview":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    info = self._build_mcp_client_info(conn, user["username"])
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            "devices": byoa_dispatch.list_devices(conn),
                            "dispatches": byoa_dispatch.list_dispatches(conn, limit=40),
                            "strategy": byoa_dispatch.get_engine_strategy(conn),
                            "byoa_cmd": info["byoa_cmd"],
                            "byoa_script_url": info["byoa_script_url"],
                            "mcp_token": info["mcp_token"],
                            "ai_setup_prompt": info["ai_setup_prompt"],
                            "byoa_ai_setup_prompt": info["byoa_ai_setup_prompt"],
                        },
                    )
                finally:
                    conn.close()

        if path == "/api/inbox/items":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "items": shared_inbox.list_inbox_files(conn)})
                finally:
                    conn.close()

        if path.startswith("/api/inbox/download/"):
            iid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    item, fp = shared_inbox.get_inbox_file_for_download(conn, iid)
                finally:
                    conn.close()
            if not item or not fp:
                return self._send_json(404, {"ok": False, "error": "文件不存在或已到期自动清理"})
            with open(fp, "rb") as f:
                raw = f.read()
            from urllib.parse import quote as _urlquote
            disp_name = _urlquote(str(item["filename"]))
            self.send_response(200)
            self.send_header("Content-Type", str(item["mime_type"] or "application/octet-stream"))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{disp_name}")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/reviews/overview":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, auto_review.list_reviews_overview(conn))
                finally:
                    conn.close()

        if path == "/api/briefing/morning":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, auto_review.build_morning_briefing(conn, PLUGIN_MANAGER))
                finally:
                    conn.close()

        if path == "/api/users":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "users": iam_collab.list_users(conn)})
                finally:
                    conn.close()

        if path == "/api/capabilities/config":
            return self._send_json(200, capability_hub.get_public_capabilities_config(include_usage=True))

        if path == "/api/upgrade/status":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    out = studio_os.get_upgrade_and_addon_status(conn, PLUGIN_MANAGER)
                    out["personalizations"] = upgrade_manager.scan_user_personalizations(conn, PLUGIN_MANAGER)
                    out["cached_check"] = upgrade_manager.get_cached_check(conn)
                    out["upgrade_proxy_url"] = db.get_setting(conn, "upgrade_proxy_url", "")
                    out["backups"] = upgrade_manager.list_upgrade_backups()
                    return self._send_json(200, out)
                finally:
                    conn.close()

        if path == "/api/wishes":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "wishes": studio_os.list_wishes(conn)})
                finally:
                    conn.close()

        if path == "/api/search":
            q = str((query.get("q") or [""])[0]).strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, studio_os.global_search(conn, PLUGIN_MANAGER, q))
                finally:
                    conn.close()

        if path == "/api/backup/export":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    snap = studio_os.export_studio_backup(conn)
                finally:
                    conn.close()
            if (query.get("download") or ["0"])[0] == "1":
                raw = json.dumps(snap, ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="agent-office-backup.json"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            return self._send_json(200, {"ok": True, "backup": snap})

        if path.startswith("/api/employees/") and path.endswith("/capabilities"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.get_employee_capabilities(conn, PLUGIN_MANAGER, aid)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/recommendations"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    recs = org_capabilities.get_employee_recommendations(conn, PLUGIN_MANAGER, aid)
                    recs["ok"] = True
                    return self._send_json(200, recs)
                finally:
                    conn.close()

        if path == "/api/plugins":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, {"ok": True, "plugins": PLUGIN_MANAGER.list_plugins(conn)})
                finally:
                    conn.close()

        if path.startswith("/api/ext/"):
            rest = path[len("/api/ext/"):]
            parts = rest.split("/", 1)
            pid = parts[0]
            sub = "/" + (parts[1] if len(parts) > 1 else "")
            q_with_host = dict(query)
            q_with_host["_host"] = [self.headers.get("Host") or "127.0.0.1:3100"]
            status, payload, ctype = PLUGIN_MANAGER.dispatch_route("GET", pid, sub, q_with_host, {}, user)
            if ctype != "application/json":
                return self._send_bytes(status, str(payload).encode("utf-8"), ctype)
            return self._send_json(status, payload)

        if path == "/api/llm/config":
            cfg = llm_gateway.get_public_llm_config()
            cfg["ok"] = True
            return self._send_json(200, cfg)

        if path == "/api/llm/balances":
            force_refresh = str((query.get("refresh") or ["0"])[0]).strip().lower() in ("1", "true", "yes")
            return self._send_json(200, llm_balances.get_llm_balances(force_refresh=force_refresh))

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

        # Binary or JSON upload for Cross-Device File Drop Box (before _read_json_body cap)
        if path == "/api/inbox/upload":
            user = self._require_auth()
            if not user:
                return
            ctype = str(self.headers.get("Content-Type") or "").lower()
            length = int(self.headers.get("Content-Length") or 0)
            if length > shared_inbox.MAX_FILE_BYTES + 1024 * 1024:
                return self._send_json(413, {"ok": False, "error": "单个文件不能超过 35 MB"})
            if "application/json" in ctype:
                b = self._read_json_body()
                fname = str(b.get("filename") or "upload.txt")
                if b.get("content_base64"):
                    import base64
                    raw = base64.b64decode(str(b["content_base64"]))
                else:
                    raw = str(b.get("content_text") or "").encode("utf-8")
                title = str(b.get("title") or "")
                note = str(b.get("note") or "")
                ttl_days = int(b.get("ttl_days") or 14)
            else:
                raw = self.rfile.read(length) if length > 0 else b""
                fname = unquote(str(self.headers.get("X-Filename") or (query.get("filename") or ["upload.bin"])[0]))
                title = unquote(str((query.get("title") or [""])[0]))
                note = unquote(str((query.get("note") or [""])[0]))
                ttl_days = int((query.get("ttl_days") or ["14"])[0] or 14)
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = shared_inbox.save_inbox_file(
                        conn,
                        filename=fname,
                        raw_bytes=raw,
                        sender_username=user["username"],
                        sender_name=user["display_name"],
                        title=title,
                        note=note,
                        ttl_days=ttl_days,
                        source="web",
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        body = self._read_json_body()

        # Standard JSON-RPC 2.0 MCP Server (supports master key, personal member keys, & scoped sub-keys)
        if path == "/mcp":
            tok = self._extract_bearer_token(query)
            req_id = body.get("id")
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    allow_local = db.get_setting(conn, "mcp_allow_local_notoken", "1") == "1"
                    mcp_auth = mcp_hub.authenticate_mcp_token(conn, tok) if tok else None
                finally:
                    conn.close()

            if tok:
                if not mcp_auth:
                    return self._send_json(
                        401,
                        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32001, "message": "Invalid MCP Bearer token"}},
                    )
            else:
                if self._is_loopback_request() and allow_local:
                    mcp_auth = {
                        "valid": True,
                        "label": "本机直连",
                        "username": "admin",
                        "role": "super_admin",
                        "scopes": {"read", "write", "byoa", "admin"},
                    }
                else:
                    return self._send_json(
                        401,
                        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32001, "message": "MCP Bearer token required for remote access"}},
                    )
            return self._handle_mcp(body, mcp_auth=mcp_auth, client_ip=self._client_ip())

        # BYOA Node endpoints (allow session cookie OR valid Bearer token with byoa scope)
        if path in ("/api/byoa/register", "/api/byoa/poll", "/api/byoa/complete"):
            actor = self._require_byoa_actor(query)
            if not actor:
                return
            if path == "/api/byoa/register":
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        res = byoa_dispatch.bind_device(
                            conn,
                            device_id=str(body.get("device_id") or ""),
                            device_name=str(body.get("device_name") or ""),
                            owner_username=actor["username"],
                            device_role=str(body.get("device_role") or "personal_main"),
                            os_info=str(body.get("os_info") or ""),
                            workspace_path=str(body.get("workspace_path") or ""),
                            runner_mode=str(body.get("runner_mode") or "auto"),
                            capabilities=body.get("capabilities") if isinstance(body.get("capabilities"), list) else None,
                            mark_online=True,
                        )
                        return self._send_json(200 if res.get("ok") else 400, res)
                    finally:
                        conn.close()
            if path == "/api/byoa/poll":
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        res = byoa_dispatch.poll_next_dispatch(
                            conn,
                            device_id=str(body.get("device_id") or ""),
                            owner_username=actor["username"],
                            device_name=str(body.get("device_name") or ""),
                            os_info=str(body.get("os_info") or ""),
                            workspace_path=str(body.get("workspace_path") or ""),
                            runner_mode=str(body.get("runner_mode") or "auto"),
                        )
                        return self._send_json(200 if res.get("ok") else 400, res)
                    finally:
                        conn.close()
            if path == "/api/byoa/complete":
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        res = byoa_dispatch.complete_dispatch(
                            conn,
                            dispatch_id=str(body.get("dispatch_id") or ""),
                            device_id=str(body.get("device_id") or ""),
                            ok=bool(body.get("ok", True)),
                            output_text=str(body.get("output_text") or ""),
                            error_text=str(body.get("error_text") or ""),
                        )
                        return self._send_json(200, res)
                    finally:
                        conn.close()

        if path == "/api/auth/login":
            cip = self._client_ip()
            now_ts = time.time()
            with _LOGIN_LOCK:
                recent = [t for t in _LOGIN_FAILS.get(cip, []) if now_ts - t < _LOGIN_WINDOW_SEC]
                _LOGIN_FAILS[cip] = recent
                if len(recent) >= _LOGIN_MAX_FAILS:
                    return self._send_json(429, {"ok": False, "error": "尝试次数过多，请 5 分钟后再试"})

            uname = str(body.get("username") or "").strip()
            pwd = str(body.get("password") or "")
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    user = db.authenticate_user(conn, uname, pwd)
                    if not user:
                        with _LOGIN_LOCK:
                            _LOGIN_FAILS.setdefault(cip, []).append(now_ts)
                        return self._send_json(401, {"ok": False, "error": "账号或密码错误"})
                    token = db.create_session(conn, user["id"], user["username"])
                finally:
                    conn.close()
            with _LOGIN_LOCK:
                _LOGIN_FAILS.pop(cip, None)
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

        if path == "/api/hooks/schedule":
            from modules.schedule_todos import backend as sched_mod
            tok = str((query.get("token") or [""])[0] or self.headers.get("X-Hook-Token") or "").strip()
            st, res = sched_mod.handle_public_webhook(tok, body)
            return self._send_json(st, res)

        if path == "/api/byoa/script":
            actor = self._require_byoa_actor(query)
            if not actor:
                return
            script_path = os.path.join(BASE_DIR, "scripts", "byoa_agent.py")
            if not os.path.isfile(script_path):
                return self._send_json(404, {"ok": False, "error": "byoa_agent.py 不存在"})
            with open(script_path, "rb") as sf:
                raw_script = sf.read()
            return self._send_bytes(200, raw_script, "text/x-python; charset=utf-8")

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

        if path == "/api/llm/provider/clear-key":
            pid = str(body.get("provider") or "").strip()
            if not pid:
                return self._send_json(400, {"ok": False, "error": "缺少 provider 参数"})
            saved = llm_gateway.save_llm_config({"providers": {pid: {"clear_api_key": True}}})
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
            q_with_host = dict(query)
            q_with_host["_host"] = [self.headers.get("Host") or "127.0.0.1:3100"]
            status, payload, _ = PLUGIN_MANAGER.dispatch_route("POST", pid, sub, q_with_host, body, user)
            return self._send_json(status, payload)

        if path == "/api/departments/activate":
            sid = str(body.get("suite_id") or "").strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.activate_department_suite(conn, PLUGIN_MANAGER, sid, actor_username=user["username"])
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/departments/deactivate":
            sid = str(body.get("suite_id") or "").strip()
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.deactivate_department_suite(conn, PLUGIN_MANAGER, sid)
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/departments/reorder":
            sids = body.get("suite_ids") if isinstance(body.get("suite_ids"), list) else []
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.reorder_opened_suites(conn, PLUGIN_MANAGER, sids)
                    return self._send_json(200, res)
                finally:
                    conn.close()

        if path == "/api/departments/custom":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = custom_builder.create_custom_suite(
                        conn,
                        PLUGIN_MANAGER,
                        name=str(body.get("name") or ""),
                        icon=str(body.get("icon") or "🏢"),
                        tagline=str(body.get("tagline") or ""),
                        employee_aliases=body.get("employee_aliases") if isinstance(body.get("employee_aliases"), list) else [],
                        module_ids=body.get("module_ids") if isinstance(body.get("module_ids"), list) else [],
                        auto_open=bool(body.get("auto_open", True)),
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/departments/custom/") and path.endswith("/delete"):
            sid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = custom_builder.delete_custom_suite(conn, PLUGIN_MANAGER, sid)
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/modules/custom":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = custom_builder.create_custom_module(
                        conn,
                        PLUGIN_MANAGER,
                        name=str(body.get("name") or ""),
                        icon=str(body.get("icon") or "🧩"),
                        suite_id=str(body.get("suite_id") or "suite_hq"),
                        template_type=str(body.get("template_type") or "table"),
                        description=str(body.get("description") or ""),
                        paired_agents=body.get("paired_agents") if isinstance(body.get("paired_agents"), list) else [],
                        fields=body.get("fields") if isinstance(body.get("fields"), list) else [],
                        external_url=str(body.get("external_url") or ""),
                        auto_enable=bool(body.get("auto_enable", True)),
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/modules/custom/") and path.endswith("/delete"):
            mid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = custom_builder.delete_custom_module(conn, PLUGIN_MANAGER, mid)
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and path.endswith("/equip-office"):
            aid = path.split("/")[3]
            mod_ids = body.get("module_ids") or []
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.equip_employee_office(conn, PLUGIN_MANAGER, aid, list(mod_ids))
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/chat/dispatch":
            text = str(body.get("content") or body.get("text") or "").strip()
            if not text:
                return self._send_json(400, {"ok": False, "error": "写一句要交代的事吧"})
            allow_onboard = bool(body.get("auto_onboard", True))
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    mentions = im_collab._parse_mention_targets(conn, text)
                    if mentions:
                        target_emp = mentions[0]
                        route_meta = {"auto_onboarded": False, "matched_keywords": [target_emp["alias"]]}
                    else:
                        route_meta = hr_workforce.route_best_specialist(
                            conn, text, allow_auto_onboard=allow_onboard, actor_username=user["username"]
                        )
                        target_emp = route_meta.get("employee")
                finally:
                    conn.close()
            if not target_emp:
                return self._send_json(400, {"ok": False, "error": "暂无可用数字员工"})
            room_id = f"dm:{user['username']}:{target_emp['id']}"
            chat_res = im_collab.send_chat_and_reply(
                room_id=room_id,
                user_text=text,
                username=user["username"],
                display_name=user["display_name"],
                slot=str(body.get("slot") or "primary"),
                engine_mode=str(body.get("engine_mode") or "auto"),
                byoa_device_id=str(body.get("byoa_device_id") or ""),
                provider_override=str(body.get("provider") or ""),
                model_override=str(body.get("model") or ""),
                plugin_context_fn=PLUGIN_MANAGER.build_agent_plugin_context,
                plugin_manager=PLUGIN_MANAGER,
            )
            chat_res["target_employee"] = target_emp
            chat_res["room_id"] = room_id
            chat_res["auto_onboarded"] = bool(route_meta.get("auto_onboarded"))
            return self._send_json(200 if chat_res.get("ok") else 400, chat_res)

        if path.startswith("/api/employees/") and path.endswith("/skills"):
            aid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.add_employee_skill_from_text(
                        conn,
                        aid,
                        str(body.get("text") or body.get("content") or ""),
                        paired_module=str(body.get("paired_module") or ""),
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and "/skills/" in path and path.endswith("/toggle"):
            parts = path.split("/")
            aid, sid = parts[3], parts[5]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.toggle_employee_skill(conn, aid, sid, bool(body.get("enabled", True)))
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path.startswith("/api/employees/") and "/skills/" in path and path.endswith("/delete"):
            parts = path.split("/")
            aid, sid = parts[3], parts[5]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.delete_employee_skill(conn, aid, sid)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path == "/api/workflows/chat-edit":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.conversational_edit_workflow(
                        conn,
                        str(body.get("prompt") or body.get("text") or ""),
                        target_wf_id=str(body.get("target_wf_id") or ""),
                        actor_username=user["username"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/workflows/") and path.endswith("/run"):
            wid = path.split("/")[3]
            res = org_capabilities.run_workflow_dispatch(
                PLUGIN_MANAGER,
                wid,
                str(body.get("task") or body.get("brief") or ""),
                username=user["username"],
                display_name=user["display_name"],
            )
            return self._send_json(200 if res.get("ok") else 400, res)

        if path.startswith("/api/workflows/") and path.endswith("/toggle"):
            wid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.set_workflow_enabled(conn, wid, bool(body.get("enabled", True)))
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/work-items":
            title = str(body.get("title") or "").strip()
            brief = str(body.get("brief") or "").strip()
            if not title and brief:
                title = brief[:50]
            if not title:
                return self._send_json(400, {"ok": False, "error": "写一句要跟进的事情标题吧"})
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    owner_id = str(body.get("owner_agent_id") or "").strip()
                    owner_alias = str(body.get("owner_alias") or "").strip()
                    if not owner_id and owner_alias:
                        emp = hr_workforce.get_employee(conn, owner_alias)
                        if emp:
                            owner_id, owner_alias = emp["id"], emp["alias"]
                    elif not owner_id:
                        sec = hr_workforce.get_employee_by_role(conn, "secretary")
                        if sec:
                            owner_id, owner_alias = sec["id"], sec["alias"]
                    item = work_items.create_work_item(
                        conn,
                        title=title,
                        brief=brief,
                        source=str(body.get("source") or "manual").strip(),
                        status=str(body.get("status") or "running").strip(),
                        owner_agent_id=owner_id,
                        owner_alias=owner_alias,
                        room_id=str(body.get("room_id") or "").strip(),
                        created_by=user["username"],
                        event_text=str(body.get("event_text") or "").strip(),
                    )
                    return self._send_json(200, {"ok": True, "work_item": item, "counts": work_items.get_counts(conn)})
                finally:
                    conn.close()

        if path.startswith("/api/work-items/") and path.endswith("/action"):
            wk_id = unquote(path.split("/")[3] if len(path.split("/")) > 3 else "").strip()
            res = work_items.apply_action(
                PLUGIN_MANAGER,
                wk_id,
                str(body.get("action") or "").strip(),
                note=str(body.get("note") or ""),
                actor_username=user["username"],
                actor_display=user["display_name"],
            )
            return self._send_json(200 if res.get("ok") else 400, res)

        if path.startswith("/api/workflows/") and path.endswith("/sop"):
            wid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.update_workflow_sop(
                        conn,
                        wid,
                        str(body.get("sop_markdown") or ""),
                        change_note=str(body.get("change_note") or ""),
                        actor_username=user["username"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/workflow-runs":
            res = org_capabilities.start_workflow_run(
                PLUGIN_MANAGER,
                str(body.get("workflow_id") or "").strip(),
                title=str(body.get("title") or "").strip(),
                context_note=str(body.get("context_note") or body.get("task") or "").strip(),
                username=user["username"],
                display_name=user["display_name"],
            )
            return self._send_json(200 if res.get("ok") else 400, res)

        if path.startswith("/api/workflow-runs/") and path.endswith("/advance"):
            rid = path.split("/")[3]
            ridx = body.get("reject_to_index")
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = org_capabilities.advance_workflow_run(
                        conn,
                        rid,
                        str(body.get("action") or "complete").strip(),
                        note=str(body.get("note") or ""),
                        reject_to_index=int(ridx) if ridx is not None else None,
                        actor_username=user["username"],
                        actor_display=user["display_name"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/changelog":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    entry = studio_os.log_changelog_entry(
                        conn,
                        title=str(body.get("title") or "工作台自定义更新"),
                        items=body.get("items") or [str(body.get("text") or "")],
                        version=str(body.get("version") or ""),
                        author=str(body.get("author") or user["display_name"]),
                    )
                    return self._send_json(200, {"ok": True, "entry": entry})
                finally:
                    conn.close()

        if path == "/api/wishes":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = studio_os.create_wish(
                        conn,
                        category=str(body.get("category") or "功能模块"),
                        content=str(body.get("content") or ""),
                        username=user["username"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/wishes/") and path.endswith("/status"):
            wid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = studio_os.update_wish_status(conn, wid, str(body.get("status") or "done"))
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path == "/api/workforce/route":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    if body.get("auto_onboard"):
                        res = hr_workforce.route_best_specialist(
                            conn, str(body.get("task") or ""), allow_auto_onboard=True, actor_username=user["username"]
                        )
                    else:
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
                    if res.get("ok") and res.get("employee"):
                        res["recommendations"] = org_capabilities.get_employee_recommendations(
                            conn, PLUGIN_MANAGER, res["employee"]["id"]
                        )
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
                engine_mode=str(body.get("engine_mode") or "auto"),
                byoa_device_id=str(body.get("byoa_device_id") or ""),
                provider_override=str(body.get("provider") or ""),
                model_override=str(body.get("model") or ""),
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

        if path == "/api/mcp/rotate-token":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    if body.get("allow_local_notoken") is not None:
                        db.set_setting(conn, "mcp_allow_local_notoken", "1" if body.get("allow_local_notoken") else "0")
                    if body.get("rotate", True):
                        iam_collab.rotate_user_mcp_token(conn, user["username"])
                    conn.commit()
                    return self._send_json(200, self._build_mcp_client_info(conn, user["username"]))
                finally:
                    conn.close()

        if path == "/api/mcp/keys":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = mcp_hub.issue_scoped_mcp_key(
                        conn,
                        name=str(body.get("name") or ""),
                        scopes=body.get("scopes") if isinstance(body.get("scopes"), list) else ["read"],
                        owner_username=user["username"],
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/mcp/keys/") and path.endswith("/revoke"):
            kid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = mcp_hub.revoke_scoped_mcp_key(conn, kid)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path == "/api/byoa/dispatch":
            res = byoa_dispatch.create_dispatch(
                PLUGIN_MANAGER,
                task_text=str(body.get("task") or body.get("task_text") or ""),
                employee=str(body.get("employee") or ""),
                target_device=str(body.get("target_device") or "auto"),
                permission_mode=str(body.get("permission_mode") or "safe"),
                requested_by=user["username"],
                display_name=user["display_name"],
                is_super_admin=(user.get("role") == "super_admin"),
                allow_failover=bool(body.get("allow_failover", True)),
                approved_by_owner=bool(body.get("approved_by_owner", False)),
            )
            return self._send_json(200 if res.get("ok") else 400, res)

        if path == "/api/byoa/strategy":
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    st_val = byoa_dispatch.set_engine_strategy(conn, str(body.get("strategy") or "byoa_first"))
                    return self._send_json(200, {"ok": True, "strategy": st_val})
                finally:
                    conn.close()

        if path.startswith("/api/byoa/dispatches/") and path.endswith("/decide"):
            did = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = byoa_dispatch.approve_or_reject_dispatch(conn, did, bool(body.get("approve", True)))
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/byoa/devices/") and path.endswith("/delete"):
            dev_id = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    return self._send_json(200, byoa_dispatch.delete_device(conn, dev_id))
                finally:
                    conn.close()

        if path.startswith("/api/inbox/items/") and path.endswith("/pin"):
            iid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = shared_inbox.toggle_pin_inbox_file(conn, iid, bool(body.get("pinned", True)))
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path.startswith("/api/inbox/items/") and path.endswith("/delete"):
            iid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = shared_inbox.delete_inbox_file(conn, iid)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path == "/api/reviews/run":
            res = auto_review.run_auto_review(allow_llm=True, period_type="manual")
            return self._send_json(200, res)

        if path.startswith("/api/reviews/items/") and path.endswith("/rollback"):
            iid = path.split("/")[4]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = auto_review.rollback_review_item(conn, iid)
                    return self._send_json(200 if res.get("ok") else 404, res)
                finally:
                    conn.close()

        if path == "/api/reviews/toggle":
            en = bool(body.get("enabled", True))
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    db.set_setting(conn, "auto_review_enabled", "1" if en else "0")
                    conn.commit()
                    return self._send_json(200, {"ok": True, "enabled": en})
                finally:
                    conn.close()

        if path == "/api/users":
            if user.get("role") != "super_admin":
                return self._send_json(403, {"ok": False, "error": "仅主理人可管理协作者账号"})
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = iam_collab.create_collaborator(
                        conn,
                        username=str(body.get("username") or ""),
                        display_name=str(body.get("display_name") or ""),
                        password=str(body.get("password") or ""),
                        role=str(body.get("role") or "member"),
                    )
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path.startswith("/api/users/") and path.endswith("/toggle"):
            if user.get("role") != "super_admin":
                return self._send_json(403, {"ok": False, "error": "仅主理人可管理协作者账号"})
            uid = path.split("/")[3]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = iam_collab.toggle_user_active(conn, uid, bool(body.get("active", True)))
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/backup/import":
            snap = body.get("backup") if isinstance(body.get("backup"), dict) else body
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    res = studio_os.import_studio_backup(conn, PLUGIN_MANAGER, snap, actor_username=user["username"])
                    return self._send_json(200 if res.get("ok") else 400, res)
                finally:
                    conn.close()

        if path == "/api/capabilities/config":
            return self._send_json(200, capability_hub.save_capabilities_config(body))

        if path == "/api/capabilities/reset-daily":
            return self._send_json(200, capability_hub.reset_daily_usage())

        if path == "/api/addons/fork":
            pid = str(body.get("plugin_id") or "").strip()
            res = PLUGIN_MANAGER.fork_official_to_custom_addons(pid, force=bool(body.get("force")))
            if res.get("ok"):
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        res["plugins"] = PLUGIN_MANAGER.list_plugins(conn)
                        res["upgrade_status"] = studio_os.get_upgrade_and_addon_status(conn, PLUGIN_MANAGER)
                    finally:
                        conn.close()
            return self._send_json(200 if res.get("ok") else 400, res)

        if path == "/api/upgrade/check":
            res = upgrade_manager.check_upstream_updates(
                plugin_manager=PLUGIN_MANAGER,
                fetch_remote=bool(body.get("fetch_remote", True)),
                allow_llm=bool(body.get("allow_llm", True)),
            )
            return self._send_json(200, res)

        if path == "/api/upgrade/settings":
            if user.get("role") != "super_admin":
                return self._send_json(403, {"ok": False, "error": "仅主理人可修改升级网络设置"})
            proxy_val = str(body.get("upgrade_proxy_url") or "").strip()[:200]
            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    db.set_setting(conn, "upgrade_proxy_url", proxy_val)
                    conn.commit()
                    return self._send_json(200, {"ok": True, "upgrade_proxy_url": proxy_val})
                finally:
                    conn.close()

        if path == "/api/upgrade/execute":
            if user.get("role") != "super_admin":
                return self._send_json(403, {"ok": False, "error": "仅主理人可执行工作台升级"})
            auto_restart = bool(body.get("auto_restart", True))
            res = upgrade_manager.execute_one_click_upgrade(
                plugin_manager=PLUGIN_MANAGER,
                auto_restart=auto_restart,
                actor_username=user["username"],
            )
            if not res.get("ok"):
                code = str(res.get("code") or "")
                http_code = 409 if code in ("DIRTY_WORKTREE", "LOCAL_COMMITS_AHEAD") else 400
                return self._send_json(http_code, res)
            if res.get("restarting"):
                schedule_graceful_restart(1.0)
            return self._send_json(200, res)

        return self._send_json(404, {"ok": False, "error": f"Unknown POST endpoint: {path}"})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        body = self._read_json_body()
        if path == "/api/hooks/schedule":
            from modules.schedule_todos import backend as sched_mod
            tok = str((query.get("token") or [""])[0] or self.headers.get("X-Hook-Token") or "").strip()
            st, res = sched_mod.handle_public_webhook(tok, body)
            return self._send_json(st, res)

        if path == "/api/byoa/script":
            actor = self._require_byoa_actor(query)
            if not actor:
                return
            script_path = os.path.join(BASE_DIR, "scripts", "byoa_agent.py")
            if not os.path.isfile(script_path):
                return self._send_json(404, {"ok": False, "error": "byoa_agent.py 不存在"})
            with open(script_path, "rb") as sf:
                raw_script = sf.read()
            return self._send_bytes(200, raw_script, "text/x-python; charset=utf-8")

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

    def _handle_mcp(self, rpc: dict[str, Any], *, mcp_auth: dict[str, Any] | None = None, client_ip: str = "") -> None:
        req_id = rpc.get("id")
        method = str(rpc.get("method") or "").strip()
        params = rpc.get("params") or {}

        all_tools = (
            _build_builtin_mcp_tools()
            + capability_hub.build_capability_mcp_tools()
            + byoa_dispatch.build_byoa_mcp_tools(PLUGIN_MANAGER)
            + shared_inbox.build_inbox_mcp_tools()
            + auto_review.build_review_mcp_tools()
            + upgrade_manager.build_upgrade_mcp_tools(PLUGIN_MANAGER)
            + PLUGIN_MANAGER.collect_mcp_tools()
        )
        tool_map = {t["name"]: t for t in all_tools}

        if method == "initialize":
            return self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "serverInfo": {"name": "agent-office-core", "version": studio_os.APP_VERSION},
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
            auth_info = mcp_auth or {"label": "本机直连", "username": "admin", "scopes": {"read", "write", "byoa", "admin"}}
            req_scope = mcp_hub.required_scope_for_tool(tname)
            if req_scope not in auth_info.get("scopes", set()) and "admin" not in auth_info.get("scopes", set()):
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        mcp_hub.record_mcp_call(
                            conn,
                            key_label=auth_info["label"],
                            owner_username=auth_info["username"],
                            client_ip=client_ip,
                            tool_name=tname,
                            status="denied",
                            duration_ms=0,
                            summary=f"缺少 {req_scope} 权限",
                        )
                    finally:
                        conn.close()
                return self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32003, "message": f"Permission denied: requires '{req_scope}' scope"}},
                )
            if not tool:
                return self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}},
                )
            t0 = time.time()
            try:
                out = tool["handler"](targs if isinstance(targs, dict) else {})
                dur = int((time.time() - t0) * 1000)
                ok_flag = out.get("ok", True) if isinstance(out, dict) else True
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        mcp_hub.record_mcp_call(
                            conn,
                            key_label=auth_info["label"],
                            owner_username=auth_info["username"],
                            client_ip=client_ip,
                            tool_name=tname,
                            status="ok" if ok_flag else "error",
                            duration_ms=dur,
                            summary=json.dumps(out, ensure_ascii=False)[:140] if isinstance(out, dict) else "",
                        )
                    finally:
                        conn.close()
                return self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}]},
                    },
                )
            except Exception as exc:
                dur = int((time.time() - t0) * 1000)
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        mcp_hub.record_mcp_call(
                            conn,
                            key_label=auth_info["label"],
                            owner_username=auth_info["username"],
                            client_ip=client_ip,
                            tool_name=tname,
                            status="error",
                            duration_ms=dur,
                            summary=str(exc)[:140],
                        )
                    finally:
                        conn.close()
                return self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}},
                )
        return self._send_json(
            200,
            {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}},
        )


def run_server(host: str, port: int) -> None:
    global _ACTIVE_SERVER
    bootstrap_system()
    _start_optional_lounge_scheduler()
    _start_optional_review_scheduler()
    srv = ThreadingHTTPServer((host, port), AgentOfficeHandler)
    _ACTIVE_SERVER = srv
    print(f"AgentOffice Core v{studio_os.APP_VERSION} running at http://{host}:{port}/", flush=True)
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
