"""Built-in Plugin: Zero-Dependency AI Mailbox with Beginner 3-Step Guide."""

from __future__ import annotations

import base64
import email
import hashlib
import imaplib
import json
import os
import re
import secrets
import smtplib
import ssl
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

from core import llm_gateway
from core.db import get_data_dir, now_str

MAIL_PRESETS: dict[str, dict[str, Any]] = {
    "qq": {
        "label": "QQ 邮箱",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "guide": "网页登录 mail.qq.com → 右上角【设置】→【账号】→ 向下找到 POP3/IMAP/SMTP → 开启「IMAP/SMTP服务」→ 微信扫码获取 16 位授权码粘贴即可（不是QQ登录密码）。",
    },
    "foxmail": {
        "label": "Foxmail 邮箱",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "guide": "Foxmail 底层与 QQ 邮箱互通：进网页版设置 → 账号 → 开启 IMAP/SMTP 后复制 16 位授权码即可。",
    },
    "163": {
        "label": "网易 163 邮箱",
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "smtp_host": "smtp.163.com",
        "smtp_port": 465,
        "guide": "网页登录 mail.163.com →【设置】→【POP3/SMTP/IMAP】→ 开启「IMAP/SMTP服务」→ 新增授权密码并复制。",
    },
    "exmail_qq": {
        "label": "腾讯企业邮箱",
        "imap_host": "imap.exmail.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.exmail.qq.com",
        "smtp_port": 465,
        "guide": "登录企业微信/腾讯企业邮网页版 → 设置 → 客户端设置 / 微信绑定安全登录后生成客户端专用密码。",
    },
    "custom": {
        "label": "其他邮箱（自定义）",
        "imap_host": "",
        "imap_port": 993,
        "smtp_host": "",
        "smtp_port": 465,
        "guide": "展开下方高级配置，填入你邮箱服务商提供的 IMAP/SMTP 服务器地址与授权码。",
    },
}


def _secret_file() -> str:
    return os.path.join(get_data_dir(), "mail_account.json")


def _key_file() -> str:
    return os.path.join(get_data_dir(), ".mail_key.bin")


def _load_xor_key() -> bytes:
    kf = _key_file()
    if os.path.isfile(kf):
        with open(kf, "rb") as f:
            raw = f.read()
        if len(raw) >= 32:
            return raw
    key = os.urandom(32)
    with open(kf, "wb") as f:
        f.write(key)
    try:
        os.chmod(kf, 0o600)
    except Exception:
        pass
    return key


def _seal_secret(plain: str) -> str:
    if not plain:
        return ""
    key = _load_xor_key()
    data = plain.encode("utf-8")
    pad = hashlib.sha256(key + str(len(data)).encode("ascii")).digest()
    xored = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(data))
    return base64.urlsafe_b64encode(xored).decode("ascii")


def _unseal_secret(token: str) -> str:
    if not token:
        return ""
    try:
        key = _load_xor_key()
        xored = base64.urlsafe_b64decode(token.encode("ascii"))
        pad = hashlib.sha256(key + str(len(xored)).encode("ascii")).digest()
        plain = bytes(b ^ pad[i % len(pad)] for i, b in enumerate(xored))
        return plain.decode("utf-8")
    except Exception:
        return ""


def _load_account() -> dict[str, Any]:
    sf = _secret_file()
    if os.path.isfile(sf):
        try:
            with open(sf, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "provider": "qq",
        "email": "",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "secret_sealed": "",
        "last_sync_at": "",
        "last_error": "",
    }


def _save_account(cfg: dict[str, Any]) -> None:
    sf = _secret_file()
    with open(sf, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(sf, 0o600)
    except Exception:
        pass


def _public_account(cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider": cfg.get("provider", "qq"),
        "email": cfg.get("email", ""),
        "imap_host": cfg.get("imap_host", "imap.qq.com"),
        "imap_port": int(cfg.get("imap_port", 993)),
        "smtp_host": cfg.get("smtp_host", "smtp.qq.com"),
        "smtp_port": int(cfg.get("smtp_port", 465)),
        "has_secret": bool(cfg.get("secret_sealed")),
        "last_sync_at": cfg.get("last_sync_at", ""),
        "last_error": cfg.get("last_error", ""),
    }


def _ensure_tables(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mod_mail_messages (
            id TEXT PRIMARY KEY,
            uid TEXT NOT NULL DEFAULT '',
            sender TEXT NOT NULL,
            sender_email TEXT NOT NULL DEFAULT '',
            subject TEXT NOT NULL,
            snippet TEXT NOT NULL DEFAULT '',
            body_text TEXT NOT NULL DEFAULT '',
            tag TEXT NOT NULL DEFAULT '普通',
            received_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mod_mail_drafts (
            id TEXT PRIMARY KEY,
            reply_to_id TEXT NOT NULL DEFAULT '',
            to_email TEXT NOT NULL,
            subject TEXT NOT NULL,
            body_text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft',
            sent_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _decode_mime(val: str) -> str:
    if not val:
        return ""
    parts = []
    for chunk, enc in decode_header(val):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _extract_plain_body(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            if ctype == "text/plain":
                payload = part.get_payload(decode=True) or b""
                cs = part.get_content_charset() or "utf-8"
                return payload.decode(cs, errors="ignore").strip()
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True) or b""
                cs = part.get_content_charset() or "utf-8"
                txt = re.sub(r"<[^>]+>", " ", payload.decode(cs, errors="ignore"))
                return re.sub(r"\s+", " ", txt).strip()
        return ""
    payload = msg.get_payload(decode=True) or b""
    cs = msg.get_content_charset() or "utf-8"
    txt = payload.decode(cs, errors="ignore")
    if msg.get_content_type() == "text/html":
        txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _classify_mail(subject: str, body: str) -> str:
    combo = f"{subject} {body[:300]}"
    if any(k in combo for k in ("发票", "数电票", "报销", "账单", "付款", "收款", "对账")):
        return "💰 发票/账单"
    if any(k in combo for k in ("合同", "签约", "报价", "方案", "合作", "审核")):
        return "📄 业务重要"
    if any(k in combo for k in ("快递", "发货", "订单", "闲鱼", "物流")):
        return "📦 订单物流"
    return "✉️ 普通邮件"


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_tables(conn)
        finally:
            conn.close()

    def _overview(query, body, user, ctx):
        cfg = _load_account()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                mails = [dict(r) for r in conn.execute("SELECT * FROM mod_mail_messages ORDER BY received_at DESC LIMIT 30").fetchall()]
                drafts = [dict(r) for r in conn.execute("SELECT * FROM mod_mail_drafts ORDER BY created_at DESC LIMIT 20").fetchall()]
                summary_text = (
                    f"已连接邮箱 {cfg.get('email')}，共拉取 {len(mails)} 封邮件，{len([d for d in drafts if d['status']=='draft'])} 封待确认草稿。"
                    if cfg.get("email") and cfg.get("secret_sealed")
                    else "邮箱尚未完成授权码绑定，可前往「📧 AI 邮箱助手」按 3 步引导接入。"
                )
                return 200, {
                    "ok": True,
                    "account": _public_account(cfg),
                    "presets": MAIL_PRESETS,
                    "messages": mails,
                    "drafts": drafts,
                    "summary_text": summary_text,
                }
            finally:
                conn.close()

    def _save_config(query, body, user, ctx):
        cfg = _load_account()
        prov = str(body.get("provider") or cfg.get("provider") or "qq").strip()
        preset = MAIL_PRESETS.get(prov, MAIL_PRESETS["custom"])
        cfg["provider"] = prov
        if "email" in body:
            cfg["email"] = str(body["email"] or "").strip()
        cfg["imap_host"] = str(body.get("imap_host") or preset["imap_host"] or cfg.get("imap_host") or "").strip()
        cfg["imap_port"] = int(body.get("imap_port") or preset["imap_port"] or 993)
        cfg["smtp_host"] = str(body.get("smtp_host") or preset["smtp_host"] or cfg.get("smtp_host") or "").strip()
        cfg["smtp_port"] = int(body.get("smtp_port") or preset["smtp_port"] or 465)
        if body.get("auth_code"):
            cfg["secret_sealed"] = _seal_secret(str(body["auth_code"]).strip())
        elif body.get("clear_secret"):
            cfg["secret_sealed"] = ""
        cfg["last_error"] = ""
        _save_account(cfg)
        return 200, {"ok": True, "account": _public_account(cfg)}

    def _sync_inbox(query, body, user, ctx):
        cfg = _load_account()
        addr = cfg.get("email", "").strip()
        secret = _unseal_secret(cfg.get("secret_sealed", ""))
        host = cfg.get("imap_host", "").strip()
        port = int(cfg.get("imap_port", 993) or 993)
        if not addr or not secret or not host:
            return 400, {"ok": False, "error": "请先填好邮箱地址和 16 位授权码"}

        fetched: list[dict[str, Any]] = []
        try:
            ssl_ctx = ssl.create_default_context()
            with imaplib.IMAP4_SSL(host, port, ssl_context=ssl_ctx, timeout=12) as imap:
                imap.login(addr, secret)
                imap.select("INBOX", readonly=True)
                status, data = imap.search(None, "ALL")
                if status == "OK" and data and data[0]:
                    ids = data[0].split()[-10:]
                    for num in reversed(ids):
                        st2, raw_parts = imap.fetch(num, "(RFC822)")
                        if st2 != "OK" or not raw_parts:
                            continue
                        raw_bytes = raw_parts[0][1] if isinstance(raw_parts[0], tuple) else b""
                        if not raw_bytes:
                            continue
                        msg = email.message_from_bytes(raw_bytes)
                        subj = _decode_mime(msg.get("Subject") or "(无主题)")
                        frm_raw = _decode_mime(msg.get("From") or "")
                        sname, semail = parseaddr(frm_raw)
                        body_txt = _extract_plain_body(msg)[:3000]
                        uid_s = num.decode("ascii", "ignore")
                        fetched.append({
                            "id": "ml_" + hashlib.md5(f"{addr}:{uid_s}:{subj}".encode("utf-8")).hexdigest()[:12],
                            "uid": uid_s,
                            "sender": sname or semail or frm_raw,
                            "sender_email": semail,
                            "subject": subj[:160],
                            "snippet": body_txt[:140],
                            "body_text": body_txt,
                            "tag": _classify_mail(subj, body_txt),
                            "received_at": now_str(),
                        })
        except Exception as exc:
            cfg["last_error"] = str(exc)[:180]
            _save_account(cfg)
            return 400, {"ok": False, "error": f"连接邮箱失败（请核对是否开启 IMAP 并使用了授权码而非登录密码）：{str(exc)[:120]}"}

        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                ts = now_str()
                for m in fetched:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO mod_mail_messages
                            (id, uid, sender, sender_email, subject, snippet, body_text, tag, received_at, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (m["id"], m["uid"], m["sender"], m["sender_email"], m["subject"], m["snippet"], m["body_text"], m["tag"], m["received_at"], ts),
                    )
                conn.commit()
            finally:
                conn.close()
        cfg["last_sync_at"] = now_str()
        cfg["last_error"] = ""
        _save_account(cfg)
        return 200, {"ok": True, "synced": len(fetched), "account": _public_account(cfg)}

    def _draft_reply(query, body, user, ctx):
        mail_id = str(body.get("mail_id") or "").strip()
        instruction = str(body.get("instruction") or body.get("text") or "").strip()
        to_email = str(body.get("to_email") or "").strip()
        subject = str(body.get("subject") or "").strip()
        if not instruction:
            return 400, {"ok": False, "error": "请用一句话告诉 AI 你想怎么回这封邮件"}

        orig_mail = None
        if mail_id:
            with ctx.db_lock:
                conn = ctx.get_db()
                try:
                    row = conn.execute("SELECT * FROM mod_mail_messages WHERE id = ?", (mail_id,)).fetchone()
                    if row:
                        orig_mail = dict(row)
                finally:
                    conn.close()
        if orig_mail:
            to_email = to_email or orig_mail["sender_email"]
            subject = subject or (f"Re: {orig_mail['subject']}" if not orig_mail["subject"].startswith("Re:") else orig_mail["subject"])
        if not to_email:
            return 400, {"ok": False, "error": "缺少收件人邮箱地址"}

        draft_body = f"您好，\n\n关于「{subject or '沟通事项'}」，回复如下：\n{instruction}\n\n如有疑问请随时联系。"
        if llm_gateway.is_llm_ready("primary"):
            prompt = (
                f"请根据主理人的口头意思写一封简洁得体的中文回复邮件（只写正文，不要编造未提及的数字或承诺）：\n"
                f"收件人：{to_email}\n主题：{subject}\n原邮件摘要：{(orig_mail or {}).get('snippet', '')}\n主理人要求：{instruction}"
            )
            res = llm_gateway.chat_completion([{"role": "user", "content": prompt}], slot="primary", temperature=0.4, max_tokens=600, timeout=25)
            if res.get("ok") and res.get("content"):
                draft_body = str(res["content"]).strip()

        did = "drf_" + secrets.token_hex(4)
        ts = now_str()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_tables(conn)
                conn.execute(
                    """
                    INSERT INTO mod_mail_drafts(id, reply_to_id, to_email, subject, body_text, status, sent_at, created_at)
                    VALUES (?, ?, ?, ?, ?, 'draft', '', ?)
                    """,
                    (did, mail_id, to_email, subject or "回复沟通", draft_body, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_mail_drafts WHERE id = ?", (did,)).fetchone()
                return 200, {"ok": True, "draft": dict(row)}
            finally:
                conn.close()

    def _send_draft(query, body, user, ctx):
        did = str(body.get("id") or "").strip()
        edited_body = body.get("body_text")
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                row = conn.execute("SELECT * FROM mod_mail_drafts WHERE id = ?", (did,)).fetchone()
                if not row:
                    return 404, {"ok": False, "error": "草稿不存在"}
                draft = dict(row)
            finally:
                conn.close()

        cfg = _load_account()
        addr = cfg.get("email", "").strip()
        secret = _unseal_secret(cfg.get("secret_sealed", ""))
        shost = cfg.get("smtp_host", "").strip()
        sport = int(cfg.get("smtp_port", 465) or 465)
        if not addr or not secret or not shost:
            return 400, {"ok": False, "error": "请先配置并保存发件邮箱授权码"}

        final_body = str(edited_body if edited_body is not None else draft["body_text"])
        msg = EmailMessage()
        msg["From"] = addr
        msg["To"] = draft["to_email"]
        msg["Subject"] = draft["subject"]
        msg.set_content(final_body, charset="utf-8")

        try:
            ssl_ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(shost, sport, context=ssl_ctx, timeout=15) as smtp:
                smtp.login(addr, secret)
                smtp.send_message(msg)
        except Exception as exc:
            return 400, {"ok": False, "error": f"发信失败：{str(exc)[:120]}"}

        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute(
                    "UPDATE mod_mail_drafts SET status = 'sent', body_text = ?, sent_at = ? WHERE id = ?",
                    (final_body, now_str(), did),
                )
                conn.commit()
            finally:
                conn.close()
        return 200, {"ok": True, "message": f"已确认发送给 {draft['to_email']}"}

    ctx.route("GET", "/overview", _overview)
    ctx.route("POST", "/config", _save_config)
    ctx.route("POST", "/sync", _sync_inbox)
    ctx.route("POST", "/draft", _draft_reply)
    ctx.route("POST", "/send", _send_draft)

    def _summary(conn) -> str:
        _ensure_tables(conn)
        cnt = int(conn.execute("SELECT COUNT(*) FROM mod_mail_messages").fetchone()[0])
        drf = int(conn.execute("SELECT COUNT(*) FROM mod_mail_drafts WHERE status='draft'").fetchone()[0])
        cfg = _load_account()
        if not cfg.get("email"):
            return "AI 邮箱尚未绑定账号。"
        return f"已绑定邮箱 {cfg['email']}，本地缓存 {cnt} 封邮件、{drf} 封待发草稿。"

    ctx.set_summary_provider(_summary)
