"""Unified work-item lifecycle engine across IM follow-ups, handoff tickets, workflow runs, and BYOA dispatches."""

from __future__ import annotations

import json
import secrets
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_db, now_str

STATUS_LABELS: dict[str, str] = {
    "waiting_you": "等你拍板",
    "running": "推进中",
    "done": "已完成",
    "archived": "已归档",
}

SOURCE_LABELS: dict[str, str] = {
    "chat": "对话转跟踪",
    "ticket": "跨岗交接",
    "workflow": "工作流推进",
    "byoa": "本机算力",
    "manual": "直接发起",
}


def init_work_items_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS work_items (
            id TEXT PRIMARY KEY,
            code TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            brief TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL DEFAULT 'running',
            owner_agent_id TEXT NOT NULL DEFAULT '',
            owner_alias TEXT NOT NULL DEFAULT '',
            room_id TEXT NOT NULL DEFAULT '',
            workflow_id TEXT NOT NULL DEFAULT '',
            workflow_run_id TEXT NOT NULL DEFAULT '',
            ticket_id TEXT NOT NULL DEFAULT '',
            byoa_dispatch_id TEXT NOT NULL DEFAULT '',
            deliverable_summary TEXT NOT NULL DEFAULT '',
            events_json TEXT NOT NULL DEFAULT '[]',
            created_by TEXT NOT NULL DEFAULT 'admin',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_work_items_status ON work_items(status, updated_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_work_items_ticket ON work_items(ticket_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_work_items_run ON work_items(workflow_run_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_work_items_byoa ON work_items(byoa_dispatch_id)")
    conn.commit()


def _safe_events(raw: str) -> list[dict[str, Any]]:
    try:
        arr = json.loads(raw or "[]")
        return [x for x in arr if isinstance(x, dict)] if isinstance(arr, list) else []
    except Exception:
        return []


def _item_public(conn: sqlite3.Connection, row: sqlite3.Row, *, with_links: bool = False) -> dict[str, Any]:
    d = dict(row)
    st = str(d.get("status") or "running")
    src = str(d.get("source") or "manual")
    d["status_label"] = STATUS_LABELS.get(st, "推进中")
    d["source_label"] = SOURCE_LABELS.get(src, "直接发起")
    d["events"] = _safe_events(d.pop("events_json", "[]"))
    if with_links:
        d["linked_ticket"] = None
        d["linked_workflow_run"] = None
        d["linked_byoa_dispatch"] = None
        if d.get("ticket_id"):
            trow = conn.execute("SELECT id, short_code, title, status, to_agent_name FROM handoff_tickets WHERE id = ?", (d["ticket_id"],)).fetchone()
            if trow:
                d["linked_ticket"] = dict(trow)
        if d.get("workflow_run_id"):
            from core import org_capabilities

            rrow = conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (d["workflow_run_id"],)).fetchone()
            if rrow:
                d["linked_workflow_run"] = org_capabilities._format_run_row(rrow)
        if d.get("byoa_dispatch_id"):
            brow = conn.execute(
                "SELECT id, target_device_id, actual_route, agent_alias, status, risk_reason, output_text, error_text, updated_at FROM byoa_dispatches WHERE id = ?",
                (d["byoa_dispatch_id"],),
            ).fetchone()
            if brow:
                d["linked_byoa_dispatch"] = dict(brow)
    return d


def create_work_item(
    conn: sqlite3.Connection,
    *,
    title: str,
    brief: str = "",
    source: str = "manual",
    status: str = "running",
    owner_agent_id: str = "",
    owner_alias: str = "",
    room_id: str = "",
    workflow_id: str = "",
    workflow_run_id: str = "",
    ticket_id: str = "",
    byoa_dispatch_id: str = "",
    deliverable_summary: str = "",
    created_by: str = "admin",
    event_text: str = "",
    commit: bool = True,
) -> dict[str, Any]:
    """Create a unified work item inside the caller's transaction/DB connection."""
    init_work_items_schema(conn)
    clean_title = str(title or "").strip()[:80] or "未命名推进事项"
    st = status if status in STATUS_LABELS else "running"
    src = source if source in SOURCE_LABELS else "manual"
    wid = "wk_" + secrets.token_hex(5)
    code = "WK-" + secrets.token_hex(2).upper()
    ts = now_str()
    events = [
        {
            "id": "ev_" + secrets.token_hex(3),
            "at": ts,
            "actor": str(created_by or "admin"),
            "kind": "created",
            "text": event_text or f"发起工作项（{SOURCE_LABELS.get(src, src)}）",
        }
    ]
    conn.execute(
        """
        INSERT INTO work_items (
            id, code, title, brief, source, status, owner_agent_id, owner_alias,
            room_id, workflow_id, workflow_run_id, ticket_id, byoa_dispatch_id,
            deliverable_summary, events_json, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            wid,
            code,
            clean_title,
            str(brief or "").strip()[:2000],
            src,
            st,
            str(owner_agent_id or ""),
            str(owner_alias or ""),
            str(room_id or ""),
            str(workflow_id or ""),
            str(workflow_run_id or ""),
            str(ticket_id or ""),
            str(byoa_dispatch_id or ""),
            str(deliverable_summary or "").strip()[:2000],
            json.dumps(events, ensure_ascii=False),
            str(created_by or "admin"),
            ts,
            ts,
        ),
    )
    if commit:
        conn.commit()
    row = conn.execute("SELECT * FROM work_items WHERE id = ?", (wid,)).fetchone()
    return _item_public(conn, row, with_links=True) if row else {}


def link(
    conn: sqlite3.Connection,
    work_item_id: str,
    *,
    workflow_id: str = "",
    workflow_run_id: str = "",
    ticket_id: str = "",
    byoa_dispatch_id: str = "",
    room_id: str = "",
    owner_agent_id: str = "",
    owner_alias: str = "",
    commit: bool = True,
) -> dict[str, Any] | None:
    init_work_items_schema(conn)
    row = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
    if not row:
        return None
    updates: list[str] = []
    params: list[Any] = []
    for col, val in (
        ("workflow_id", workflow_id),
        ("workflow_run_id", workflow_run_id),
        ("ticket_id", ticket_id),
        ("byoa_dispatch_id", byoa_dispatch_id),
        ("room_id", room_id),
        ("owner_agent_id", owner_agent_id),
        ("owner_alias", owner_alias),
    ):
        if val:
            updates.append(f"{col} = ?")
            params.append(str(val))
    if not updates:
        return _item_public(conn, row)
    updates.append("updated_at = ?")
    params.append(now_str())
    params.append(work_item_id)
    conn.execute(f"UPDATE work_items SET {', '.join(updates)} WHERE id = ?", params)
    if commit:
        conn.commit()
    return _item_public(conn, conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone())


def set_status(
    conn: sqlite3.Connection,
    work_item_id: str,
    status: str,
    *,
    event_text: str = "",
    event_kind: str = "status",
    deliverable_summary: str = "",
    actor: str = "system",
    commit: bool = True,
) -> dict[str, Any] | None:
    init_work_items_schema(conn)
    row = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
    if not row:
        return None
    nxt = status if status in STATUS_LABELS else str(row["status"])
    events = _safe_events(str(row["events_json"] or "[]"))
    ts = now_str()
    if event_text:
        events.append({
            "id": "ev_" + secrets.token_hex(3),
            "at": ts,
            "actor": str(actor or "system"),
            "kind": event_kind,
            "text": event_text,
        })
    deliv = str(deliverable_summary).strip()[:2000] if deliverable_summary else str(row["deliverable_summary"] or "")
    conn.execute(
        "UPDATE work_items SET status = ?, deliverable_summary = ?, events_json = ?, updated_at = ? WHERE id = ?",
        (nxt, deliv, json.dumps(events[-40:], ensure_ascii=False), ts, work_item_id),
    )
    if commit:
        conn.commit()
    return _item_public(conn, conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone(), with_links=True)


def find_by(
    conn: sqlite3.Connection,
    *,
    ticket_id: str = "",
    workflow_run_id: str = "",
    byoa_dispatch_id: str = "",
) -> dict[str, Any] | None:
    init_work_items_schema(conn)
    if ticket_id:
        r = conn.execute("SELECT * FROM work_items WHERE ticket_id = ? LIMIT 1", (ticket_id,)).fetchone()
        if r:
            return _item_public(conn, r)
    if workflow_run_id:
        r = conn.execute("SELECT * FROM work_items WHERE workflow_run_id = ? LIMIT 1", (workflow_run_id,)).fetchone()
        if r:
            return _item_public(conn, r)
    if byoa_dispatch_id:
        r = conn.execute("SELECT * FROM work_items WHERE byoa_dispatch_id = ? LIMIT 1", (byoa_dispatch_id,)).fetchone()
        if r:
            return _item_public(conn, r)
    return None


def list_work_items(
    conn: sqlite3.Connection,
    *,
    status: str = "",
    q: str = "",
    source: str = "",
    limit: int = 80,
) -> list[dict[str, Any]]:
    init_work_items_schema(conn)
    conds: list[str] = []
    params: list[Any] = []
    st = str(status or "").strip()
    if st in STATUS_LABELS:
        conds.append("status = ?")
        params.append(st)
    elif st == "active":
        conds.append("status IN ('waiting_you', 'running')")
    src = str(source or "").strip()
    if src in SOURCE_LABELS:
        conds.append("source = ?")
        params.append(src)
    clean_q = str(q or "").strip()
    if clean_q:
        like = f"%{clean_q}%"
        conds.append("(title LIKE ? OR brief LIKE ? OR owner_alias LIKE ? OR code LIKE ?)")
        params.extend([like, like, like, like])
    where = f"WHERE {' AND '.join(conds)}" if conds else ""
    sql = (
        f"SELECT * FROM work_items {where} "
        "ORDER BY CASE status WHEN 'waiting_you' THEN 0 WHEN 'running' THEN 1 WHEN 'done' THEN 2 ELSE 3 END, updated_at DESC LIMIT ?"
    )
    params.append(max(1, min(200, int(limit or 80))))
    rows = conn.execute(sql, params).fetchall()
    return [_item_public(conn, r, with_links=True) for r in rows]


def get_counts(conn: sqlite3.Connection) -> dict[str, int]:
    init_work_items_schema(conn)
    counts = {"waiting_you": 0, "running": 0, "done": 0, "archived": 0}
    for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM work_items GROUP BY status").fetchall():
        st = str(r["status"] or "")
        if st in counts:
            counts[st] = int(r["cnt"] or 0)
    counts["active"] = counts["waiting_you"] + counts["running"]
    counts["total"] = sum(counts[k] for k in ("waiting_you", "running", "done", "archived"))
    return counts


def get_detail(conn: sqlite3.Connection, wk_id: str) -> dict[str, Any] | None:
    init_work_items_schema(conn)
    row = conn.execute("SELECT * FROM work_items WHERE id = ? OR code = ?", (wk_id, wk_id)).fetchone()
    return _item_public(conn, row, with_links=True) if row else None


def apply_action(
    plugin_manager: Any,
    wk_id: str,
    action: str,
    *,
    note: str = "",
    actor_username: str = "admin",
    actor_display: str = "工作室主理人",
) -> dict[str, Any]:
    """Perform approve/reject/advance/complete/archive/reopen/comment on a work item with one-way source sync."""
    from core import byoa_dispatch, im_collab, org_capabilities

    act = str(action or "").strip()
    clean_note = str(note or "").strip()
    if act not in ("approve", "reject", "advance", "complete", "archive", "reopen", "comment"):
        return {"ok": False, "error": f"不支持的工作项操作: {act}"}

    with DB_LOCK:
        conn = get_db()
        try:
            init_work_items_schema(conn)
            row = conn.execute("SELECT * FROM work_items WHERE id = ? OR code = ?", (wk_id, wk_id)).fetchone()
            if not row:
                return {"ok": False, "error": "工作项不存在"}
            wk = dict(row)
            wid = wk["id"]
            ticket_id = str(wk.get("ticket_id") or "")
            run_id = str(wk.get("workflow_run_id") or "")
            disp_id = str(wk.get("byoa_dispatch_id") or "")

            captured_encounter = None
            nxt_status = str(wk.get("status") or "running")
            ev_text = clean_note
            deliv = ""

            if act == "comment":
                updated = set_status(
                    conn,
                    wid,
                    nxt_status,
                    event_text=clean_note or "补充了一条推进备注",
                    event_kind="comment",
                    actor=actor_display,
                    commit=True,
                )
                return {"ok": True, "work_item": updated, "counts": get_counts(conn)}

            if act == "archive":
                updated = set_status(
                    conn,
                    wid,
                    "archived",
                    event_text=clean_note or "已归档收起",
                    event_kind="archive",
                    actor=actor_display,
                    commit=True,
                )
                return {"ok": True, "work_item": updated, "counts": get_counts(conn)}

            if act == "reopen":
                updated = set_status(
                    conn,
                    wid,
                    "running",
                    event_text=clean_note or "重新打开继续推进",
                    event_kind="reopen",
                    actor=actor_display,
                    commit=True,
                )
                return {"ok": True, "work_item": updated, "counts": get_counts(conn)}

            if act == "approve":
                if disp_id:
                    drow = conn.execute("SELECT status FROM byoa_dispatches WHERE id = ?", (disp_id,)).fetchone()
                    if drow and drow["status"] == "pending_approval":
                        byoa_dispatch.approve_or_reject_dispatch(conn, disp_id, True, sync_work_item=False)
                        nxt_status = "running"
                        ev_text = clean_note or "已批准本机算力节点执行"
                if ticket_id:
                    trow = conn.execute("SELECT status FROM handoff_tickets WHERE id = ?", (ticket_id,)).fetchone()
                    if trow and trow["status"] != "completed":
                        tk_res = im_collab.act_on_ticket(
                            conn,
                            ticket_id,
                            "approve_complete",
                            note=clean_note or "已拍板确认放行",
                            actor=actor_username,
                            sync_work_item=False,
                        )
                        if not run_id and not disp_id:
                            nxt_status = "done"
                            deliv = clean_note or "主理人拍板确认通过"
                            ev_text = ev_text or "已拍板确认并结单"
                if run_id:
                    r_res = org_capabilities.advance_workflow_run(
                        conn,
                        run_id,
                        action="approve",
                        note=clean_note or "已确认放行",
                        actor_username=actor_username,
                        actor_display=actor_display,
                        sync_work_item=False,
                    )
                    if r_res.get("ok") and r_res.get("run"):
                        rst = r_res["run"]["status"]
                        if rst == "completed":
                            nxt_status = "done"
                            deliv = clean_note or "流程全部节点已完成"
                        elif rst == "waiting_approval":
                            nxt_status = "waiting_you"
                        else:
                            nxt_status = "running"
                        ev_text = clean_note or f"流程已放行（当前状态：{r_res['run']['status_label']}）"
                if not disp_id and not ticket_id and not run_id:
                    nxt_status = "done"
                    deliv = clean_note or "已确认完成"
                    ev_text = ev_text or "已拍板通过"

            elif act == "reject":
                if disp_id:
                    drow = conn.execute("SELECT status FROM byoa_dispatches WHERE id = ?", (disp_id,)).fetchone()
                    if drow and drow["status"] == "pending_approval":
                        byoa_dispatch.approve_or_reject_dispatch(conn, disp_id, False, sync_work_item=False)
                if ticket_id:
                    tk_res = im_collab.act_on_ticket(
                        conn,
                        ticket_id,
                        "rework",
                        note=clean_note or "需按要求返工完善",
                        actor=actor_username,
                        sync_work_item=False,
                    )
                    captured_encounter = tk_res.get("captured_encounter")
                if run_id:
                    r_res = org_capabilities.advance_workflow_run(
                        conn,
                        run_id,
                        action="reject",
                        note=clean_note or "打回返工微调",
                        actor_username=actor_username,
                        actor_display=actor_display,
                        sync_work_item=False,
                    )
                    captured_encounter = captured_encounter or r_res.get("captured_encounter")
                nxt_status = "done" if (disp_id and not ticket_id and not run_id) else "running"
                ev_text = f"打回修改：{clean_note or '需按要求调整补充'}"

            elif act == "advance":
                if run_id:
                    r_res = org_capabilities.advance_workflow_run(
                        conn,
                        run_id,
                        action="complete",
                        note=clean_note or "推进至下一步",
                        actor_username=actor_username,
                        actor_display=actor_display,
                        sync_work_item=False,
                    )
                    if r_res.get("ok") and r_res.get("run"):
                        rst = r_res["run"]["status"]
                        if rst == "completed":
                            nxt_status = "done"
                            deliv = clean_note or "工作流已全部完成"
                        elif rst == "waiting_approval":
                            nxt_status = "waiting_you"
                        else:
                            nxt_status = "running"
                        ev_text = clean_note or f"工作流已推进（{r_res['run']['status_label']}）"
                elif ticket_id:
                    im_collab.act_on_ticket(
                        conn,
                        ticket_id,
                        "start_progress",
                        note=clean_note or "开始推进处理",
                        actor=actor_username,
                        sync_work_item=False,
                    )
                    nxt_status = "running"
                    ev_text = clean_note or "已切入推进中"
                else:
                    nxt_status = "running"
                    ev_text = clean_note or "已更新推进状态"

            elif act == "complete":
                if ticket_id:
                    trow = conn.execute("SELECT status FROM handoff_tickets WHERE id = ?", (ticket_id,)).fetchone()
                    if trow and trow["status"] != "completed":
                        im_collab.act_on_ticket(
                            conn,
                            ticket_id,
                            "approve_complete",
                            note=clean_note or "已确认完成并结单",
                            actor=actor_username,
                            sync_work_item=False,
                        )
                if run_id:
                    rrow = conn.execute("SELECT status FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone()
                    if rrow and rrow["status"] != "completed":
                        conn.execute(
                            "UPDATE org_workflow_runs SET status = 'completed', updated_at = ? WHERE id = ?",
                            (now_str(), run_id),
                        )
                nxt_status = "done"
                deliv = clean_note or str(wk.get("deliverable_summary") or "已完成并结项")
                ev_text = clean_note or "标记完成"

            updated = set_status(
                conn,
                wid,
                nxt_status,
                event_text=ev_text,
                event_kind=act,
                deliverable_summary=deliv,
                actor=actor_display,
                commit=True,
            )
            return {
                "ok": True,
                "work_item": updated,
                "counts": get_counts(conn),
                "captured_encounter": captured_encounter,
            }
        finally:
            conn.close()
