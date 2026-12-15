"""Zero-intrusion Business Plugin Loader for modules/<plugin_id>/."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
from typing import Any, Callable

from core.db import BASE_DIR, DB_LOCK, get_db

MODULES_DIR = os.path.join(BASE_DIR, "modules")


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
                if not manifest.get("enabled", True):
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
                self.plugins.append(
                    {
                        "id": pid,
                        "name": str(manifest.get("name") or pid),
                        "icon": str(manifest.get("icon") or "🧩"),
                        "description": str(manifest.get("description") or ""),
                        "version": str(manifest.get("version") or "1.0.0"),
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
                        "description": f"加载失败: {exc}",
                        "version": "0.0.0",
                        "has_panel": False,
                        "error": str(exc),
                    }
                )
        return self.plugins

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
                for pid, ctx in self.contexts.items():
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
