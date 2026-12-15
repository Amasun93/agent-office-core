"""SQLite WAL storage, authentication, sessions, and system settings."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from typing import Any

DB_LOCK = threading.RLock()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(BASE_DIR, "data")

VALID_PRESENCE = {
    "office": {"label": "在办公室", "dot": "#16A34A", "desc": "实体工位在岗"},
    "remote": {"label": "远程连线", "dot": "#0284C7", "desc": "远程协作中"},
    "web": {"label": "手机/网页在线", "dot": "#6366F1", "desc": "移动端或网页在线"},
    "meeting": {"label": "开会 / 沟通中", "dot": "#E11D48", "desc": "会议沟通暂勿打扰"},
    "focus": {"label": "深度专注", "dot": "#CA8A04", "desc": "专注处理任务中"},
    "out": {"label": "外出出勤", "dot": "#D97706", "desc": "外出办事 / 现场对接"},
    "away": {"label": "休息 / 离线", "dot": "#6E6E73", "desc": "暂离工位"},
}


def get_data_dir() -> str:
    d = os.environ.get("AGENT_OFFICE_DATA_DIR", "").strip() or DEFAULT_DATA_DIR
    os.makedirs(d, exist_ok=True)
    return d


def get_db_path() -> str:
    return os.path.join(get_data_dir(), "agent_office.sqlite3")


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = str(stored_hash or "").split("$")
        if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
            return False
        _, salt_hex, expected_hex = parts
        actual = hash_password(password, salt=salt_hex)
        return hmac.compare_digest(actual, stored_hash)
    except Exception:
        return False


def init_core_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sys_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'super_admin',
            presence_status TEXT NOT NULL DEFAULT 'office',
            presence_note TEXT NOT NULL DEFAULT '',
            must_change_pwd INTEGER NOT NULL DEFAULT 1,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            username TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_auth_sessions_exp ON auth_sessions(expires_at);
        """
    )

    ts = now_str()
    defaults = {
        "studio_name": "我的数字工作室",
        "lounge_mode": "manual",
        "voice_enabled": "0",
        "onboarding_completed": "0",
        "onboarding_checklist_dismissed": "0",
        "enabled_plugins_json": "[]",
        "opened_offices_json": "[]",
        "mcp_token": "aoc_" + secrets.token_hex(16),
    }
    for k, v in defaults.items():
        conn.execute(
            "INSERT OR IGNORE INTO sys_settings(key, value, updated_at) VALUES (?, ?, ?)",
            (k, v, ts),
        )

    admin_exists = conn.execute("SELECT 1 FROM users WHERE username = 'admin'").fetchone()
    if not admin_exists:
        conn.execute(
            """
            INSERT INTO users
                (id, username, display_name, password_hash, role, presence_status, presence_note, must_change_pwd, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "usr_admin",
                "admin",
                "工作室主理人",
                hash_password("admin123"),
                "super_admin",
                "office",
                "",
                1,
                1,
                ts,
            ),
        )
    conn.commit()


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM sys_settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    ts = now_str()
    conn.execute(
        """
        INSERT INTO sys_settings(key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, str(value), ts),
    )


def get_all_settings(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM sys_settings").fetchall()
    return {str(r["key"]): str(r["value"]) for r in rows}


def authenticate_user(conn: sqlite3.Connection, username: str, password: str) -> dict[str, Any] | None:
    uname = str(username or "").strip().lower()
    row = conn.execute(
        "SELECT * FROM users WHERE lower(username) = ? AND active = 1",
        (uname,),
    ).fetchone()
    if not row:
        return None
    if not verify_password(password, str(row["password_hash"])):
        return None
    return _user_public(row)


def create_session(conn: sqlite3.Connection, user_id: str, username: str, ttl_seconds: int = 2592000) -> str:
    token = "sess_" + secrets.token_urlsafe(32)
    exp = int(time.time()) + ttl_seconds
    conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (int(time.time()),))
    conn.execute(
        "INSERT INTO auth_sessions(token, user_id, username, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
        (token, user_id, username, exp, now_str()),
    )
    conn.commit()
    return token


def get_user_by_session(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    if not token:
        return None
    row = conn.execute(
        """
        SELECT u.*, s.expires_at FROM auth_sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ? AND u.active = 1
        """,
        (token,),
    ).fetchone()
    if not row:
        return None
    if int(row["expires_at"]) < int(time.time()):
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
        conn.commit()
        return None
    return _user_public(row)


def revoke_session(conn: sqlite3.Connection, token: str) -> None:
    if token:
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
        conn.commit()


def update_user_profile(
    conn: sqlite3.Connection,
    user_id: str,
    *,
    display_name: str | None = None,
    presence_status: str | None = None,
    presence_note: str | None = None,
) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return None
    dn = str(display_name).strip()[:32] if display_name is not None and str(display_name).strip() else str(row["display_name"])
    ps = str(presence_status).strip() if presence_status is not None else str(row["presence_status"])
    if ps not in VALID_PRESENCE:
        ps = str(row["presence_status"])
    pn = str(presence_note).strip()[:60] if presence_note is not None else str(row["presence_note"])
    conn.execute(
        "UPDATE users SET display_name = ?, presence_status = ?, presence_note = ? WHERE id = ?",
        (dn, ps, pn, user_id),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user_public(updated)


def change_user_password(conn: sqlite3.Connection, user_id: str, old_password: str, new_password: str) -> tuple[bool, str]:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return False, "账号不存在"
    if not verify_password(old_password, str(row["password_hash"])):
        return False, "当前密码不正确"
    np = str(new_password or "")
    if len(np) < 6:
        return False, "新密码至少需要 6 位字符"
    conn.execute(
        "UPDATE users SET password_hash = ?, must_change_pwd = 0 WHERE id = ?",
        (hash_password(np), user_id),
    )
    conn.commit()
    return True, "密码修改成功"


def list_active_humans(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM users WHERE active = 1 ORDER BY created_at ASC").fetchall()
    return [_user_public(r) for r in rows]


def _user_public(row: sqlite3.Row) -> dict[str, Any]:
    ps = str(row["presence_status"] or "office")
    meta = VALID_PRESENCE.get(ps, VALID_PRESENCE["office"])
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "display_name": str(row["display_name"]),
        "role": str(row["role"]),
        "presence_status": ps,
        "presence_label": meta["label"],
        "presence_dot": meta["dot"],
        "presence_note": str(row["presence_note"] or ""),
        "must_change_pwd": bool(row["must_change_pwd"]),
    }
