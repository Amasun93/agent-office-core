"""Zero-Code Custom Department Suites & Custom Workspace Modules Builder."""

from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_db, now_str

_STATUS_OPTIONS = [
    {"id": "todo", "label": "待处理"},
    {"id": "doing", "label": "进行中"},
    {"id": "done", "label": "已完成"},
]

_DEFAULT_FIELDS: dict[str, list[dict[str, str]]] = {
    "table": [
        {"key": "summary", "label": "关键内容 / 规格"},
        {"key": "amount_or_val", "label": "金额 / 数值"},
        {"key": "note", "label": "备注"},
    ],
    "kanban": [
        {"key": "owner", "label": "跟进人"},
        {"key": "due", "label": "目标日期"},
        {"key": "note", "label": "卡点或备注"},
    ],
    "embed": [],
}


def init_custom_builder_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS custom_department_suites (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '🏢',
            tagline TEXT NOT NULL DEFAULT '',
            employee_aliases_json TEXT NOT NULL DEFAULT '[]',
            module_ids_json TEXT NOT NULL DEFAULT '[]',
            workflow_ids_json TEXT NOT NULL DEFAULT '[]',
            sort_order INTEGER NOT NULL DEFAULT 60,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS custom_modules (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '🧩',
            category TEXT NOT NULL DEFAULT '自定义办公',
            suite_id TEXT NOT NULL DEFAULT 'suite_hq',
            description TEXT NOT NULL DEFAULT '',
            paired_agents_json TEXT NOT NULL DEFAULT '[]',
            template_type TEXT NOT NULL DEFAULT 'table',
            schema_json TEXT NOT NULL DEFAULT '[]',
            external_url TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS custom_module_items (
            id TEXT PRIMARY KEY,
            module_id TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'todo',
            priority TEXT NOT NULL DEFAULT 'normal',
            owner_alias TEXT NOT NULL DEFAULT '',
            fields_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_cmi_mod ON custom_module_items(module_id, status, created_at);
        """
    )
    conn.commit()


def _safe_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    try:
        v = json.loads(str(raw or "[]"))
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(str(raw or "{}"))
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def list_custom_suites(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_custom_builder_schema(conn)
    rows = conn.execute(
        "SELECT * FROM custom_department_suites ORDER BY sort_order ASC, created_at ASC"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "icon": str(r["icon"] or "🏢"),
                "tagline": str(r["tagline"] or "自定义专职办公室"),
                "employee_keys": [],
                "employee_aliases": [str(x) for x in _safe_json_list(r["employee_aliases_json"])],
                "module_ids": [str(x) for x in _safe_json_list(r["module_ids_json"])],
                "workflow_ids": [str(x) for x in _safe_json_list(r["workflow_ids_json"])],
                "sort_order": int(r["sort_order"] or 60),
                "is_custom": True,
                "created_at": str(r["created_at"]),
            }
        )
    return out


def list_custom_modules(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_custom_builder_schema(conn)
    rows = conn.execute("SELECT * FROM custom_modules ORDER BY created_at ASC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        tpl = str(r["template_type"] or "table").strip().lower()
        if tpl not in ("table", "kanban", "embed"):
            tpl = "table"
        fields = _safe_json_list(r["schema_json"])
        if not fields and tpl in _DEFAULT_FIELDS:
            fields = list(_DEFAULT_FIELDS[tpl])
        out.append(
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "icon": str(r["icon"] or "🧩"),
                "category": str(r["category"] or "自定义办公"),
                "suite_id": str(r["suite_id"] or "suite_hq"),
                "description": str(r["description"] or ""),
                "paired_agents": [str(x) for x in _safe_json_list(r["paired_agents_json"])],
                "template_type": tpl,
                "fields": fields,
                "external_url": str(r["external_url"] or ""),
                "is_custom": True,
                "created_at": str(r["created_at"]),
            }
        )
    return out


def _register_module_in_manager(plugin_manager: Any, mod: dict[str, Any]) -> dict[str, Any]:
    from core.plugin_loader import PluginContext

    pid = mod["id"]
    tpl = mod["template_type"]
    manifest = {
        "id": pid,
        "name": mod["name"],
        "icon": mod["icon"],
        "category": mod.get("category") or "自定义办公",
        "sort_order": 85,
        "description": mod.get("description") or f"自定义{ {'table':'清单台账','kanban':'推进看板','embed':'网页工具'}[tpl] }模块",
        "version": "1.0.0",
        "default_enabled": False,
        "paired_agents": mod.get("paired_agents") or [],
        "quick_example": f"在「{mod['name']}」里记一条待跟进事项",
        "is_custom": True,
        "suite_id": mod.get("suite_id") or "suite_hq",
        "template_type": tpl,
        "fields": mod.get("fields") or [],
        "external_url": mod.get("external_url") or "",
    }
    ctx = PluginContext(pid, manifest)

    def _list_items_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM custom_module_items WHERE module_id = ? ORDER BY created_at DESC LIMIT 200",
            (pid,),
        ).fetchall()
        items = []
        for r in rows:
            items.append(
                {
                    "id": str(r["id"]),
                    "module_id": pid,
                    "title": str(r["title"]),
                    "status": str(r["status"] or "todo"),
                    "priority": str(r["priority"] or "normal"),
                    "owner_alias": str(r["owner_alias"] or ""),
                    "fields": _safe_json_dict(r["fields_json"]),
                    "created_at": str(r["created_at"]),
                    "updated_at": str(r["updated_at"]),
                }
            )
        return items

    def get_schema(query, body, user, ctx):
        return 200, {
            "ok": True,
            "module": manifest,
            "statuses": _STATUS_OPTIONS,
        }

    def get_items(query, body, user, ctx):
        with DB_LOCK:
            conn = get_db()
            try:
                init_custom_builder_schema(conn)
                items = _list_items_db(conn)
                return 200, {"ok": True, "module": manifest, "items": items, "statuses": _STATUS_OPTIONS}
            finally:
                conn.close()

    def post_quick(query, body, user, ctx):
        title = str((body or {}).get("title") or (body or {}).get("text") or "").strip()
        if not title:
            return 400, {"ok": False, "error": "写一句要记录的事项名称吧"}
        status = str((body or {}).get("status") or "todo").strip()
        if status not in ("todo", "doing", "done"):
            status = "todo"
        owner = str((body or {}).get("owner_alias") or "").strip()
        fields_in = (body or {}).get("fields")
        fields_obj = fields_in if isinstance(fields_in, dict) else {}
        iid = "cmi_" + secrets.token_hex(5)
        ts = now_str()
        with DB_LOCK:
            conn = get_db()
            try:
                init_custom_builder_schema(conn)
                conn.execute(
                    """
                    INSERT INTO custom_module_items(id, module_id, title, status, priority, owner_alias, fields_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        iid,
                        pid,
                        title[:200],
                        status,
                        str((body or {}).get("priority") or "normal"),
                        owner[:32],
                        json.dumps(fields_obj, ensure_ascii=False),
                        ts,
                        ts,
                    ),
                )
                conn.commit()
                items = _list_items_db(conn)
                created = next((x for x in items if x["id"] == iid), None)
                return 200, {"ok": True, "item": created, "items": items}
            finally:
                conn.close()

    def post_save(query, body, user, ctx):
        b = body or {}
        iid = str(b.get("id") or "").strip()
        if not iid:
            return post_quick(query, b, user, ctx)
        ts = now_str()
        with DB_LOCK:
            conn = get_db()
            try:
                init_custom_builder_schema(conn)
                row = conn.execute(
                    "SELECT * FROM custom_module_items WHERE id = ? AND module_id = ?",
                    (iid, pid),
                ).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "记录不存在"}
                title = str(b.get("title") if b.get("title") is not None else row["title"]).strip() or str(row["title"])
                status = str(b.get("status") if b.get("status") is not None else row["status"]).strip()
                if status not in ("todo", "doing", "done"):
                    status = str(row["status"])
                owner = str(b.get("owner_alias") if b.get("owner_alias") is not None else row["owner_alias"]).strip()
                cur_fields = _safe_json_dict(row["fields_json"])
                if isinstance(b.get("fields"), dict):
                    cur_fields.update(b["fields"])
                conn.execute(
                    """
                    UPDATE custom_module_items
                    SET title = ?, status = ?, owner_alias = ?, fields_json = ?, updated_at = ?
                    WHERE id = ? AND module_id = ?
                    """,
                    (title[:200], status, owner[:32], json.dumps(cur_fields, ensure_ascii=False), ts, iid, pid),
                )
                conn.commit()
                items = _list_items_db(conn)
                return 200, {"ok": True, "items": items}
            finally:
                conn.close()

    def post_delete(query, body, user, ctx):
        iid = str((body or {}).get("id") or "").strip()
        if not iid:
            return 400, {"ok": False, "error": "缺少记录 ID"}
        with DB_LOCK:
            conn = get_db()
            try:
                init_custom_builder_schema(conn)
                conn.execute("DELETE FROM custom_module_items WHERE id = ? AND module_id = ?", (iid, pid))
                conn.commit()
                items = _list_items_db(conn)
                return 200, {"ok": True, "items": items}
            finally:
                conn.close()

    def summary(conn: sqlite3.Connection) -> str:
        init_custom_builder_schema(conn)
        if tpl == "embed":
            return "外嵌网页工具"
        cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM custom_module_items WHERE module_id = ? AND status != 'done'",
                (pid,),
            ).fetchone()[0]
        )
        return f"当前 {cnt} 条进行中/待办记录" if cnt else "暂无未完记录"

    ctx.route("GET", "/schema", get_schema)
    ctx.route("GET", "/items", get_items)
    ctx.route("POST", "/quick", post_quick)
    ctx.route("POST", "/save", post_save)
    ctx.route("POST", "/delete", post_delete)
    ctx.set_summary_provider(summary)

    plugin_meta = {
        "id": pid,
        "name": mod["name"],
        "icon": mod["icon"],
        "category": mod.get("category") or "自定义办公",
        "category_order": 3,
        "sort_order": 85,
        "description": manifest["description"],
        "version": "1.0.0",
        "default_enabled": False,
        "paired_agents": mod.get("paired_agents") or [],
        "quick_example": manifest["quick_example"],
        "has_panel": True,
        "panel_url": "",
        "is_custom": True,
        "suite_id": mod.get("suite_id") or "suite_hq",
        "template_type": tpl,
        "fields": mod.get("fields") or [],
        "external_url": mod.get("external_url") or "",
    }
    if plugin_manager:
        plugin_manager.register_custom_module_obj(plugin_meta, ctx)
    return plugin_meta


def load_custom_modules_into_manager(plugin_manager: Any) -> int:
    with DB_LOCK:
        conn = get_db()
        try:
            mods = list_custom_modules(conn)
        finally:
            conn.close()
    for m in mods:
        _register_module_in_manager(plugin_manager, m)
    return len(mods)


def create_custom_suite(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    *,
    name: str,
    icon: str = "🏢",
    tagline: str = "",
    employee_aliases: list[str] | None = None,
    module_ids: list[str] | None = None,
    auto_open: bool = True,
) -> dict[str, Any]:
    from core import org_capabilities, studio_os

    clean_name = str(name or "").strip()[:24]
    if len(clean_name) < 2:
        return {"ok": False, "error": "请给新办公室起个 2 个字以上的名字（例如：客服售后室）"}
    init_custom_builder_schema(conn)
    sid = "suite_c_" + secrets.token_hex(4)
    ts = now_str()
    aliases = [str(x).strip() for x in (employee_aliases or []) if str(x).strip()]
    mods = [str(x).strip() for x in (module_ids or []) if str(x).strip()]
    clean_icon = (str(icon or "🏢").strip() or "🏢")[:4]
    clean_tag = str(tagline or f"围绕「{clean_name}」搭建的专职办公区").strip()[:120]

    conn.execute(
        """
        INSERT INTO custom_department_suites(
            id, name, icon, tagline, employee_aliases_json, module_ids_json, workflow_ids_json, sort_order, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, '[]', 60, ?)
        """,
        (
            sid,
            clean_name,
            clean_icon,
            clean_tag,
            json.dumps(aliases, ensure_ascii=False),
            json.dumps(mods, ensure_ascii=False),
            ts,
        ),
    )
    conn.commit()

    if auto_open:
        opened = org_capabilities.get_opened_suite_ids(conn)
        if sid not in opened:
            opened.append(sid)
            org_capabilities.set_opened_suite_ids(conn, opened)
    if plugin_manager and mods:
        for mid in mods:
            plugin_manager.set_plugin_enabled(conn, mid, True)

    studio_os.log_changelog_entry(
        conn,
        title=f"新建专职办公室「{clean_name}」",
        items=[{"tag": "自定义", "tone": "purple", "text": f"新增一级办公室 {clean_icon} {clean_name}：{clean_tag}"}],
        author="工作室自建",
    )
    suite = next((s for s in list_custom_suites(conn) if s["id"] == sid), None)
    return {
        "ok": True,
        "suite": suite,
        "office_tree": org_capabilities.build_sidebar_office_tree(conn, plugin_manager),
    }


def delete_custom_suite(conn: sqlite3.Connection, plugin_manager: Any, suite_id: str) -> dict[str, Any]:
    from core import org_capabilities

    init_custom_builder_schema(conn)
    row = conn.execute("SELECT id, name FROM custom_department_suites WHERE id = ?", (suite_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "仅支持删除你新建的自定义办公室"}
    conn.execute("DELETE FROM custom_department_suites WHERE id = ?", (suite_id,))
    conn.commit()
    opened = [s for s in org_capabilities.get_opened_suite_ids(conn) if s != suite_id]
    org_capabilities.set_opened_suite_ids(conn, opened)
    return {"ok": True, "office_tree": org_capabilities.build_sidebar_office_tree(conn, plugin_manager)}


def create_custom_module(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    *,
    name: str,
    icon: str = "🧩",
    suite_id: str = "suite_hq",
    template_type: str = "table",
    description: str = "",
    paired_agents: list[str] | None = None,
    fields: list[dict[str, str]] | None = None,
    external_url: str = "",
    auto_enable: bool = True,
) -> dict[str, Any]:
    from core import org_capabilities, studio_os

    clean_name = str(name or "").strip()[:24]
    if len(clean_name) < 2:
        return {"ok": False, "error": "请给新办公模块起个 2 个字以上的名字"}
    tpl = str(template_type or "table").strip().lower()
    if tpl not in ("table", "kanban", "embed"):
        tpl = "table"
    ext_url = str(external_url or "").strip()
    if tpl == "embed" and ext_url and not ext_url.startswith(("http://", "https://")):
        return {"ok": False, "error": "外部网页链接需以 http:// 或 https:// 开头"}

    clean_fields = []
    if isinstance(fields, list) and fields:
        for idx, f in enumerate(fields[:6]):
            if isinstance(f, str) and f.strip():
                clean_fields.append({"key": f"f_{idx+1}", "label": f.strip()[:16]})
            elif isinstance(f, dict) and str(f.get("label") or "").strip():
                clean_fields.append({"key": str(f.get("key") or f"f_{idx+1}"), "label": str(f["label"]).strip()[:16]})
    if not clean_fields:
        clean_fields = list(_DEFAULT_FIELDS.get(tpl) or [])

    init_custom_builder_schema(conn)
    mid = "cmod_" + secrets.token_hex(4)
    ts = now_str()
    clean_icon = (str(icon or "🧩").strip() or "🧩")[:4]
    clean_suite = str(suite_id or "suite_hq").strip() or "suite_hq"
    agents = [str(x).strip() for x in (paired_agents or []) if str(x).strip()]
    desc = str(description or f"自建{ {'table':'记录表','kanban':'推进看板','embed':'外嵌应用'}[tpl] }模块").strip()[:160]

    conn.execute(
        """
        INSERT INTO custom_modules(
            id, name, icon, category, suite_id, description, paired_agents_json, template_type, schema_json, external_url, created_at
        ) VALUES (?, ?, ?, '自定义办公', ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            mid,
            clean_name,
            clean_icon,
            clean_suite,
            desc,
            json.dumps(agents, ensure_ascii=False),
            tpl,
            json.dumps(clean_fields, ensure_ascii=False),
            ext_url,
            ts,
        ),
    )
    conn.commit()

    mod_obj = next((m for m in list_custom_modules(conn) if m["id"] == mid), None)
    plugin_meta = _register_module_in_manager(plugin_manager, mod_obj) if mod_obj else None

    if auto_enable and plugin_manager:
        opened = org_capabilities.get_opened_suite_ids(conn)
        if clean_suite and clean_suite not in opened:
            opened.append(clean_suite)
            org_capabilities.set_opened_suite_ids(conn, opened)
        plugin_manager.set_plugin_enabled(conn, mid, True)

    studio_os.log_changelog_entry(
        conn,
        title=f"自建工作模块「{clean_name}」",
        items=[{"tag": "模块", "tone": "green", "text": f"零代码新增 {clean_icon} {clean_name}（{ {'table':'清单表','kanban':'看板','embed':'外嵌网页'}[tpl] }），已挂入侧栏二级菜单"}],
        author="工作室自建",
    )
    return {
        "ok": True,
        "module": mod_obj,
        "plugin": plugin_meta,
        "office_tree": org_capabilities.build_sidebar_office_tree(conn, plugin_manager),
    }


def delete_custom_module(conn: sqlite3.Connection, plugin_manager: Any, module_id: str) -> dict[str, Any]:
    from core import org_capabilities

    init_custom_builder_schema(conn)
    row = conn.execute("SELECT id FROM custom_modules WHERE id = ?", (module_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "仅支持删除你新建的自定义模块"}
    if plugin_manager:
        plugin_manager.set_plugin_enabled(conn, module_id, False)
        plugin_manager.remove_custom_module_obj(module_id)
    conn.execute("DELETE FROM custom_module_items WHERE module_id = ?", (module_id,))
    conn.execute("DELETE FROM custom_modules WHERE id = ?", (module_id,))
    conn.commit()
    return {"ok": True, "office_tree": org_capabilities.build_sidebar_office_tree(conn, plugin_manager)}
