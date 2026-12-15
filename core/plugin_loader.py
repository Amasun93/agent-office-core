"""Zero-intrusion Business Plugin Loader & Built-in Plugin Market Manager."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
from typing import Any, Callable

from core.db import BASE_DIR, DB_LOCK, get_db, get_setting, set_setting

MODULES_DIR = os.path.join(BASE_DIR, "modules")

_CATEGORY_ORDER = {
    "效率与日常": 0,
    "经营与业务": 1,
    "智能连接与硬件": 2,
    "其他扩展": 3,
}


class PluginContext:
    def __init__(self, plugin_id: str, manifest: dict[str, Any]):
        self.plugin_id = plugin_id
        self.manifest = manifest
        self.routes: dict[tuple[str, str], Callable[..., tuple[int, dict[str, Any]]]] = {}
        self.mcp_tools: list[dict[str, Any]] = []
        self.summary_provider: Callable[[sqlite3.Connection], str] | None = None

    def get_db(self) -> sqlite3.Connection:
        return get_db()

    @property
    def db_lock(self):
        return DB_LOCK

    def route(self, method: str, subpath: str, handler: Callable[..., tuple[int, dict[str, Any]]]) -> None:
        clean_sub = "/" + str(subpath or "").lstrip("/")
        self.routes[(method.upper(), clean_sub)] = handler

    def register_tool(
        self,
        *,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self.mcp_tools.append(
            {
                "name": name,
                "description": description,
                "inputSchema": input_schema,
                "handler": handler,
            }
        )

    def set_summary_provider(self, fn: Callable[[sqlite3.Connection], str]) -> None:
        self.summary_provider = fn


class PluginManager:
    def __init__(self, modules_dir: str = MODULES_DIR):
        self.modules_dir = modules_dir
        self.plugins: list[dict[str, Any]] = []
        self.contexts: dict[str, PluginContext] = {}

    def discover_and_load(self) -> list[dict[str, Any]]:
        self.plugins.clear()
        self.contexts.clear()
        if not os.path.isdir(self.modules_dir):
            return []

        for entry in sorted(os.listdir(self.modules_dir)):
            pdir = os.path.join(self.modules_dir, entry)
            manifest_path = os.path.join(pdir, "manifest.json")
            if not os.path.isdir(pdir) or not os.path.isfile(manifest_path):
                continue
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                if manifest.get("enabled") is False:
                    continue
                pid = str(manifest.get("id") or entry).strip()
                ctx = PluginContext(pid, manifest)
                backend_path = os.path.join(pdir, "backend.py")
                if os.path.isfile(backend_path):
                    spec = importlib.util.spec_from_file_location(f"aoc_mod_{pid}", backend_path)
                    if spec and spec.loader:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        if hasattr(mod, "register"):
                            mod.register(ctx)
                self.contexts[pid] = ctx
                has_panel = os.path.isfile(os.path.join(pdir, "panel.js"))
                cat = str(manifest.get("category") or "效率与日常")
                self.plugins.append(
                    {
                        "id": pid,
                        "name": str(manifest.get("name") or pid),
                        "icon": str(manifest.get("icon") or "🧩"),
                        "category": cat,
                        "category_order": _CATEGORY_ORDER.get(cat, 9),
                        "sort_order": int(manifest.get("sort_order") or 50),
                        "description": str(manifest.get("description") or ""),
                        "version": str(manifest.get("version") or "1.0.0"),
                        "default_enabled": bool(manifest.get("default_enabled", False)),
                        "paired_agents": [str(x) for x in (manifest.get("paired_agents") or [])],
                        "quick_example": str(manifest.get("quick_example") or ""),
                        "has_panel": has_panel,
                        "panel_url": f"/api/ext/{pid}/panel.js" if has_panel else "",
                    }
                )
            except Exception as exc:
                self.plugins.append(
                    {
                        "id": entry,
                        "name": entry,
                        "icon": "⚠️",
                        "category": "其他扩展",
                        "category_order": 9,
                        "sort_order": 99,
                        "description": f"加载失败: {exc}",
                        "version": "0.0.0",
                        "default_enabled": False,
                        "paired_agents": [],
                        "quick_example": "",
                        "has_panel": False,
                        "error": str(exc),
                    }
                )
        try:
            from core import custom_builder
            custom_builder.load_custom_modules_into_manager(self)
        except Exception:
            pass
        self.plugins.sort(key=lambda x: (x.get("category_order", 9), x.get("sort_order", 50), x["id"]))
        return self.plugins

    def register_custom_module_obj(self, meta: dict[str, Any], ctx: PluginContext) -> None:
        pid = str(meta["id"])
        self.contexts[pid] = ctx
        self.plugins = [p for p in self.plugins if p["id"] != pid]
        self.plugins.append(dict(meta))
        self.plugins.sort(key=lambda x: (x.get("category_order", 9), x.get("sort_order", 50), x["id"]))

    def remove_custom_module_obj(self, plugin_id: str) -> None:
        pid = str(plugin_id)
        self.contexts.pop(pid, None)
        self.plugins = [p for p in self.plugins if p["id"] != pid]

    def get_enabled_ids(self, conn: sqlite3.Connection) -> set[str]:
        raw = get_setting(conn, "enabled_plugins_json", "")
        valid_ids = {p["id"] for p in self.plugins if not p.get("error")}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    # Migrate quick_notes -> schedule_todos seamlessly
                    cleaned = []
                    for x in parsed:
                        sx = "schedule_todos" if x == "quick_notes" else str(x)
                        if sx in valid_ids and sx not in cleaned:
                            cleaned.append(sx)
                    return set(cleaned)
            except Exception:
                pass
        return {p["id"] for p in self.plugins if p.get("default_enabled") and not p.get("error")}

    def list_plugins(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        enabled_ids = self.get_enabled_ids(conn)
        out: list[dict[str, Any]] = []
        for p in self.plugins:
            item = dict(p)
            pid = item["id"]
            item["enabled"] = pid in enabled_ids
            ctx = self.contexts.get(pid)
            live_summary = ""
            if ctx and callable(ctx.summary_provider):
                try:
                    live_summary = ctx.summary_provider(conn) or ""
                except Exception:
                    live_summary = ""
            item["live_summary"] = live_summary
            out.append(item)
        return out

    def set_plugin_enabled(self, conn: sqlite3.Connection, plugin_id: str, enabled: bool) -> dict[str, Any]:
        pid = str(plugin_id or "").strip()
        meta = next((p for p in self.plugins if p["id"] == pid), None)
        if not meta:
            return {"ok": False, "error": f"未找到工作模块：{pid}"}
        cur = self.get_enabled_ids(conn)
        if enabled:
            cur.add(pid)
        else:
            cur.discard(pid)
        ordered = [p["id"] for p in self.plugins if p["id"] in cur]
        set_setting(conn, "enabled_plugins_json", json.dumps(ordered, ensure_ascii=False))
        conn.commit()
        from core import org_capabilities
        org_capabilities.on_module_toggled(conn, self, pid, enabled)
        return {
            "ok": True,
            "plugin": meta,
            "enabled": enabled,
            "plugins": self.list_plugins(conn),
            "office_tree": org_capabilities.build_sidebar_office_tree(conn, self),
        }

    def dispatch_route(self, method: str, plugin_id: str, subpath: str, query: dict, body: dict, user: dict) -> tuple[int, Any, str]:
        if subpath == "/panel.js" and method.upper() == "GET":
            panel_file = os.path.join(self.modules_dir, plugin_id, "panel.js")
            if os.path.isfile(panel_file):
                with open(panel_file, "r", encoding="utf-8") as f:
                    return 200, f.read(), "application/javascript; charset=utf-8"
            return 404, {"ok": False, "error": "panel.js not found"}, "application/json"

        ctx = self.contexts.get(plugin_id)
        if not ctx:
            return 404, {"ok": False, "error": f"Plugin '{plugin_id}' not found"}, "application/json"
        handler = ctx.routes.get((method.upper(), subpath))
        if not handler:
            return 404, {"ok": False, "error": f"Route {method} {subpath} not found in '{plugin_id}'"}, "application/json"
        status, resp = handler(query=query, body=body, user=user, ctx=ctx)
        return status, resp, "application/json"

    def collect_mcp_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for ctx in self.contexts.values():
            tools.extend(ctx.mcp_tools)
        return tools

    def build_agent_plugin_context(self) -> str:
        lines: list[str] = []
        with DB_LOCK:
            conn = get_db()
            try:
                enabled_ids = self.get_enabled_ids(conn)
                for pid, ctx in self.contexts.items():
                    if pid not in enabled_ids:
                        continue
                    if callable(ctx.summary_provider):
                        try:
                            s = ctx.summary_provider(conn)
                            if s:
                                lines.append(f"[{ctx.manifest.get('name', pid)}] {s}")
                        except Exception:
                            pass
            finally:
                conn.close()
        return "\n".join(lines)
