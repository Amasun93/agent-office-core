"""BYOA (Bring Your Own Agent) Local Compute Nodes, Cross-Device Dispatch & 4 Safety Guardrails."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from typing import Any

from core.db import DB_LOCK, get_db, get_setting, now_str, set_setting

ONLINE_TTL_SEC = 75.0
VALID_STRATEGIES = {"byoa_first", "cloud_first", "byoa_only"}

HIGH_RISK_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(删库|清空数据库|drop\s+table|truncate\s+table|delete\s+from)", "涉及数据库删除或清空操作"),
    (r"(删除数据|批量删除|清空网盘|rm\s+-rf|del\s+/s|remove-item.*-recurse)", "涉及批量删除本地或网盘数据"),
    (r"(改权限|修改权限|授权账号|sudo|提权)", "涉及账号或系统权限变更"),
    (r"(改防火墙|关闭防火墙|开放端口|ufw|iptables|firewall)", "涉及防火墙或网络端口变更"),
    (r"(authorized_keys|ssh\s*私钥|id_rsa|id_ed25519|导出密钥|读取密钥)", "涉及 SSH 凭据或私钥操作"),
    (r"(续费|升配|充值|付款|转账|计费|开通沙箱)", "涉及资金计费或高成本操作"),
    (r"(跳过草稿|直接公开发布|自动群发|改密码|重置\s*pin)", "涉及绕过审核发布或修改安全口令"),
)

_FATAL_HEADLESS_RE = re.compile(
    r"(jetski:\s*no output produced|headless mode cannot prompt|"
    r"permission that headless mode cannot prompt|matches user-configured deny rule)",
    re.IGNORECASE,
)


def init_byoa_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS byoa_devices (
            device_id TEXT PRIMARY KEY,
            device_name TEXT NOT NULL,
            owner_username TEXT NOT NULL DEFAULT 'admin',
            device_role TEXT NOT NULL DEFAULT 'personal_main',
            os_info TEXT NOT NULL DEFAULT '',
            workspace_path TEXT NOT NULL DEFAULT '',
            runner_mode TEXT NOT NULL DEFAULT 'auto',
            capabilities_json TEXT NOT NULL DEFAULT '[]',
            last_heartbeat_at TEXT NOT NULL DEFAULT '',
            last_seen_epoch REAL NOT NULL DEFAULT 0,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS byoa_dispatches (
            id TEXT PRIMARY KEY,
            target_device_id TEXT NOT NULL,
            actual_route TEXT NOT NULL DEFAULT '',
            agent_id TEXT NOT NULL,
            agent_alias TEXT NOT NULL,
            task_text TEXT NOT NULL,
            permission_mode TEXT NOT NULL DEFAULT 'safe',
            status TEXT NOT NULL DEFAULT 'queued',
            risk_reason TEXT NOT NULL DEFAULT '',
            dispatch_hop INTEGER NOT NULL DEFAULT 0,
            max_hops INTEGER NOT NULL DEFAULT 3,
            hop_chain_json TEXT NOT NULL DEFAULT '[]',
            handoff_ticket_id TEXT NOT NULL DEFAULT '',
            requested_by TEXT NOT NULL DEFAULT 'admin',
            output_text TEXT NOT NULL DEFAULT '',
            error_text TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_byoa_disp_dev ON byoa_dispatches(target_device_id, status, created_at);
        """
    )
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(byoa_dispatches)").fetchall()}
    if "room_id" not in cols:
        conn.execute("ALTER TABLE byoa_dispatches ADD COLUMN room_id TEXT NOT NULL DEFAULT ''")
    conn.commit()


def get_engine_strategy(conn: sqlite3.Connection) -> str:
    val = get_setting(conn, "ai_routing_strategy", "byoa_first")
    return val if val in VALID_STRATEGIES else "byoa_first"


def set_engine_strategy(conn: sqlite3.Connection, strategy: str) -> str:
    clean = strategy if strategy in VALID_STRATEGIES else "byoa_first"
    set_setting(conn, "ai_routing_strategy", clean)
    conn.commit()
    return clean


def detect_risk_reason(task_text: str) -> str:
    raw = str(task_text or "")
    for pat, reason in HIGH_RISK_PATTERNS:
        if re.search(pat, raw, re.I):
            return reason
    return ""


def detect_fatal_dispatch_output(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return "目标节点返回了空内容"
    if len(raw) < 500 and _FATAL_HEADLESS_RE.search(raw):
        return f"无头模式权限或CLI异常拦截：{raw[:180]}"
    return ""


def bind_device(
    conn: sqlite3.Connection,
    *,
    device_id: str,
    device_name: str = "",
    owner_username: str = "admin",
    device_role: str = "personal_main",
    os_info: str = "",
    workspace_path: str = "",
    runner_mode: str = "auto",
    capabilities: list[str] | None = None,
    mark_online: bool = False,
) -> dict[str, Any]:
    init_byoa_schema(conn)
    did = re.sub(r"[^a-zA-Z0-9._-]", "-", str(device_id or "").strip())[:48]
    if len(did) < 2:
        return {"ok": False, "error": "设备 ID 需 2~48 位字母、数字、点或横线（如 home-macmini）"}
    dname = (str(device_name or "").strip() or did)[:40]
    role = device_role if device_role in ("personal_main", "team_shared") else "personal_main"
    ts = now_str()
    epoch = time.time() if mark_online else 0.0
    hb_at = ts if mark_online else ""

    existing = conn.execute("SELECT * FROM byoa_devices WHERE device_id = ?", (did,)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE byoa_devices
            SET device_name = ?, os_info = CASE WHEN ? != '' THEN ? ELSE os_info END,
                workspace_path = CASE WHEN ? != '' THEN ? ELSE workspace_path END,
                runner_mode = ?,
                capabilities_json = CASE WHEN ? != '[]' THEN ? ELSE capabilities_json END,
                last_heartbeat_at = CASE WHEN ? > 0 THEN ? ELSE last_heartbeat_at END,
                last_seen_epoch = CASE WHEN ? > 0 THEN ? ELSE last_seen_epoch END,
                enabled = 1
            WHERE device_id = ?
            """,
            (
                dname,
                os_info,
                os_info,
                workspace_path,
                workspace_path,
                runner_mode or "auto",
                json.dumps(capabilities or []),
                json.dumps(capabilities or []),
                epoch,
                hb_at,
                epoch,
                epoch,
                did,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO byoa_devices(
                device_id, device_name, owner_username, device_role, os_info, workspace_path,
                runner_mode, capabilities_json, last_heartbeat_at, last_seen_epoch, enabled, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                did,
                dname,
                owner_username,
                role,
                os_info[:80],
                workspace_path[:260],
                runner_mode or "auto",
                json.dumps(capabilities or [], ensure_ascii=False),
                hb_at,
                epoch,
                ts,
            ),
        )
    conn.commit()
    dev = next((d for d in list_devices(conn) if d["device_id"] == did), None)
    return {"ok": True, "device": dev}


def list_devices(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_byoa_schema(conn)
    now_ep = time.time()
    rows = conn.execute("SELECT * FROM byoa_devices ORDER BY last_seen_epoch DESC, created_at ASC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["capabilities"] = json.loads(d.pop("capabilities_json", "[]"))
        except Exception:
            d["capabilities"] = []
        d["enabled"] = bool(d.get("enabled"))
        last_ep = float(d.get("last_seen_epoch") or 0.0)
        d["online"] = bool(d["enabled"] and last_ep > 0 and (now_ep - last_ep) <= ONLINE_TTL_SEC)
        out.append(d)
    return out


def delete_device(conn: sqlite3.Connection, device_id: str) -> dict[str, Any]:
    init_byoa_schema(conn)
    conn.execute("DELETE FROM byoa_devices WHERE device_id = ?", (device_id,))
    conn.commit()
    return {"ok": True}


def list_dispatches(conn: sqlite3.Connection, limit: int = 40) -> list[dict[str, Any]]:
    init_byoa_schema(conn)
    rows = conn.execute(
        "SELECT * FROM byoa_dispatches ORDER BY created_at DESC LIMIT ?",
        (max(1, min(150, int(limit))),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["hop_chain"] = json.loads(d.pop("hop_chain_json", "[]"))
        except Exception:
            d["hop_chain"] = []
        out.append(d)
    return out


def create_dispatch(
    plugin_manager: Any,
    *,
    task_text: str,
    employee: str = "",
    target_device: str = "auto",
    permission_mode: str = "safe",
    requested_by: str = "admin",
    display_name: str = "工作室主理人",
    is_super_admin: bool = True,
    allow_failover: bool = True,
    approved_by_owner: bool = False,
    dispatch_hop: int = 0,
    max_hops: int = 3,
    hop_chain: list[str] | None = None,
    handoff_ticket_id: str = "",
    room_id: str = "",
) -> dict[str, Any]:
    from core import auto_review, hr_workforce, im_collab, work_items

    clean_task = str(task_text or "").strip()
    if not clean_task:
        return {"ok": False, "error": "请写明要派发给电脑执行的任务内容"}

    # Guardrail 1: Hop anti-loop protection
    hop_lim = max(1, min(4, int(max_hops or 3)))
    if int(dispatch_hop) >= hop_lim:
        return {"ok": False, "error": f"已触发防死循环护栏（跳数 {dispatch_hop} >= 上限 {hop_lim}），禁止继续递归回派"}

    chain = [str(x).strip() for x in (hop_chain or []) if str(x).strip()]

    with DB_LOCK:
        conn = get_db()
        try:
            init_byoa_schema(conn)
            emp = (
                (hr_workforce.get_employee(conn, employee) if str(employee or "").strip() else None)
                or hr_workforce.get_employee_by_role(conn, "architect")
                or hr_workforce.list_employees(conn)[0]
            )
            if emp["alias"] in chain and int(dispatch_hop) > 0:
                return {"ok": False, "error": f"检测到环路回派（{emp['alias']} 已在协作链中）"}

            devs = list_devices(conn)
            online_devs = [d for d in devs if d["online"]]
            req_dev = str(target_device or "auto").strip()
            chosen: dict[str, Any] | None = None

            if req_dev.lower() == "auto":
                chosen = next((d for d in online_devs if d["owner_username"] == requested_by), None) or (online_devs[0] if online_devs else None)
            else:
                exact = next((d for d in devs if d["device_id"] == req_dev), None)
                if exact and exact["online"]:
                    chosen = exact
                elif not allow_failover:
                    return {"ok": False, "error": f"指定算力节点 {req_dev} 当前离线"}

            # Guardrail 2: Owner isolation for personal_main
            pmode = "auto" if permission_mode == "auto" else "safe"
            if chosen and chosen["device_role"] == "personal_main" and not is_super_admin and chosen["owner_username"] != requested_by:
                pmode = "safe"

            risk_reason = detect_risk_reason(clean_task)
            disp_id = "disp_" + secrets.token_hex(5)
            ts = now_str()
            next_chain = chain + ([emp["alias"]] if emp["alias"] not in chain else [])

            # Guardrail 3: High-Risk Approval Intercept
            if risk_reason and not approved_by_owner:
                conn.execute(
                    """
                    INSERT INTO byoa_dispatches(
                        id, target_device_id, actual_route, agent_id, agent_alias, task_text,
                        permission_mode, status, risk_reason, dispatch_hop, max_hops, hop_chain_json,
                        handoff_ticket_id, requested_by, room_id, created_at, updated_at
                    ) VALUES (?, ?, 'pending_approval', ?, ?, ?, ?, 'pending_approval', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        disp_id,
                        (chosen["device_id"] if chosen else req_dev),
                        emp["id"],
                        emp["alias"],
                        clean_task,
                        pmode,
                        risk_reason,
                        int(dispatch_hop),
                        hop_lim,
                        json.dumps(next_chain, ensure_ascii=False),
                        handoff_ticket_id,
                        requested_by,
                        room_id,
                        ts,
                        ts,
                    ),
                )
                existing_wk = work_items.find_by(conn, ticket_id=handoff_ticket_id) if handoff_ticket_id else None
                if existing_wk:
                    work_items.link(conn, existing_wk["id"], byoa_dispatch_id=disp_id, room_id=room_id, commit=False)
                    work_items.set_status(
                        conn,
                        existing_wk["id"],
                        "waiting_you",
                        event_text=f"高危本机算力操作待你审批：{risk_reason}",
                        actor=requested_by,
                        commit=False,
                    )
                else:
                    work_items.create_work_item(
                        conn,
                        title=clean_task[:60],
                        brief=clean_task,
                        source="byoa",
                        status="waiting_you",
                        owner_agent_id=emp["id"],
                        owner_alias=emp["alias"],
                        room_id=room_id,
                        ticket_id=handoff_ticket_id,
                        byoa_dispatch_id=disp_id,
                        created_by=requested_by,
                        event_text=f"触发高危护栏（{risk_reason}），待审批放行",
                        commit=False,
                    )
                conn.commit()
                row = dict(conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (disp_id,)).fetchone())
                return {
                    "ok": True,
                    "status": "pending_approval",
                    "risk_reason": risk_reason,
                    "dispatch": row,
                    "message": f"命中高危护栏（{risk_reason}），已挂起等待主理人确认放行。",
                }

            strategy = get_engine_strategy(conn)
            should_use_cloud = (not chosen) or (strategy == "cloud_first" and req_dev.lower() == "auto")
            if chosen and not should_use_cloud:
                conn.execute(
                    """
                    INSERT INTO byoa_dispatches(
                        id, target_device_id, actual_route, agent_id, agent_alias, task_text,
                        permission_mode, status, risk_reason, dispatch_hop, max_hops, hop_chain_json,
                        handoff_ticket_id, requested_by, room_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', '', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        disp_id,
                        chosen["device_id"],
                        f"byoa:{chosen['device_id']}",
                        emp["id"],
                        emp["alias"],
                        clean_task,
                        pmode,
                        int(dispatch_hop),
                        hop_lim,
                        json.dumps(next_chain, ensure_ascii=False),
                        handoff_ticket_id,
                        requested_by,
                        room_id,
                        ts,
                        ts,
                    ),
                )
                existing_wk = work_items.find_by(conn, ticket_id=handoff_ticket_id) if handoff_ticket_id else None
                if existing_wk:
                    work_items.link(conn, existing_wk["id"], byoa_dispatch_id=disp_id, room_id=room_id, commit=False)
                    work_items.set_status(
                        conn,
                        existing_wk["id"],
                        "running",
                        event_text=f"已派发本机节点「{chosen['device_name']}」执行",
                        actor=requested_by,
                        commit=False,
                    )
                else:
                    work_items.create_work_item(
                        conn,
                        title=clean_task[:60],
                        brief=clean_task,
                        source="byoa",
                        status="running",
                        owner_agent_id=emp["id"],
                        owner_alias=emp["alias"],
                        room_id=room_id,
                        ticket_id=handoff_ticket_id,
                        byoa_dispatch_id=disp_id,
                        created_by=requested_by,
                        event_text=f"已派发给本机算力节点「{chosen['device_name']}」",
                        commit=False,
                    )
                conn.commit()
                row = dict(conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (disp_id,)).fetchone())
                return {
                    "ok": True,
                    "status": "queued",
                    "actual_route": f"byoa:{chosen['device_id']}",
                    "dispatch": row,
                    "message": f"已派发给在线电脑节点「{chosen['device_name']}」（{emp['alias']}），等待拉取执行。",
                }

            if not allow_failover or strategy == "byoa_only":
                return {"ok": False, "error": "当前无在线 BYOA 本机算力节点（且策略设为仅限本机执行）"}
        finally:
            conn.close()

    # Cloud / Studio LLM Failover completely OUTSIDE DB_LOCK!
    fail_room_id = room_id or f"dm:{requested_by}:{emp['id']}"
    chat_res = im_collab.send_chat_and_reply(
        room_id=fail_room_id,
        user_text=clean_task,
        username=requested_by,
        display_name=display_name,
        plugin_context_fn=plugin_manager.build_agent_plugin_context if plugin_manager else None,
        plugin_manager=plugin_manager,
        extra_meta={"fallback_reason": "本机算力节点暂未在线，已自动由工作室云端接力回应"},
    )
    reply_txt = (chat_res.get("replies") or [{}])[0].get("content") or "已由云端工作室兜底处理完毕。"

    with DB_LOCK:
        conn = get_db()
        try:
            init_byoa_schema(conn)
            ts2 = now_str()
            conn.execute(
                """
                INSERT INTO byoa_dispatches(
                    id, target_device_id, actual_route, agent_id, agent_alias, task_text,
                    permission_mode, status, risk_reason, dispatch_hop, max_hops, hop_chain_json,
                    handoff_ticket_id, requested_by, output_text, created_at, updated_at
                ) VALUES (?, 'cloud_failover', 'cloud_failover', ?, ?, ?, 'safe', 'done', '', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    disp_id,
                    emp["id"],
                    emp["alias"],
                    clean_task,
                    int(dispatch_hop),
                    hop_lim,
                    json.dumps(next_chain, ensure_ascii=False),
                    handoff_ticket_id,
                    requested_by,
                    reply_txt,
                    ts2,
                    ts2,
                ),
            )
            auto_review.record_work_receipt(
                conn,
                agent_id=emp["id"],
                agent_alias=emp["alias"],
                task_title=clean_task[:48],
                summary=reply_txt[:120],
                source="cloud_failover",
            )
            existing_wk = work_items.find_by(conn, ticket_id=handoff_ticket_id) if handoff_ticket_id else None
            if existing_wk:
                work_items.link(conn, existing_wk["id"], byoa_dispatch_id=disp_id, room_id=fail_room_id, commit=False)
                work_items.set_status(
                    conn,
                    existing_wk["id"],
                    "done",
                    event_text="本机未在线，已由云端兜底完成",
                    deliverable_summary=reply_txt[:240],
                    actor=emp["alias"],
                    commit=False,
                )
            else:
                work_items.create_work_item(
                    conn,
                    title=clean_task[:60],
                    brief=clean_task,
                    source="byoa",
                    status="done",
                    owner_agent_id=emp["id"],
                    owner_alias=emp["alias"],
                    room_id=fail_room_id,
                    ticket_id=handoff_ticket_id,
                    byoa_dispatch_id=disp_id,
                    deliverable_summary=reply_txt[:240],
                    created_by=requested_by,
                    event_text="本机算力离线，已由云端完成交付",
                    commit=False,
                )
            conn.commit()
            row = dict(conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (disp_id,)).fetchone())
        finally:
            conn.close()

    return {
        "ok": True,
        "status": "done",
        "actual_route": "cloud_failover",
        "dispatch": row,
        "output_text": reply_txt,
    }


def poll_next_dispatch(
    conn: sqlite3.Connection,
    *,
    device_id: str,
    owner_username: str = "admin",
    device_name: str = "",
    os_info: str = "",
    workspace_path: str = "",
    runner_mode: str = "auto",
) -> dict[str, Any]:
    from core import cogmem_gherkin, hr_workforce

    bind_device(
        conn,
        device_id=device_id,
        device_name=device_name or device_id,
        owner_username=owner_username,
        os_info=os_info,
        workspace_path=workspace_path,
        runner_mode=runner_mode,
        mark_online=True,
    )

    row = conn.execute(
        """
        SELECT * FROM byoa_dispatches
        WHERE target_device_id = ? AND status = 'queued'
        ORDER BY created_at ASC LIMIT 1
        """,
        (device_id,),
    ).fetchone()
    if not row:
        return {"ok": True, "has_job": False}

    disp = dict(row)
    conn.execute(
        "UPDATE byoa_dispatches SET status = 'running', updated_at = ? WHERE id = ?",
        (now_str(), disp["id"]),
    )
    conn.commit()

    emp = hr_workforce.get_employee(conn, disp["agent_id"])
    recalled = cogmem_gherkin.recall_cognition(conn, disp["agent_id"], disp["task_text"], max_items=6).get("recalled", []) if emp else []
    mem_cards = []
    for m in recalled:
        plain = cogmem_gherkin.gherkin_to_plain_card(m.get("gherkin_text", ""), m.get("title", ""))
        mem_cards.append({"title": m["title"], "plain_rule": plain.get("plain_rule") or m.get("gherkin_text", "")})
    return {
        "ok": True,
        "has_job": True,
        "dispatch": disp,
        "employee": {
            "id": emp["id"],
            "alias": emp["alias"],
            "real_name": emp["real_name"],
            "title": emp["title"],
            "duties": emp["duties"],
            "red_lines": emp["red_lines"],
            "memories": mem_cards,
        } if emp else {},
        "workspace_path": workspace_path,
    }


def complete_dispatch(
    conn: sqlite3.Connection,
    *,
    dispatch_id: str,
    device_id: str,
    ok: bool,
    output_text: str = "",
    error_text: str = "",
) -> dict[str, Any]:
    from core import auto_review, hr_workforce, im_collab, work_items

    init_byoa_schema(conn)
    row = conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "派活记录不存在"}
    disp = dict(row)

    # Guardrail 4: Fatal headless/empty output check (never fake success)
    fatal = detect_fatal_dispatch_output(output_text) if ok else (error_text or "目标节点执行失败")
    ts = now_str()
    if not ok or fatal:
        conn.execute(
            "UPDATE byoa_dispatches SET status = 'failed', error_text = ?, output_text = ?, updated_at = ? WHERE id = ?",
            (fatal[:400], str(output_text or "")[:4000], ts, dispatch_id),
        )
        wk = work_items.find_by(conn, byoa_dispatch_id=dispatch_id)
        if wk:
            work_items.set_status(
                conn,
                wk["id"],
                "waiting_you",
                event_text=f"本机算力执行失败：{fatal[:80]}",
                deliverable_summary=fatal[:180],
                actor=device_id,
                commit=False,
            )
        conn.commit()
        return {"ok": False, "status": "failed", "error": fatal}

    dev = conn.execute("SELECT device_name FROM byoa_devices WHERE device_id = ?", (device_id,)).fetchone()
    dname = str(dev["device_name"]) if dev else device_id
    clean_out = str(output_text or "").strip()

    conn.execute(
        "UPDATE byoa_dispatches SET status = 'done', output_text = ?, error_text = '', updated_at = ? WHERE id = ?",
        (clean_out[:8000], ts, dispatch_id),
    )

    emp = hr_workforce.get_employee(conn, disp["agent_id"])
    msg_id = ""
    if emp:
        target_room = str(disp.get("room_id") or "").strip() or f"dm:{disp['requested_by']}:{emp['id']}"
        if target_room.startswith("dm:"):
            im_collab.ensure_dm_room(conn, disp["requested_by"], emp)
        badge_msg = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 0 条记忆]\n{clean_out}"
        msg_id = "msg_" + secrets.token_hex(6)
        msg_meta = {
            "mode": "byoa",
            "engine_label": f"💻 {dname}",
            "dispatch_id": dispatch_id,
        }
        conn.execute(
            """
            INSERT INTO im_messages(id, room_id, sender_type, sender_id, sender_name, sender_badge, content, meta_json, created_at)
            VALUES (?, ?, 'agent', ?, ?, ?, ?, ?, ?)
            """,
            (msg_id, target_room, emp["id"], f"{emp['alias']} · {emp['title']}", emp["badge_icon"], badge_msg, json.dumps(msg_meta, ensure_ascii=False), ts),
        )
        auto_review.record_work_receipt(
            conn,
            agent_id=emp["id"],
            agent_alias=emp["alias"],
            task_title=disp["task_text"][:48],
            summary=clean_out[:140],
            source=f"byoa:{device_id}",
        )

    if disp.get("handoff_ticket_id"):
        im_collab.act_on_ticket(
            conn,
            disp["handoff_ticket_id"],
            "approve_complete",
            note=f"本机 {dname} 执行完成",
            actor=dname,
            sync_work_item=False,
        )
    wk = work_items.find_by(conn, byoa_dispatch_id=dispatch_id)
    if wk:
        work_items.set_status(
            conn,
            wk["id"],
            "done",
            event_text=f"本机节点「{dname}」执行完成",
            deliverable_summary=clean_out[:240],
            actor=dname,
            commit=False,
        )

    conn.commit()
    return {"ok": True, "status": "done", "message_id": msg_id}


def get_dispatch_by_id(conn: sqlite3.Connection, dispatch_id: str) -> dict[str, Any] | None:
    init_byoa_schema(conn)
    row = conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
    return dict(row) if row else None


def build_chat_engine_catalog(conn: sqlite3.Connection) -> dict[str, Any]:
    from core import llm_gateway

    init_byoa_schema(conn)
    strategy = get_engine_strategy(conn)
    devs = list_devices(conn)
    online_devs = [d for d in devs if d.get("online")]
    llm_cfg = llm_gateway.get_public_llm_config()
    p_slot = llm_cfg.get("primary_slot") or {}

    cloud_models: list[dict[str, Any]] = []
    provs = llm_cfg.get("providers") or []
    ordered_provs = sorted(provs, key=lambda x: (0 if x.get("configured") else 1))
    for p in ordered_provs:
        pid = str(p.get("id") or "")
        pname = str(p.get("name") or pid)
        candidates: list[str] = []
        for m in [p.get("primary_model"), p.get("fast_model"), *(p.get("suggested_models") or [])]:
            ms = str(m or "").strip()
            if ms and ms not in candidates:
                candidates.append(ms)
        if not p.get("configured"):
            candidates = candidates[:1]
        for idx, m in enumerate(candidates):
            cloud_models.append(
                {
                    "provider": pid,
                    "provider_name": pname,
                    "model": m,
                    "configured": bool(p.get("configured")),
                    "is_primary": bool(pid == p_slot.get("provider") and m == p_slot.get("model")),
                    "is_fast": bool(m == p.get("fast_model") and idx > 0),
                }
            )

    return {
        "ok": True,
        "default_strategy": strategy,
        "byoa_devices": devs,
        "online_byoa_count": len(online_devs),
        "cloud_models": cloud_models,
        "primary_slot": p_slot,
        "any_cloud_configured": bool(llm_cfg.get("any_configured")),
    }


def approve_or_reject_dispatch(
    conn: sqlite3.Connection,
    dispatch_id: str,
    approve: bool,
    *,
    sync_work_item: bool = True,
) -> dict[str, Any]:
    from core import work_items

    init_byoa_schema(conn)
    row = conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (dispatch_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "派活记录不存在"}
    if row["status"] != "pending_approval":
        return {"ok": False, "error": "该任务不在待审批状态"}
    nxt = "queued" if approve else "rejected"
    conn.execute("UPDATE byoa_dispatches SET status = ?, updated_at = ? WHERE id = ?", (nxt, now_str(), dispatch_id))
    if sync_work_item:
        wk = work_items.find_by(conn, byoa_dispatch_id=dispatch_id)
        if wk:
            work_items.set_status(
                conn,
                wk["id"],
                "running" if approve else "done",
                event_text="已批准放行至本机队列" if approve else "主理人已拒绝该高危操作",
                actor="主理人",
                commit=False,
            )
    conn.commit()
    return {"ok": True, "status": nxt}


def build_byoa_mcp_tools(plugin_manager: Any) -> list[dict[str, Any]]:
    def _t_bind(args: dict[str, Any]) -> dict[str, Any]:
        with DB_LOCK:
            conn = get_db()
            try:
                return bind_device(
                    conn,
                    device_id=str((args or {}).get("device_id") or ""),
                    device_name=str((args or {}).get("device_name") or ""),
                    owner_username=str((args or {}).get("owner_username") or "admin"),
                    workspace_path=str((args or {}).get("workspace") or ""),
                    mark_online=True,
                )
            finally:
                conn.close()

    def _t_list_devs(args: dict[str, Any]) -> dict[str, Any]:
        with DB_LOCK:
            conn = get_db()
            try:
                return {"ok": True, "devices": list_devices(conn), "strategy": get_engine_strategy(conn)}
            finally:
                conn.close()

    def _t_dispatch(args: dict[str, Any]) -> dict[str, Any]:
        a = args or {}
        return create_dispatch(
            plugin_manager,
            task_text=str(a.get("task") or ""),
            employee=str(a.get("employee") or ""),
            target_device=str(a.get("target_device") or "auto"),
            permission_mode=str(a.get("permission_mode") or "safe"),
            allow_failover=bool(a.get("allow_failover", True)),
            approved_by_owner=bool(a.get("approved_by_owner", False)),
            dispatch_hop=int(a.get("dispatch_hop") or 0),
            max_hops=int(a.get("max_hops") or 3),
            hop_chain=a.get("hop_chain") if isinstance(a.get("hop_chain"), list) else None,
        )

    def _t_status(args: dict[str, Any]) -> dict[str, Any]:
        did = str((args or {}).get("dispatch_id") or "").strip()
        with DB_LOCK:
            conn = get_db()
            try:
                if did:
                    row = conn.execute("SELECT * FROM byoa_dispatches WHERE id = ?", (did,)).fetchone()
                    return {"ok": bool(row), "dispatch": dict(row) if row else None}
                return {"ok": True, "dispatches": list_dispatches(conn, limit=20)}
            finally:
                conn.close()

    return [
        {
            "name": "bind_my_byoa_device",
            "description": "绑定当前电脑（如家里的 Mac mini / 办公室电脑）作为工作台 BYOA 算力节点。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "device_id": {"type": "string"},
                    "device_name": {"type": "string"},
                    "workspace": {"type": "string"},
                },
                "required": ["device_id"],
            },
            "handler": _t_bind,
        },
        {
            "name": "list_byoa_devices",
            "description": "查看已绑定的 BYOA 本地电脑算力节点与实时在线心跳状态。",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": _t_list_devs,
        },
        {
            "name": "dispatch_to_device",
            "description": "跨端派活给在线 BYOA 本地电脑（本机不在线时可自动云端容灾），内置防死循环、高危审批和无头假成功拦截。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "employee": {"type": "string"},
                    "target_device": {"type": "string"},
                    "permission_mode": {"type": "string", "enum": ["safe", "auto"]},
                    "allow_failover": {"type": "boolean"},
                    "approved_by_owner": {"type": "boolean"},
                },
                "required": ["task"],
            },
            "handler": _t_dispatch,
        },
        {
            "name": "get_device_dispatch_status",
            "description": "查询 BYOA 跨机派活任务的实时状态或历史回执。",
            "inputSchema": {
                "type": "object",
                "properties": {"dispatch_id": {"type": "string"}},
            },
            "handler": _t_status,
        },
    ]
