"""Built-in Plugin: Easy Ledger (随手记账本)."""

from __future__ import annotations

import datetime
import re
import secrets
from typing import Any

from core.db import now_str


def _ensure_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_easy_ledger (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'expense',
            amount REAL NOT NULL DEFAULT 0.0,
            category TEXT NOT NULL DEFAULT '日常',
            note TEXT NOT NULL DEFAULT '',
            happened_date TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _parse_ledger_text(raw: str) -> tuple[str, float, str, str]:
    s = re.sub(r"^(?:帮我)?记一?笔[：:\s]*", "", str(raw or "").strip()).strip()
    m = re.search(r"(\d+(?:\.\d{1,2})?)", s)
    amount = float(m.group(1)) if m else 0.0
    is_income = any(k in s for k in ("收了", "收入", "进账", "卖了", "卖出", "回款", "收款", "赚了", "转账进", "客户付"))
    kind = "income" if is_income else "expense"
    cat = "卖货/回款" if is_income else "耗材采购"
    if any(k in s for k in ("运费", "快递", "顺丰", "寄件")):
        cat = "快递运费"
    elif any(k in s for k in ("服务器", "api", "token", "域名", "云", "软件")):
        cat = "AI/服务器"
    elif any(k in s for k in ("吃", "饭", "咖啡", "打车", "交通")):
        cat = "日常杂费"
    elif any(k in s for k in ("配件", "螺母", "线材", "板", "耗材", "打印", "买")):
        cat = "物料配件"
    elif is_income and any(k in s for k in ("课", "论文", "汇报", "服务", "咨询")):
        cat = "服务/咨询"
    return kind, round(amount, 2), cat, s[:100]


def _month_stats(conn) -> dict[str, float]:
    ym = datetime.date.today().strftime("%Y-%m")
    inc = float(
        conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM mod_easy_ledger WHERE kind='income' AND happened_date LIKE ?",
            (ym + "%",),
        ).fetchone()[0]
    )
    exp = float(
        conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM mod_easy_ledger WHERE kind='expense' AND happened_date LIKE ?",
            (ym + "%",),
        ).fetchone()[0]
    )
    return {"income_month": round(inc, 2), "expense_month": round(exp, 2), "net_month": round(inc - exp, 2)}


def register(ctx) -> None:
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            _ensure_table(conn)
        finally:
            conn.close()

    def _list(query, body, user, ctx):
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                rows = conn.execute("SELECT * FROM mod_easy_ledger ORDER BY happened_date DESC, created_at DESC LIMIT 80").fetchall()
                stats = _month_stats(conn)
                return 200, {"ok": True, "items": [dict(r) for r in rows], "stats": stats}
            finally:
                conn.close()

    def _quick(query, body, user, ctx):
        raw = str(body.get("text") or "").strip()
        if not raw:
            return 400, {"ok": False, "error": "请说一句收支金额，例如：买耗材花了128元"}
        kind, amt, cat, note = _parse_ledger_text(raw)
        if amt <= 0:
            return 400, {"ok": False, "error": "没识别到具体金额数字，请在话里加上金额（如 168元）"}
        lid = "ldg_" + secrets.token_hex(4)
        ts = now_str()
        today = datetime.date.today().strftime("%Y-%m-%d")
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                _ensure_table(conn)
                conn.execute(
                    "INSERT INTO mod_easy_ledger(id, kind, amount, category, note, happened_date, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (lid, kind, amt, cat, note, today, ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM mod_easy_ledger WHERE id = ?", (lid,)).fetchone()
                stats = _month_stats(conn)
                return 200, {"ok": True, "entry": dict(row), **stats}
            finally:
                conn.close()

    def _delete(query, body, user, ctx):
        lid = str(body.get("id") or "").strip()
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                conn.execute("DELETE FROM mod_easy_ledger WHERE id = ?", (lid,))
                conn.commit()
                return 200, {"ok": True}
            finally:
                conn.close()

    ctx.route("GET", "/items", _list)
    ctx.route("POST", "/quick", _quick)
    ctx.route("POST", "/delete", _delete)

    def _summary(conn) -> str:
        _ensure_table(conn)
        st = _month_stats(conn)
        return f"本月随手记账：收入 ¥{st['income_month']}，支出 ¥{st['expense_month']}，净结余 ¥{st['net_month']}。"

    ctx.set_summary_provider(_summary)
