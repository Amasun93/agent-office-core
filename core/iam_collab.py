"""Lightweight Multi-Member Collaborator Accounts & Per-Member Personal MCP Tokens."""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

from core.db import get_setting, hash_password, now_str, set_setting

VALID_ROLES = {"super_admin", "member", "viewer"}


def init_iam_schema(conn: sqlite3.Connection) -> None:
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "personal_mcp_token" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN personal_mcp_token TEXT NOT NULL DEFAULT ''")

    # Sync admin personal_mcp_token with sys_settings.mcp_token if empty
    master_tok = get_setting(conn, "mcp_token", "")
    rows = conn.execute("SELECT id, username, personal_mcp_token FROM users").fetchall()
    for r in rows:
        cur_tok = str(r["personal_mcp_token"] or "").strip()
        if not cur_tok:
            tok = master_tok if (r["username"] == "admin" and master_tok) else ("aoc_u_" + secrets.token_hex(16))
            conn.execute("UPDATE users SET personal_mcp_token = ? WHERE id = ?", (tok, r["id"]))
    conn.commit()


def ensure_user_mcp_token(conn: sqlite3.Connection, username: str) -> str:
    init_iam_schema(conn)
    row = conn.execute("SELECT id, username, personal_mcp_token FROM users WHERE username = ?", (username,)).fetchone()
    if not row:
        return get_setting(conn, "mcp_token", "")
    tok = str(row["personal_mcp_token"] or "").strip()
    if not tok:
        tok = "aoc_u_" + secrets.token_hex(16)
        conn.execute("UPDATE users SET personal_mcp_token = ? WHERE id = ?", (tok, row["id"]))
        conn.commit()
    return tok


def rotate_user_mcp_token(conn: sqlite3.Connection, username: str) -> str:
    init_iam_schema(conn)
    new_tok = ("aoc_" if username == "admin" else "aoc_u_") + secrets.token_hex(16)
    conn.execute("UPDATE users SET personal_mcp_token = ? WHERE username = ?", (new_tok, username))
    if username == "admin":
        set_setting(conn, "mcp_token", new_tok)
    conn.commit()
    return new_tok


def list_users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_iam_schema(conn)
    rows = conn.execute(
        """
        SELECT id, username, display_name, role, presence_status, presence_note, active, created_at
        FROM users ORDER BY CASE WHEN username='admin' THEN 0 ELSE 1 END, created_at ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["active"] = bool(d.get("active"))
        out.append(d)
    return out


def create_collaborator(
    conn: sqlite3.Connection,
    *,
    username: str,
    display_name: str,
    password: str,
    role: str = "member",
) -> dict[str, Any]:
    init_iam_schema(conn)
    uname = str(username or "").strip()[:32]
    dname = str(display_name or uname).strip()[:32]
    pwd = str(password or "").strip()
    clean_role = role if role in VALID_ROLES else "member"

    if len(uname) < 2 or not all(c.isalnum() or c in ("_", "-") for c in uname):
        return {"ok": False, "error": "账号名需 2~32 位字母、数字、下划线或横线"}
    if len(pwd) < 6:
        return {"ok": False, "error": "初始密码至少需要 6 位"}

    exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone()
    if exists:
        return {"ok": False, "error": f"账号 {uname} 已存在"}

    uid = "usr_" + secrets.token_hex(5)
    tok = "aoc_u_" + secrets.token_hex(16)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO users(
            id, username, display_name, password_hash, role,
            presence_status, presence_note, must_change_pwd, active, personal_mcp_token, created_at
        ) VALUES (?, ?, ?, ?, ?, 'office', '', 0, 1, ?, ?)
        """,
        (uid, uname, dname, hash_password(pwd), clean_role, tok, ts),
    )
    conn.commit()
    user = next((u for u in list_users(conn) if u["id"] == uid), None)
    return {"ok": True, "user": user}


def toggle_user_active(conn: sqlite3.Connection, user_id: str, active: bool) -> dict[str, Any]:
    init_iam_schema(conn)
    row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "账号不存在"}
    if row["username"] == "admin":
        return {"ok": False, "error": "主理人账号不可停用"}
    conn.execute("UPDATE users SET active = ? WHERE id = ?", (1 if active else 0, user_id))
    conn.commit()
    return {"ok": True, "active": bool(active)}
