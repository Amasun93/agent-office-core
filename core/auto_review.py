"""24h Event-Gated Employee Auto-Review, Two-Tier Safety Audit & Morning Voice Briefing."""

from __future__ import annotations

import datetime as dt
import json
import re
import secrets
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_db, get_setting, now_str, set_setting

HIGH_RISK_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("涉及岗位职责或团队分工调整", ("修改岗位", "改jd", "变更岗位职责", "解雇员工", "下线数字员工")),
    ("涉及对外发布或人工把关底线", ("自动发布", "直接发布", "跳过草稿", "取消审核", "无需审核")),
    ("涉及财务、报价或合同条款", ("修改报价", "调整价格", "收费标准", "收款账户", "合同条款")),
    ("涉及账号密钥或删除业务数据", ("api_key", "access_token", "删除记忆", "清空数据", "批量删除")),
)

LOW_SIGNAL_PHRASES = ("继续保持", "明天继续努力", "多加小心", "按流程处理就好", "注意细节")


def init_auto_review_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS emp_work_receipts (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            agent_alias TEXT NOT NULL,
            task_title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'chat',
            outcome TEXT NOT NULL DEFAULT 'done',
            reviewed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_receipts_rev ON emp_work_receipts(reviewed, created_at);

        CREATE TABLE IF NOT EXISTS emp_review_runs (
            id TEXT PRIMARY KEY,
            period_type TEXT NOT NULL DEFAULT 'daily',
            status TEXT NOT NULL,
            receipts_scanned INTEGER NOT NULL DEFAULT 0,
            approved_count INTEGER NOT NULL DEFAULT 0,
            intercepted_count INTEGER NOT NULL DEFAULT 0,
            summary_text TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS emp_review_items (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            agent_alias TEXT NOT NULL,
            proposed_title TEXT NOT NULL,
            proposed_rule TEXT NOT NULL,
            risk_level TEXT NOT NULL DEFAULT 'low',
            status TEXT NOT NULL DEFAULT 'auto_approved',
            memory_id TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def record_work_receipt(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    agent_alias: str,
    task_title: str,
    summary: str = "",
    source: str = "chat",
    outcome: str = "done",
) -> dict[str, Any]:
    init_auto_review_schema(conn)
    rid = "rcpt_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO emp_work_receipts(id, agent_id, agent_alias, task_title, summary, source, outcome, reviewed, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (rid, agent_id, agent_alias, str(task_title or "日常任务")[:60], str(summary or "")[:240], source[:32], outcome[:16], ts),
    )
    conn.commit()
    return {"id": rid, "agent_id": agent_id, "agent_alias": agent_alias, "task_title": task_title[:60], "created_at": ts}


def _check_high_risk(text: str) -> str:
    low = str(text or "").lower()
    for reason, kws in HIGH_RISK_RULES:
        if any(k in low for k in kws):
            return reason
    return ""


def _is_low_signal(text: str) -> bool:
    s = str(text or "").strip()
    if len(s) < 6:
        return True
    return any(p in s for p in LOW_SIGNAL_PHRASES) and len(s) < 22


def run_auto_review(*, allow_llm: bool = True, period_type: str = "daily") -> dict[str, Any]:
    """Run event-gated review: 0 LLM cost when no new receipts exist."""
    from core import cogmem_gherkin, llm_gateway

    with DB_LOCK:
        conn = get_db()
        try:
            init_auto_review_schema(conn)
            pending = conn.execute(
                "SELECT * FROM emp_work_receipts WHERE reviewed = 0 ORDER BY created_at ASC LIMIT 40"
            ).fetchall()
            receipts = [dict(r) for r in pending]
        finally:
            conn.close()

    run_id = "rev_" + secrets.token_hex(5)
    ts = now_str()

    if not receipts:
        msg = "本周期暂无新增作业回执，已静默跳过复盘（0 Token 消耗）。"
        with DB_LOCK:
            conn = get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO emp_review_runs(id, period_type, status, receipts_scanned, approved_count, intercepted_count, summary_text, created_at)
                    VALUES (?, ?, 'skipped_idle', 0, 0, 0, ?, ?)
                    """,
                    (run_id, period_type, msg, ts),
                )
                conn.commit()
            finally:
                conn.close()
        return {"ok": True, "status": "skipped_idle", "run_id": run_id, "message": msg}

    # Group receipts by agent outside DB_LOCK
    by_agent: dict[str, list[dict[str, Any]]] = {}
    for r in receipts:
        by_agent.setdefault(r["agent_id"], []).append(r)

    proposals: list[dict[str, Any]] = []
    for aid, grp in by_agent.items():
        alias = grp[0]["agent_alias"]
        bullets = "\n".join(f"- {g['task_title']} ({g['summary'][:80]})" for g in grp[:8])
        rule_txt = ""
        title_txt = f"{alias}工作复盘准则"

        if allow_llm and llm_gateway.is_llm_ready("fast"):
            prompt = (
                f"你是工作室质量复盘官。以下为员工「{alias}」近期的完成回执：\n{bullets}\n\n"
                "请提炼 1 条具体可落地、非空话的工作改进经验（不超过60字）。"
                '只输出 JSON: {"title":"6-14字标题","rule":"具体遇到什么情况应该怎么做"}'
            )
            res = llm_gateway.chat_completion(
                messages=[{"role": "user", "content": prompt}],
                slot="fast",
                max_tokens=180,
                temperature=0.2,
            )
            if res.get("ok") and res.get("content"):
                m = re.search(r"\{.*\}", res["content"], re.S)
                if m:
                    try:
                        obj = json.loads(m.group(0))
                        title_txt = str(obj.get("title") or title_txt).strip()[:28]
                        rule_txt = str(obj.get("rule") or "").strip()[:140]
                    except Exception:
                        pass

        if not rule_txt:
            sample = grp[-1]
            title_txt = f"复盘：{sample['task_title'][:14]}"
            rule_txt = f"承接「{sample['task_title']}」类任务时，先核验前置清单再按标准格式交付并留存回执。"

        proposals.append({"agent_id": aid, "agent_alias": alias, "title": title_txt, "rule": rule_txt})

    approved_cnt = 0
    intercepted_cnt = 0
    created_items: list[dict[str, Any]] = []

    with DB_LOCK:
        conn = get_db()
        try:
            init_auto_review_schema(conn)
            for p in proposals:
                item_id = "rvi_" + secrets.token_hex(5)
                risk = _check_high_risk(p["title"] + " " + p["rule"])
                if risk:
                    intercepted_cnt += 1
                    st = "pending_approval"
                    mem_id = ""
                    reason = risk
                elif _is_low_signal(p["rule"]):
                    st = "auto_rejected_low_signal"
                    mem_id = ""
                    reason = "信息量过低已过滤"
                else:
                    up = cogmem_gherkin.upsert_memory(
                        conn,
                        agent_id=p["agent_id"],
                        title=p["title"],
                        content=p["rule"],
                        tier="experience",
                        origin="auto_review",
                        force_direct=True,
                    )
                    mem_id = str((up.get("memory") or {}).get("id") or "")
                    st = "auto_approved"
                    reason = "已安全写入员工经验本（可随时一键撤销纠偏）"
                    approved_cnt += 1

                conn.execute(
                    """
                    INSERT INTO emp_review_items(
                        id, run_id, agent_id, agent_alias, proposed_title, proposed_rule,
                        risk_level, status, memory_id, reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        run_id,
                        p["agent_id"],
                        p["agent_alias"],
                        p["title"],
                        p["rule"],
                        "high" if risk else "low",
                        st,
                        mem_id,
                        reason,
                        ts,
                    ),
                )
                created_items.append({
                    "id": item_id,
                    "agent_alias": p["agent_alias"],
                    "proposed_title": p["title"],
                    "proposed_rule": p["rule"],
                    "status": st,
                    "memory_id": mem_id,
                    "reason": reason,
                })

            for r in receipts:
                conn.execute("UPDATE emp_work_receipts SET reviewed = 1 WHERE id = ?", (r["id"],))

            sum_txt = f"扫描 {len(receipts)} 条作业回执：自动采纳 {approved_cnt} 条经验，风控拦截 {intercepted_cnt} 条待确认。"
            conn.execute(
                """
                INSERT INTO emp_review_runs(id, period_type, status, receipts_scanned, approved_count, intercepted_count, summary_text, created_at)
                VALUES (?, ?, 'completed', ?, ?, ?, ?, ?)
                """,
                (run_id, period_type, len(receipts), approved_cnt, intercepted_cnt, sum_txt, ts),
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "ok": True,
        "status": "completed",
        "run_id": run_id,
        "receipts_scanned": len(receipts),
        "approved_count": approved_cnt,
        "intercepted_count": intercepted_cnt,
        "summary_text": sum_txt,
        "items": created_items,
    }


def rollback_review_item(conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
    from core import cogmem_gherkin

    init_auto_review_schema(conn)
    row = conn.execute("SELECT * FROM emp_review_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "复盘条目不存在"}
    d = dict(row)
    if d.get("memory_id"):
        cogmem_gherkin.deactivate_memory(conn, d["agent_id"], d["memory_id"])
    conn.execute("UPDATE emp_review_items SET status = 'rolled_back', reason = '主理人已一键撤销纠偏' WHERE id = ?", (item_id,))
    conn.commit()
    return {"ok": True, "status": "rolled_back"}


def list_reviews_overview(conn: sqlite3.Connection) -> dict[str, Any]:
    init_auto_review_schema(conn)
    runs = [dict(r) for r in conn.execute("SELECT * FROM emp_review_runs ORDER BY created_at DESC LIMIT 12").fetchall()]
    items = [dict(r) for r in conn.execute("SELECT * FROM emp_review_items ORDER BY created_at DESC LIMIT 30").fetchall()]
    pending_receipts = int(conn.execute("SELECT COUNT(*) FROM emp_work_receipts WHERE reviewed = 0").fetchone()[0])
    recent_receipts = [dict(r) for r in conn.execute("SELECT * FROM emp_work_receipts ORDER BY created_at DESC LIMIT 20").fetchall()]
    enabled = get_setting(conn, "auto_review_enabled", "1") == "1"
    return {
        "ok": True,
        "enabled": enabled,
        "pending_receipts": pending_receipts,
        "recent_receipts": recent_receipts,
        "runs": runs,
        "items": items,
    }


def build_morning_briefing(conn: sqlite3.Connection, plugin_manager: Any = None) -> dict[str, Any]:
    from core import byoa_dispatch, im_collab, shared_inbox

    today_s = dt.date.today().strftime("%Y-%m-%d")
    studio = get_setting(conn, "studio_name", "我的数字工作室")

    schedules: list[dict[str, Any]] = []
    try:
        rows = conn.execute(
            "SELECT title, due_date, due_time, priority FROM mod_schedule_todos WHERE (done = 0 OR status = 'todo') ORDER BY CASE WHEN due_date = ? THEN 0 ELSE 1 END, due_date ASC LIMIT 8",
            (today_s,),
        ).fetchall()
        schedules = [dict(r) for r in rows]
    except Exception:
        pass

    tickets = im_collab.list_tickets(conn, status="pending")
    devs = byoa_dispatch.list_devices(conn)
    online_devs = [d for d in devs if d["online"]]
    pending_disp = [d for d in byoa_dispatch.list_dispatches(conn, limit=30) if d["status"] == "pending_approval"]
    inbox_items = shared_inbox.list_inbox_files(conn)

    parts = [f"早上好，这里是 {studio} 今日简报（{today_s}）。"]
    if schedules:
        today_cnt = sum(1 for s in schedules if s.get("due_date") == today_s)
        parts.append(f"日程待办共 {len(schedules)} 项（今天 {today_cnt} 项），首项是「{schedules[0]['title']}」。")
    else:
        parts.append("今天暂未排满日程，适合集中推进重要项目。")
    if tickets:
        parts.append(f"有 {len(tickets)} 张跨岗交接单等待确认。")
    if online_devs:
        parts.append(f"已有 {len(online_devs)} 台本地电脑算力节点在线（{'、'.join(d['device_name'] for d in online_devs[:2])}）。")
    if inbox_items:
        parts.append(f"跨端文件投递箱现有 {len(inbox_items)} 份文件可下载。")
    if pending_disp:
        parts.append(f"注意有 {len(pending_disp)} 项高危跨端任务等待你审批放行。")

    return {
        "ok": True,
        "date": today_s,
        "studio_name": studio,
        "speak_text": " ".join(parts),
        "today_schedules": schedules,
        "pending_tickets_count": len(tickets),
        "online_devices": online_devs,
        "pending_dispatches_count": len(pending_disp),
        "inbox_count": len(inbox_items),
    }


def build_review_mcp_tools() -> list[dict[str, Any]]:
    def _t_log_receipt(args: dict[str, Any]) -> dict[str, Any]:
        from core import hr_workforce

        with DB_LOCK:
            conn = get_db()
            try:
                emp_hint = str((args or {}).get("employee") or "").strip()
                emp = (
                    hr_workforce.get_employee(conn, emp_hint)
                    if emp_hint
                    else hr_workforce.get_employee_by_role(conn, "secretary")
                )
                if not emp:
                    return {"ok": False, "error": "未找到对应员工"}
                rc = record_work_receipt(
                    conn,
                    agent_id=emp["id"],
                    agent_alias=emp["alias"],
                    task_title=str((args or {}).get("task_title") or ""),
                    summary=str((args or {}).get("summary") or ""),
                    source="mcp",
                    outcome=str((args or {}).get("outcome") or "done"),
                )
                return {"ok": True, "receipt": rc}
            finally:
                conn.close()

    def _t_list_reviews(args: dict[str, Any]) -> dict[str, Any]:
        with DB_LOCK:
            conn = get_db()
            try:
                return list_reviews_overview(conn)
            finally:
                conn.close()

    return [
        {
            "name": "log_employee_work_receipt",
            "description": "记录一条员工完工回执，供 24 小时事件门控复盘自动提炼工作经验。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "employee": {"type": "string"},
                    "task_title": {"type": "string"},
                    "summary": {"type": "string"},
                    "outcome": {"type": "string", "enum": ["done", "partial", "blocked"]},
                },
                "required": ["employee", "task_title"],
            },
            "handler": _t_log_receipt,
        },
        {
            "name": "list_employee_reviews",
            "description": "查看员工近期作业回执与 24 小时自动复盘沉淀列表。",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list_reviews,
        },
    ]
