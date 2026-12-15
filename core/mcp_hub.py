"""First-Class MCP Hub: Scoped Sub-Keys, Token Verification, Permissions & Call Audit Logs."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from typing import Any

from core.db import get_setting, now_str
from core import iam_collab

VALID_SCOPES = {"read", "write", "byoa"}

READ_ONLY_TOOLS = {
    "list_digital_employees",
    "load_digital_employee",
    "route_task_to_employee",
    "list_department_suites",
    "get_workstation_blueprint",
    "get_device_dispatch_status",
    "list_byoa_devices",
    "list_shared_inbox",
    "pull_delivered_file",
    "list_employee_reviews",
    "check_upstream_upgrade",
    "list_workflows",
    "list_workflow_runs",
    "list_work_items",
    "get_ai_provider_balances",
}

BYOA_TOOLS = {
    "bind_my_byoa_device",
    "dispatch_to_device",
}


def init_mcp_hub_schema(conn: sqlite3.Connection) -> None:
    iam_collab.init_iam_schema(conn)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mcp_api_keys (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            token_prefix TEXT NOT NULL,
            owner_username TEXT NOT NULL DEFAULT 'admin',
            scopes_json TEXT NOT NULL DEFAULT '["read"]',
            active INTEGER NOT NULL DEFAULT 1,
            last_used_at TEXT NOT NULL DEFAULT '',
            call_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_mcp_keys_hash ON mcp_api_keys(token_hash);

        CREATE TABLE IF NOT EXISTS mcp_call_logs (
            id TEXT PRIMARY KEY,
            key_label TEXT NOT NULL,
            owner_username TEXT NOT NULL DEFAULT 'admin',
            client_ip TEXT NOT NULL DEFAULT '',
            tool_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ok',
            duration_ms INTEGER NOT NULL DEFAULT 0,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_mcp_logs_ts ON mcp_call_logs(created_at);
        """
    )
    conn.commit()


def _hash_token(raw: str) -> str:
    return hashlib.sha256(str(raw or "").encode("utf-8")).hexdigest()


def required_scope_for_tool(tool_name: str) -> str:
    t = str(tool_name or "").strip()
    if t in BYOA_TOOLS:
        return "byoa"
    if t in READ_ONLY_TOOLS:
        return "read"
    return "write"


def issue_scoped_mcp_key(
    conn: sqlite3.Connection,
    *,
    name: str,
    scopes: list[str] | None = None,
    owner_username: str = "admin",
) -> dict[str, Any]:
    init_mcp_hub_schema(conn)
    clean_name = str(name or "").strip()[:40]
    if len(clean_name) < 2:
        return {"ok": False, "error": "请给子钥匙起个 2 个字以上的备注名（如：家里Mac只读）"}
    clean_scopes = [str(s).strip() for s in (scopes or ["read"]) if str(s).strip() in VALID_SCOPES]
    if not clean_scopes:
        clean_scopes = ["read"]

    raw_tok = "aock_" + secrets.token_hex(18)
    kid = "mk_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO mcp_api_keys(id, name, token_hash, token_prefix, owner_username, scopes_json, active, last_used_at, call_count, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 1, '', 0, ?)
        """,
        (kid, clean_name, _hash_token(raw_tok), raw_tok[:10] + "...", owner_username, json.dumps(clean_scopes), ts),
    )
    conn.commit()
    return {
        "ok": True,
        "key": {
            "id": kid,
            "name": clean_name,
            "token_prefix": raw_tok[:10] + "...",
            "scopes": clean_scopes,
            "owner_username": owner_username,
            "active": True,
            "created_at": ts,
        },
        "raw_token": raw_tok,
    }


def list_scoped_mcp_keys(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_mcp_hub_schema(conn)
    rows = conn.execute("SELECT * FROM mcp_api_keys ORDER BY created_at DESC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["scopes"] = json.loads(d.pop("scopes_json", '["read"]'))
        except Exception:
            d["scopes"] = ["read"]
        d.pop("token_hash", None)
        d["active"] = bool(d.get("active"))
        out.append(d)
    return out


def revoke_scoped_mcp_key(conn: sqlite3.Connection, key_id: str) -> dict[str, Any]:
    init_mcp_hub_schema(conn)
    row = conn.execute("SELECT id FROM mcp_api_keys WHERE id = ?", (key_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "子钥匙不存在"}
    conn.execute("UPDATE mcp_api_keys SET active = 0 WHERE id = ?", (key_id,))
    conn.commit()
    return {"ok": True}


def authenticate_mcp_token(conn: sqlite3.Connection, raw_token: str) -> dict[str, Any] | None:
    init_mcp_hub_schema(conn)
    tok = str(raw_token or "").strip()
    if not tok:
        return None

    # 1. Check master setting token
    master = get_setting(conn, "mcp_token", "")
    if master and hmac.compare_digest(tok, master):
        return {
            "valid": True,
            "label": "主理人主密钥",
            "username": "admin",
            "role": "super_admin",
            "scopes": {"read", "write", "byoa", "admin"},
        }

    # 2. Check active user personal tokens
    users = conn.execute(
        "SELECT id, username, display_name, role, personal_mcp_token FROM users WHERE active = 1"
    ).fetchall()
    for u in users:
        utok = str(u["personal_mcp_token"] or "").strip()
        if utok and hmac.compare_digest(tok, utok):
            role = str(u["role"] or "member")
            scopes = {"read"} if role == "viewer" else {"read", "write", "byoa"}
            if role == "super_admin":
                scopes.add("admin")
            return {
                "valid": True,
                "label": f"{u['display_name']}个人密钥",
                "username": str(u["username"]),
                "role": role,
                "scopes": scopes,
            }

    # 3. Check scoped API keys
    thash = _hash_token(tok)
    krow = conn.execute("SELECT * FROM mcp_api_keys WHERE token_hash = ? AND active = 1", (thash,)).fetchone()
    if krow:
        try:
            scopes = set(json.loads(krow["scopes_json"] or '["read"]'))
        except Exception:
            scopes = {"read"}
        conn.execute(
            "UPDATE mcp_api_keys SET call_count = call_count + 1, last_used_at = ? WHERE id = ?",
            (now_str(), krow["id"]),
        )
        conn.commit()
        return {
            "valid": True,
            "label": f"子钥匙:{krow['name']}",
            "username": str(krow["owner_username"]),
            "role": "scoped_key",
            "scopes": scopes,
        }
    return None


def record_mcp_call(
    conn: sqlite3.Connection,
    *,
    key_label: str,
    owner_username: str,
    client_ip: str,
    tool_name: str,
    status: str = "ok",
    duration_ms: int = 0,
    summary: str = "",
) -> None:
    init_mcp_hub_schema(conn)
    lid = "mlog_" + secrets.token_hex(5)
    conn.execute(
        """
        INSERT INTO mcp_call_logs(id, key_label, owner_username, client_ip, tool_name, status, duration_ms, summary, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lid,
            str(key_label)[:40],
            str(owner_username)[:32],
            str(client_ip)[:45],
            str(tool_name)[:64],
            str(status)[:16],
            int(duration_ms),
            str(summary)[:160],
            now_str(),
        ),
    )
    conn.execute(
        "DELETE FROM mcp_call_logs WHERE id NOT IN (SELECT id FROM mcp_call_logs ORDER BY created_at DESC LIMIT 300)"
    )
    conn.commit()


def list_mcp_call_logs(conn: sqlite3.Connection, limit: int = 40) -> list[dict[str, Any]]:
    init_mcp_hub_schema(conn)
    rows = conn.execute(
        "SELECT * FROM mcp_call_logs ORDER BY created_at DESC LIMIT ?",
        (max(1, min(200, int(limit))),),
    ).fetchall()
    return [dict(r) for r in rows]
