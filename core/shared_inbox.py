"""Cross-Device Temporary File Drop Box (Mobile <-> Cloud <-> Home PC AI via Web & MCP)."""

from __future__ import annotations

import base64
import datetime as dt
import mimetypes
import os
import re
import secrets
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_data_dir, get_db, now_str

MAX_FILE_BYTES = 35 * 1024 * 1024
ALLOWED_TTL_DAYS = {0, 3, 7, 14, 30}
TEXT_EXTS = {
    ".md", ".txt", ".html", ".htm", ".json", ".csv", ".py", ".js", ".ts", ".css",
    ".xml", ".yaml", ".yml", ".sql", ".sh", ".ps1", ".scad", ".log", ".ini", ".toml",
}


def _inbox_dir() -> str:
    d = os.path.join(get_data_dir(), "shared_inbox")
    os.makedirs(d, exist_ok=True)
    return d


def init_shared_inbox_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS shared_inbox_items (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            mime_type TEXT NOT NULL DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            sender_username TEXT NOT NULL DEFAULT 'admin',
            sender_name TEXT NOT NULL DEFAULT '工作室主理人',
            recipient TEXT NOT NULL DEFAULT 'all',
            note TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'web',
            is_pinned INTEGER NOT NULL DEFAULT 0,
            expires_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_shared_inbox_ts ON shared_inbox_items(created_at DESC);
        """
    )
    conn.commit()


def _safe_filename(name: str) -> str:
    base = os.path.basename(str(name or "").strip() or "file.bin")
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", base).strip()
    return cleaned[:120] or "file.bin"


def cleanup_expired_items(conn: sqlite3.Connection) -> int:
    init_shared_inbox_schema(conn)
    now_s = now_str()
    expired = conn.execute(
        "SELECT id, stored_name FROM shared_inbox_items WHERE is_pinned = 0 AND expires_at != '' AND expires_at < ?",
        (now_s,),
    ).fetchall()
    if not expired:
        return 0
    idir = _inbox_dir()
    for r in expired:
        fp = os.path.join(idir, str(r["stored_name"]))
        if os.path.isfile(fp):
            try:
                os.remove(fp)
            except Exception:
                pass
        conn.execute("DELETE FROM shared_inbox_items WHERE id = ?", (r["id"],))
    conn.commit()
    return len(expired)


def save_inbox_file(
    conn: sqlite3.Connection,
    *,
    filename: str,
    raw_bytes: bytes,
    sender_username: str = "admin",
    sender_name: str = "工作室主理人",
    title: str = "",
    note: str = "",
    ttl_days: int = 14,
    source: str = "web",
) -> dict[str, Any]:
    init_shared_inbox_schema(conn)
    if len(raw_bytes) > MAX_FILE_BYTES:
        return {"ok": False, "error": "单个文件不能超过 35 MB（大素材建议走网盘）"}
    if not raw_bytes:
        return {"ok": False, "error": "文件内容为空"}

    clean_name = _safe_filename(filename)
    ext = os.path.splitext(clean_name)[1].lower()
    mime = mimetypes.guess_type(clean_name)[0] or "application/octet-stream"
    iid = "box_" + secrets.token_hex(5)
    stored_name = f"{iid}{ext or '.bin'}"
    dst_path = os.path.join(_inbox_dir(), stored_name)
    with open(dst_path, "wb") as f:
        f.write(raw_bytes)

    clean_ttl = int(ttl_days) if int(ttl_days) in ALLOWED_TTL_DAYS else 14
    expires_at = ""
    if clean_ttl > 0:
        expires_at = (dt.datetime.now() + dt.timedelta(days=clean_ttl)).strftime("%Y-%m-%d %H:%M:%S")
    ts = now_str()
    conn.execute(
        """
        INSERT INTO shared_inbox_items(
            id, title, filename, stored_name, mime_type, size_bytes,
            sender_username, sender_name, recipient, note, source, is_pinned, expires_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'all', ?, ?, ?, ?, ?)
        """,
        (
            iid,
            (str(title or "").strip() or clean_name)[:120],
            clean_name,
            stored_name,
            mime,
            len(raw_bytes),
            sender_username,
            sender_name,
            str(note or "").strip()[:300],
            source,
            1 if clean_ttl == 0 else 0,
            expires_at,
            ts,
        ),
    )
    conn.commit()
    item = next((x for x in list_inbox_files(conn) if x["id"] == iid), None)
    return {"ok": True, "item": item}


def list_inbox_files(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cleanup_expired_items(conn)
    rows = conn.execute(
        "SELECT * FROM shared_inbox_items ORDER BY is_pinned DESC, created_at DESC LIMIT 120"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["is_pinned"] = bool(d.get("is_pinned"))
        d["download_url"] = f"/api/inbox/download/{d['id']}"
        ext = os.path.splitext(str(d["filename"]))[1].lower()
        d["is_text"] = ext in TEXT_EXTS
        out.append(d)
    return out


def get_inbox_file_for_download(conn: sqlite3.Connection, item_id: str) -> tuple[dict[str, Any] | None, str]:
    init_shared_inbox_schema(conn)
    row = conn.execute("SELECT * FROM shared_inbox_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return None, ""
    fp = os.path.join(_inbox_dir(), str(row["stored_name"]))
    if not os.path.isfile(fp):
        return None, ""
    return dict(row), fp


def toggle_pin_inbox_file(conn: sqlite3.Connection, item_id: str, pinned: bool) -> dict[str, Any]:
    init_shared_inbox_schema(conn)
    row = conn.execute("SELECT id FROM shared_inbox_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "文件不存在"}
    conn.execute("UPDATE shared_inbox_items SET is_pinned = ? WHERE id = ?", (1 if pinned else 0, item_id))
    conn.commit()
    return {"ok": True, "is_pinned": bool(pinned)}


def delete_inbox_file(conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
    init_shared_inbox_schema(conn)
    row = conn.execute("SELECT stored_name FROM shared_inbox_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "文件不存在"}
    fp = os.path.join(_inbox_dir(), str(row["stored_name"]))
    if os.path.isfile(fp):
        try:
            os.remove(fp)
        except Exception:
            pass
    conn.execute("DELETE FROM shared_inbox_items WHERE id = ?", (item_id,))
    conn.commit()
    return {"ok": True}


def build_inbox_mcp_tools() -> list[dict[str, Any]]:
    def _t_list(args: dict[str, Any]) -> dict[str, Any]:
        with DB_LOCK:
            conn = get_db()
            try:
                return {"ok": True, "items": list_inbox_files(conn)}
            finally:
                conn.close()

    def _t_upload(args: dict[str, Any]) -> dict[str, Any]:
        fname = str((args or {}).get("filename") or "delivery.txt").strip()
        b64 = str((args or {}).get("content_base64") or "").strip()
        txt = str((args or {}).get("content_text") or "")
        if b64:
            try:
                raw = base64.b64decode(b64)
            except Exception as exc:
                return {"ok": False, "error": f"Base64 解码失败：{exc}"}
        else:
            raw = txt.encode("utf-8")
        with DB_LOCK:
            conn = get_db()
            try:
                return save_inbox_file(
                    conn,
                    filename=fname,
                    raw_bytes=raw,
                    sender_username="mcp",
                    sender_name=str((args or {}).get("sender_name") or "本机 AI / MCP"),
                    title=str((args or {}).get("title") or ""),
                    note=str((args or {}).get("note") or ""),
                    ttl_days=int((args or {}).get("ttl_days") or 14),
                    source="mcp",
                )
            finally:
                conn.close()

    def _t_pull(args: dict[str, Any]) -> dict[str, Any]:
        iid = str((args or {}).get("item_id") or "").strip()
        with DB_LOCK:
            conn = get_db()
            try:
                item, fp = get_inbox_file_for_download(conn, iid)
            finally:
                conn.close()
        if not item or not fp:
            return {"ok": False, "error": "文件不存在或已过期清理"}
        ext = os.path.splitext(str(item["filename"]))[1].lower()
        out: dict[str, Any] = {"ok": True, "item": item}
        if ext in TEXT_EXTS and int(item["size_bytes"]) <= 512_000:
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                out["content_text"] = f.read()
        elif bool((args or {}).get("include_base64")) and int(item["size_bytes"]) <= 5 * 1024 * 1024:
            with open(fp, "rb") as f:
                out["content_base64"] = base64.b64encode(f.read()).decode("ascii")
        return out

    return [
        {
            "name": "list_shared_inbox",
            "description": "查看跨端文件投递箱中手机、网页和本机 AI 互传的临时文件列表。",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list,
        },
        {
            "name": "upload_shared_file",
            "description": "向跨端文件投递箱投递文档、代码或成果文件，供手机/电脑网页端直接下载查看。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string"},
                    "content_text": {"type": "string", "description": "纯文本/Markdown/JSON 内容"},
                    "content_base64": {"type": "string", "description": "可选：二进制文件 Base64"},
                    "title": {"type": "string"},
                    "note": {"type": "string"},
                    "ttl_days": {"type": "integer", "description": "保留天数：0/3/7/14/30"},
                },
                "required": ["filename"],
            },
            "handler": _t_upload,
        },
        {
            "name": "pull_delivered_file",
            "description": "拉取跨端投递箱里的文件内容或下载信息。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string"},
                    "include_base64": {"type": "boolean"},
                },
                "required": ["item_id"],
            },
            "handler": _t_pull,
        },
    ]
