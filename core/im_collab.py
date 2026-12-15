"""Dual-terminal IM Collaboration, 1v1 Account Isolation, @Mention Relay & Handoff Tickets."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
from typing import Any

from core.db import DB_LOCK, get_db, now_str
from core import chat_actions, cogmem_gherkin, hr_workforce, llm_gateway

_REMEMBER_TRIGGERS = ("记住", "记一下", "下次注意", "别忘了", "以后都要", "记下来")

_TICKET_STATUS_LABELS = {
    "awaiting_human": "待我拍板",
    "in_progress": "AI 推进中",
    "completed": "已结单",
}


def init_im_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS im_rooms (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            members_json TEXT NOT NULL DEFAULT '[]',
            owner_username TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS im_messages (
            id TEXT PRIMARY KEY,
            room_id TEXT NOT NULL,
            sender_type TEXT NOT NULL,
            sender_id TEXT NOT NULL,
            sender_name TEXT NOT NULL,
            sender_badge TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS im_read_cursors (
            username TEXT NOT NULL,
            room_id TEXT NOT NULL,
            last_read_at TEXT NOT NULL,
            PRIMARY KEY (username, room_id)
        );

        CREATE TABLE IF NOT EXISTS handoff_tickets (
            id TEXT PRIMARY KEY,
            short_code TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            from_actor TEXT NOT NULL,
            to_agent_id TEXT NOT NULL,
            to_agent_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'awaiting_human',
            detail TEXT NOT NULL,
            deliverable_note TEXT NOT NULL DEFAULT '',
            rework_count INTEGER NOT NULL DEFAULT 0,
            comments_json TEXT NOT NULL DEFAULT '[]',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_im_msg_room ON im_messages(room_id, created_at ASC);
        CREATE INDEX IF NOT EXISTS idx_ticket_status ON handoff_tickets(status, updated_at DESC);
        """
    )

    # Ensure shared all-team group room exists
    ts = now_str()
    conn.execute(
        """
        INSERT OR IGNORE INTO im_rooms(id, kind, title, members_json, owner_username, updated_at, created_at)
        VALUES ('grp:all-team', 'group', '全员协作群（支持 @点名接力）', '[]', '', ?, ?)
        """,
        (ts, ts),
    )
    tkt_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(handoff_tickets)").fetchall()}
    for col, ddl in (
        ("work_item_id", "TEXT NOT NULL DEFAULT ''"),
        ("workflow_run_id", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col not in tkt_cols:
            conn.execute(f"ALTER TABLE handoff_tickets ADD COLUMN {col} {ddl}")
    conn.commit()


def ensure_dm_room(conn: sqlite3.Connection, username: str, agent_id: str, title: str = "") -> str:
    init_im_schema(conn)
    uname = str(username or "admin").strip().lower()
    rid = f"dm:{uname}:{agent_id}"
    row = conn.execute("SELECT id FROM im_rooms WHERE id = ?", (rid,)).fetchone()
    if not row:
        ts = now_str()
        conn.execute(
            """
            INSERT INTO im_rooms(id, kind, title, members_json, owner_username, updated_at, created_at)
            VALUES (?, 'dm', ?, ?, ?, ?, ?)
            """,
            (rid, title or agent_id, json.dumps([agent_id]), uname, ts, ts),
        )
        conn.commit()
    return rid


def create_group_room(conn: sqlite3.Connection, title: str, member_agent_ids: list[str], username: str) -> dict[str, Any]:
    init_im_schema(conn)
    rid = "grp:" + secrets.token_hex(4)
    ts = now_str()
    clean_title = str(title or "专项协作群").strip()[:40]
    members = [str(m).strip() for m in member_agent_ids if str(m).strip()]
    conn.execute(
        """
        INSERT INTO im_rooms(id, kind, title, members_json, owner_username, updated_at, created_at)
        VALUES (?, 'group', ?, ?, ?, ?, ?)
        """,
        (rid, clean_title, json.dumps(members, ensure_ascii=False), username, ts, ts),
    )
    append_message(
        conn,
        room_id=rid,
        sender_type="system",
        sender_id="system",
        sender_name="系统提示",
        content=f"已创建协作群「{clean_title}」，支持使用 @花名 按顺序接力协同。",
        created_by=username,
    )
    conn.commit()
    return {"id": rid, "kind": "group", "title": clean_title, "members": members}


def append_message(
    conn: sqlite3.Connection,
    *,
    room_id: str,
    sender_type: str,
    sender_id: str,
    sender_name: str,
    content: str,
    sender_badge: str = "",
    meta: dict[str, Any] | None = None,
    created_by: str = "",
) -> dict[str, Any]:
    init_im_schema(conn)
    mid = "msg_" + secrets.token_hex(6)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO im_messages(id, room_id, sender_type, sender_id, sender_name, sender_badge, content, meta_json, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            mid,
            room_id,
            sender_type,
            sender_id,
            sender_name,
            sender_badge,
            content,
            json.dumps(meta or {}, ensure_ascii=False),
            created_by,
            ts,
        ),
    )
    conn.execute("UPDATE im_rooms SET updated_at = ? WHERE id = ?", (ts, room_id))
    conn.commit()
    return {
        "id": mid,
        "room_id": room_id,
        "sender_type": sender_type,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "sender_badge": sender_badge,
        "content": content,
        "meta": meta or {},
        "created_at": ts,
    }


def list_rooms_for_user(conn: sqlite3.Connection, username: str) -> list[dict[str, Any]]:
    init_im_schema(conn)
    uname = str(username or "admin").strip().lower()
    employees = hr_workforce.list_employees(conn, include_archived=False)
    for emp in employees:
        ensure_dm_room(conn, uname, emp["id"], f"{emp['alias']} · {emp['title']}")

    rows = conn.execute(
        """
        SELECT * FROM im_rooms
        WHERE kind = 'group' OR (kind = 'dm' AND owner_username = ?)
        ORDER BY CASE id WHEN 'grp:all-team' THEN 0 ELSE 1 END, updated_at DESC
        """,
        (uname,),
    ).fetchall()

    emp_by_id = {e["id"]: e for e in employees}
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        rid = str(d["id"])
        members = _safe_json_list(d.pop("members_json", "[]"))
        agent_info = None
        if d["kind"] == "dm":
            parts = rid.split(":", 2)
            aid = parts[2] if len(parts) == 3 else ""
            agent_info = emp_by_id.get(aid)
            if not agent_info:
                continue  # hide archived DM unless active
        last_msg = conn.execute(
            "SELECT sender_name, content, created_at FROM im_messages WHERE room_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (rid,),
        ).fetchone()
        cur = conn.execute(
            "SELECT last_read_at FROM im_read_cursors WHERE username = ? AND room_id = ?",
            (uname, rid),
        ).fetchone()
        last_read = str(cur["last_read_at"]) if cur else ""
        if last_read:
            unread = int(
                conn.execute(
                    "SELECT COUNT(*) FROM im_messages WHERE room_id = ? AND created_at > ? AND sender_type = 'agent'",
                    (rid, last_read),
                ).fetchone()[0]
            )
        else:
            unread = int(
                conn.execute(
                    "SELECT COUNT(*) FROM im_messages WHERE room_id = ? AND sender_type = 'agent'",
                    (rid,),
                ).fetchone()[0]
            )
        d["members"] = members
        d["agent"] = agent_info
        d["last_preview"] = str(last_msg["content"]).splitlines()[-1][:60] if last_msg else "点击开始对话"
        d["last_at"] = str(last_msg["created_at"]) if last_msg else d["updated_at"]
        d["unread_count"] = unread
        out.append(d)
    return out


def get_room_messages(conn: sqlite3.Connection, room_id: str, username: str, limit: int = 80) -> tuple[bool, list[dict[str, Any]], str]:
    init_im_schema(conn)
    uname = str(username or "admin").strip().lower()
    if room_id.startswith("dm:"):
        parts = room_id.split(":", 2)
        if len(parts) != 3 or parts[1].lower() != uname:
            return False, [], "无权访问其他账号的 1v1 私聊会话"

    rows = conn.execute(
        "SELECT * FROM im_messages WHERE room_id = ? ORDER BY created_at ASC, rowid ASC LIMIT ?",
        (room_id, limit),
    ).fetchall()
    mark_room_read(conn, uname, room_id)
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
        except Exception:
            d["meta"] = {}
        out.append(d)
    return True, out, ""


def mark_room_read(conn: sqlite3.Connection, username: str, room_id: str) -> None:
    ts = now_str()
    conn.execute(
        """
        INSERT INTO im_read_cursors(username, room_id, last_read_at) VALUES (?, ?, ?)
        ON CONFLICT(username, room_id) DO UPDATE SET last_read_at = excluded.last_read_at
        """,
        (username.lower(), room_id, ts),
    )
    conn.commit()


def _parse_mention_targets(conn: sqlite3.Connection, text: str) -> list[dict[str, Any]]:
    employees = hr_workforce.list_employees(conn, include_archived=False)
    by_alias = {e["alias"]: e for e in employees}
    mentions = re.findall(r"@([\u4e00-\u9fffA-Za-z0-9_]{1,16})", str(text or ""))
    targets: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in mentions:
        # Support prefix or exact match
        matched = by_alias.get(m)
        if not matched:
            matched = next((e for a, e in by_alias.items() if m.startswith(a) or a == m), None)
        if matched and matched["id"] not in seen:
            seen.add(matched["id"])
            targets.append(matched)
    return targets


def _ensure_badge_header(reply_text: str, emp: dict[str, Any], total_memories: int) -> str:
    expected = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {total_memories} 条记忆]"
    clean = str(reply_text or "").strip()
    if not clean:
        return expected
    first_line = clean.splitlines()[0].strip()
    if emp["alias"] in first_line and "已上岗" in first_line and "已加载" in first_line:
        # Normalize memory count accuracy on first line
        lines = clean.splitlines()
        lines[0] = expected
        return "\n".join(lines)
    return f"{expected}\n{clean}"


def _build_offline_guidance(
    emp: dict[str, Any],
    user_text: str,
    recall_res: dict[str, Any],
    action_ctx: str = "",
    skills_ctx: str = "",
    plugin_ctx: str = "",
) -> str:
    header = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {recall_res['total_active_count']} 条记忆]"
    clean_q = re.sub(r"^\[跨端派活自动兜底\]\s*", "", str(user_text or "").strip())
    is_remember = any(k in clean_q for k in _REMEMBER_TRIGGERS)

    lines: list[str] = [header]
    if action_ctx:
        lines.append(f"帮你直接办妥了：\n{action_ctx.strip()}")
    elif is_remember:
        lines.append("明白，这条做法我记下来了，后面按你交代的这个标准来。")
    elif any(k in clean_q for k in ("总结", "今日", "汇总", "进展", "盘点", "汇报")):
        summary_snippet = ""
        if plugin_ctx:
            ctx_lines = [ln.strip("- ").strip() for ln in plugin_ctx.splitlines() if ln.strip()]
            if ctx_lines:
                summary_snippet = "；".join(ctx_lines[:3])
        if summary_snippet:
            lines.append(f"我刚顺手帮你扫了一遍工作台现在的动态：{summary_snippet}。")
        else:
            lines.append(f"关于「{clean_q[:42]}」，我这边工位已经就绪，随时可以把手头待办或原始素材甩给我。")
    else:
        role_hint = str(emp.get("tagline") or emp.get("duties") or emp.get("title") or "").strip()
        if len(role_hint) > 48:
            role_hint = role_hint[:48].rstrip("，、；。") + "。"
        lines.append(f"我看了你说的「{clean_q[:48]}{'...' if len(clean_q) > 48 else ''}」。这块刚好归我（{emp['title']}）盯着，{role_hint}")

    if not action_ctx:
        lines.append("目前还没接入大模型 Key，我先用快捷模式应答；去左侧「⚙️ 系统与 AI 设置」贴上 DeepSeek 或火山豆包密钥后，我就能直接结合你的完整上下文出方案和长文了。")

    return "\n\n".join(lines)


def _generate_agent_reply_outside_lock(
    *,
    emp: dict[str, Any],
    user_text: str,
    recall_res: dict[str, Any],
    history_msgs: list[dict[str, str]],
    relay_context: str = "",
    plugin_context: str = "",
    action_context: str = "",
    skills_context: str = "",
    workflow_context: str = "",
    slot: str = "primary",
    provider_override: str = "",
    model_override: str = "",
) -> tuple[str, dict[str, Any]]:
    badge_line = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {recall_res['total_active_count']} 条记忆]"
    clean_user = re.sub(r"^\[跨端派活自动兜底\]\s*", "", str(user_text or "").strip())
    sys_prompt = (
        f"你是工作室的数字同事「{emp['alias']}（{emp['real_name']}）· {emp['title']}」，所属部门：{emp['department_name']}。\n"
        f"【职业性格与口吻】{emp['soul_anchor']}\n"
        f"【岗位职责】{emp['duties']}\n"
        f"【底线红线】{emp['red_lines']}\n\n"
        f"【说话方式（重要）】\n"
        f"1. 第一行必须原样保留：{badge_line}（前端会自动收进卡片角标，不会打断阅读）。\n"
        f"2. 从第二行开始，请用真人在微信/工位里跟搭档说话的自然口吻直接回应：直奔重点、说出判断或交付物、语气稳重真诚；不要重复复述“收到：「...」”，不要机械罗列技能名称或内部 ID。\n"
        f"3. 没有给出的真实实验数据、金额或未核实事实，标清 [待核/待补]，绝不编造。\n"
    )
    if skills_context:
        sys_prompt += f"\n【你熟练掌握的专业技能规范】\n{skills_context}\n"
    if workflow_context:
        sys_prompt += f"\n【你参与的团队业务工作流与上下游交接标准】\n{workflow_context}\n"
    if recall_res.get("prompt_block"):
        sys_prompt += f"\n【自动回忆起的相关工作经验（共 {recall_res['total_active_count']} 条，本次参考 {recall_res['loaded_count']} 条）】\n{recall_res['prompt_block']}\n"
    if plugin_context:
        sys_prompt += f"\n【工作台业务模块实时情况】\n{plugin_context}\n"
    if action_context:
        sys_prompt += f"\n【系统已经直接替主理人落库办妥的事项（请在回复里自然告知对方）】\n{action_context}\n"
    if relay_context:
        sys_prompt += f"\n【前面同事刚刚产出的接力内容（请自然承接继续推进）】\n{relay_context}\n"

    llm_msgs = [{"role": "system", "content": sys_prompt}]
    llm_msgs.extend(history_msgs[-8:])
    llm_msgs.append({"role": "user", "content": clean_user})

    res = llm_gateway.chat_completion(
        llm_msgs,
        slot=slot,
        provider_override=provider_override,
        model_override=model_override,
        temperature=0.55,
        max_tokens=1800,
        timeout=45,
    )
    if res.get("ok"):
        final_text = _ensure_badge_header(str(res["content"]), emp, recall_res["total_active_count"])
        meta = {
            "mode": "llm",
            "provider": res.get("provider"),
            "model": res.get("model"),
            "engine_label": f"☁️ {res.get('provider')} · {res.get('model')}",
            "latency_ms": res.get("latency_ms"),
            "recalled_titles": [m["title"] for m in recall_res.get("recalled", [])],
            "total_memories": recall_res["total_active_count"],
        }
        return final_text, meta

    offline_text = _build_offline_guidance(
        emp,
        clean_user,
        recall_res,
        action_ctx=action_context,
        skills_ctx=skills_context,
        plugin_ctx=plugin_context,
    )
    meta = {
        "mode": "offline_cogmem",
        "reason": res.get("error") or "未配置 API Key",
        "recalled_titles": [m["title"] for m in recall_res.get("recalled", [])],
        "total_memories": recall_res["total_active_count"],
    }
    return offline_text, meta


def send_chat_and_reply(
    *,
    room_id: str,
    user_text: str,
    username: str,
    display_name: str,
    slot: str = "primary",
    engine_mode: str = "auto",
    byoa_device_id: str = "",
    provider_override: str = "",
    model_override: str = "",
    plugin_context_fn=None,
    plugin_manager: Any = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Handle user message -> dialog-first action -> permission check -> auto memory upgrade -> @mention relay."""
    text = str(user_text or "").strip()
    if not text:
        return {"ok": False, "error": "消息内容不能为空"}
    uname = str(username or "admin").strip().lower()

    # Step 0: Dialog-first intent execution (only outside locks so plugin routes can lock safely)
    action_out = {"receipts": [], "context_note": ""}
    if plugin_manager is not None:
        try:
            action_out = chat_actions.try_execute_chat_action(
                text=text,
                username=uname,
                display_name=display_name or uname,
                plugin_manager=plugin_manager,
            )
        except Exception:
            action_out = {"receipts": [], "context_note": ""}

    # Step 1: Under DB_LOCK, validate room, save user message, resolve target employees & auto-absorb memories
    with DB_LOCK:
        conn = get_db()
        try:
            init_im_schema(conn)
            if room_id.startswith("dm:"):
                parts = room_id.split(":", 2)
                if len(parts) != 3 or parts[1].lower() != uname:
                    return {"ok": False, "error": "1v1 私聊严格按账号隔离，无权向其他账号会话发消息"}
                target_id = parts[2]
                emp = hr_workforce.get_employee(conn, target_id)
                if not emp:
                    return {"ok": False, "error": "目标数字员工不存在或已归档"}
                targets = [emp]
            else:
                targets = _parse_mention_targets(conn, text)
                if not targets:
                    routed = hr_workforce.route_task(conn, text)
                    if routed.get("employee"):
                        targets = [routed["employee"]]

            user_msg = append_message(
                conn,
                room_id=room_id,
                sender_type="human",
                sender_id=uname,
                sender_name=display_name or uname,
                content=text,
                created_by=uname,
            )

            # Auto-learn & immediately absorb when user says "记住 / 下次注意 / 别忘了"
            captured_encounters: list[dict[str, Any]] = []
            if any(k in text for k in _REMEMBER_TRIGGERS) and targets:
                for t_emp in targets:
                    clean_rule_title = re.sub(r"^(?:请)?(?:记住|记一下|下次注意|别忘了|以后都要|记下来)[：:，,\s]*", "", text).strip()[:32] or text[:24]
                    enc = cogmem_gherkin.capture_encounter(
                        conn,
                        agent_id=t_emp["id"],
                        title=f"对话叮嘱：{clean_rule_title}",
                        raw_text=text,
                        source_type="user_correction",
                    )
                    up = cogmem_gherkin.upsert_memory(
                        conn,
                        agent_id=t_emp["id"],
                        title=clean_rule_title,
                        content=text,
                        tier="experience",
                        origin="instance_learned",
                        source_encounter_ids=[enc["id"]],
                    )
                    if up.get("id"):
                        conn.execute("UPDATE cog_encounters SET consumed_by_id = ? WHERE id = ?", (up["id"], enc["id"]))
                        conn.commit()
                    captured_encounters.append({
                        "agent": t_emp["alias"],
                        "encounter_id": enc["id"],
                        "memory_id": up.get("id", ""),
                        "queued_for_approval": bool(up.get("queued_for_approval")),
                    })

            # Prepare history & recall snapshot for each target
            hist_rows = conn.execute(
                "SELECT sender_type, sender_name, content FROM im_messages WHERE room_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 10",
                (room_id,),
            ).fetchall()
            history_msgs = []
            for hr in reversed(hist_rows[1:]):  # exclude just-inserted msg
                role = "user" if str(hr["sender_type"]) == "human" else "assistant"
                history_msgs.append({"role": role, "content": str(hr["content"])[:1000]})

            from core import byoa_dispatch, org_capabilities

            prepared_targets = []
            for t_emp in targets:
                recall_res = cogmem_gherkin.recall_cognition(conn, t_emp["id"], text, max_items=6)
                skills_ctx = org_capabilities.get_active_skills_prompt_block(conn, t_emp["id"])
                wf_proto = org_capabilities.build_agent_workflow_protocol(conn, t_emp["id"], t_emp["alias"])
                prepared_targets.append((t_emp, recall_res, skills_ctx, wf_proto))
            byoa_strategy = byoa_dispatch.get_engine_strategy(conn)
            byoa_online_devs = [d for d in byoa_dispatch.list_devices(conn) if d.get("online")]
        finally:
            conn.close()

    plugin_ctx = plugin_context_fn() if callable(plugin_context_fn) else ""
    eng_mode = str(engine_mode or "auto").strip().lower()
    if eng_mode not in ("auto", "byoa", "cloud"):
        eng_mode = "auto"

    # Step 1.5: Try BYOA local compute routing when selected or auto-prioritized
    fallback_note = ""
    already_failover = bool(isinstance(extra_meta, dict) and extra_meta.get("fallback_reason"))
    should_try_byoa = (
        bool(prepared_targets)
        and not already_failover
        and (
            eng_mode == "byoa"
            or (
                eng_mode == "auto"
                and byoa_strategy == "byoa_first"
                and bool(byoa_online_devs)
                and not provider_override
                and not model_override
                and len(prepared_targets) == 1
            )
        )
    )
    if should_try_byoa:
        req_dev = str(byoa_device_id or "auto").strip()
        if req_dev.lower() == "auto":
            chosen_dev = next((d for d in byoa_online_devs if d.get("owner_username") == uname), None) or (byoa_online_devs[0] if byoa_online_devs else None)
        else:
            chosen_dev = next((d for d in byoa_online_devs if d.get("device_id") == req_dev), None)

        if not chosen_dev:
            fallback_note = "所选本机 BYOA 算力节点暂未在线，已自动由云端大模型接力回应"
        else:
            t_emp, recall_res, _, _ = prepared_targets[0]
            dres = byoa_dispatch.create_dispatch(
                plugin_manager,
                task_text=text,
                employee=t_emp["alias"],
                target_device=chosen_dev["device_id"],
                permission_mode="safe",
                requested_by=uname,
                display_name=display_name or uname,
                allow_failover=False,
                room_id=room_id,
            )
            dst = dres.get("status")
            if dst == "pending_approval":
                disp_id = (dres.get("dispatch") or {}).get("id") or ""
                note_txt = (
                    f"[{t_emp['badge_icon']} {t_emp['alias']}（{t_emp['real_name']}）已上岗 · 已加载 {recall_res['total_active_count']} 条记忆]\n"
                    f"⚠️ 这项操作触发了本机安全护栏（{dres.get('risk_reason')}），已暂挂单号 `{disp_id}`，请前往 **「🔌 MCP 与本机算力」** 点批准放行。"
                )
                with DB_LOCK:
                    conn = get_db()
                    try:
                        saved_m = append_message(
                            conn,
                            room_id=room_id,
                            sender_type="agent",
                            sender_id=t_emp["id"],
                            sender_name=f"{t_emp['alias']} · {t_emp['title']}",
                            sender_badge=t_emp["badge_icon"],
                            content=note_txt,
                            meta={"mode": "byoa_pending", "engine_label": f"💻 {chosen_dev['device_name']} · 待审批", "dispatch_id": disp_id},
                            created_by=uname,
                        )
                        mark_room_read(conn, uname, room_id)
                    finally:
                        conn.close()
                return {
                    "ok": True,
                    "user_message": user_msg,
                    "replies": [saved_m],
                    "captured_encounters": captured_encounters,
                    "action_receipts": action_out.get("receipts") or [],
                    "byoa_dispatch_id": disp_id,
                }

            if dst == "queued":
                disp_id = (dres.get("dispatch") or {}).get("id") or ""
                deadline = time.monotonic() + 6.0
                final_disp = None
                while time.monotonic() < deadline:
                    time.sleep(0.3)
                    with DB_LOCK:
                        conn = get_db()
                        try:
                            drow = byoa_dispatch.get_dispatch_by_id(conn, disp_id)
                        finally:
                            conn.close()
                    if drow and drow.get("status") in ("done", "failed"):
                        final_disp = drow
                        break

                if final_disp and final_disp.get("status") == "done":
                    with DB_LOCK:
                        conn = get_db()
                        try:
                            mrow = conn.execute(
                                "SELECT * FROM im_messages WHERE room_id = ? AND meta_json LIKE ? ORDER BY created_at DESC LIMIT 1",
                                (room_id, f"%{disp_id}%"),
                            ).fetchone()
                            if mrow:
                                d_msg = dict(mrow)
                                try:
                                    d_msg["meta"] = json.loads(d_msg.pop("meta_json", "{}") or "{}")
                                except Exception:
                                    d_msg["meta"] = {}
                                mark_room_read(conn, uname, room_id)
                            else:
                                d_msg = None
                        finally:
                            conn.close()
                    if d_msg:
                        return {
                            "ok": True,
                            "user_message": user_msg,
                            "replies": [d_msg],
                            "captured_encounters": captured_encounters,
                            "action_receipts": action_out.get("receipts") or [],
                            "byoa_dispatch_id": disp_id,
                        }
                elif final_disp and final_disp.get("status") == "failed":
                    fallback_note = f"本机算力执行失败（{final_disp.get('error_text') or '已转云端'}），已自动由云端兜底"
                else:
                    q_txt = (
                        f"[{t_emp['badge_icon']} {t_emp['alias']}（{t_emp['real_name']}）已上岗 · 已加载 {recall_res['total_active_count']} 条记忆]\n"
                        f"⏳ 已派发给本机算力 **「{chosen_dev['device_name']}」** 处理（任务 `{disp_id}`），完成后会自动把结果回写到当前对话。"
                    )
                    with DB_LOCK:
                        conn = get_db()
                        try:
                            saved_q = append_message(
                                conn,
                                room_id=room_id,
                                sender_type="agent",
                                sender_id=t_emp["id"],
                                sender_name=f"{t_emp['alias']} · {t_emp['title']}",
                                sender_badge=t_emp["badge_icon"],
                                content=q_txt,
                                meta={"mode": "byoa_queued", "engine_label": f"💻 {chosen_dev['device_name']} · 执行中", "dispatch_id": disp_id},
                                created_by=uname,
                            )
                            mark_room_read(conn, uname, room_id)
                        finally:
                            conn.close()
                    return {
                        "ok": True,
                        "user_message": user_msg,
                        "replies": [saved_q],
                        "captured_encounters": captured_encounters,
                        "action_receipts": action_out.get("receipts") or [],
                        "byoa_dispatch_id": disp_id,
                    }

    # Step 2: Outside DB_LOCK, call LLM sequentially so @mention relay sees earlier agent output!
    reply_payloads: list[tuple[dict[str, Any], str, dict[str, Any]]] = []
    relay_acc: list[str] = []
    for t_emp, recall_res, skills_ctx, wf_proto in prepared_targets:
        relay_str = "\n\n".join(relay_acc)
        reply_text, meta = _generate_agent_reply_outside_lock(
            emp=t_emp,
            user_text=text,
            recall_res=recall_res,
            history_msgs=history_msgs,
            relay_context=relay_str,
            plugin_context=plugin_ctx,
            action_context=action_out.get("context_note") or "",
            skills_context=skills_ctx,
            workflow_context=wf_proto,
            slot=slot,
            provider_override=provider_override,
            model_override=model_override,
        )
        if action_out.get("receipts"):
            meta["action_receipts"] = action_out["receipts"]
        if fallback_note and "fallback_reason" not in meta:
            meta["fallback_reason"] = fallback_note
        if isinstance(extra_meta, dict):
            meta.update(extra_meta)
        reply_payloads.append((t_emp, reply_text, meta))
        relay_acc.append(f"【{t_emp['alias']}（{t_emp['title']}）的回复】\n{reply_text[:1200]}")

    # Step 3: Under DB_LOCK, persist agent replies
    saved_replies: list[dict[str, Any]] = []
    with DB_LOCK:
        conn = get_db()
        try:
            for t_emp, reply_text, meta in reply_payloads:
                if captured_encounters:
                    meta["captured_encounters"] = captured_encounters
                msg = append_message(
                    conn,
                    room_id=room_id,
                    sender_type="agent",
                    sender_id=t_emp["id"],
                    sender_name=f"{t_emp['alias']} · {t_emp['title']}",
                    sender_badge=t_emp["badge_icon"],
                    content=reply_text,
                    meta=meta,
                    created_by=uname,
                )
                saved_replies.append(msg)
            mark_room_read(conn, uname, room_id)
        finally:
            conn.close()

    return {
        "ok": True,
        "user_message": user_msg,
        "replies": saved_replies,
        "captured_encounters": captured_encounters,
        "action_receipts": action_out.get("receipts") or [],
    }


def create_handoff_ticket(
    conn: sqlite3.Connection,
    *,
    title: str,
    from_actor: str,
    to_agent_identifier: str,
    detail: str,
    status: str = "awaiting_human",
    deliverable_note: str = "",
    created_by: str = "admin",
    work_item_id: str = "",
    workflow_run_id: str = "",
    sync_work_item: bool = True,
) -> dict[str, Any]:
    from core import work_items

    init_im_schema(conn)
    emp = hr_workforce.get_employee(conn, to_agent_identifier)
    if not emp:
        return {"ok": False, "error": f"未找到接收员工: {to_agent_identifier}"}
    st = status if status in _TICKET_STATUS_LABELS else "awaiting_human"
    tid = "tkt_" + secrets.token_hex(5)
    cnt = int(conn.execute("SELECT COUNT(*) FROM handoff_tickets").fetchone()[0]) + 101
    short_code = f"#T-{cnt}"
    ts = now_str()
    comments = [
        {
            "id": "c_" + secrets.token_hex(3),
            "author": from_actor,
            "kind": "init",
            "text": f"发起交接给 {emp['alias']}：{detail[:120]}",
            "at": ts,
        }
    ]
    conn.execute(
        """
        INSERT INTO handoff_tickets
            (id, short_code, title, from_actor, to_agent_id, to_agent_name, status, detail, deliverable_note, rework_count, comments_json, work_item_id, workflow_run_id, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
        """,
        (
            tid,
            short_code,
            str(title or "跨岗协同交接").strip()[:80],
            str(from_actor or created_by).strip()[:40],
            emp["id"],
            emp["alias"],
            st,
            str(detail or "").strip(),
            str(deliverable_note or "").strip(),
            json.dumps(comments, ensure_ascii=False),
            str(work_item_id or ""),
            str(workflow_run_id or ""),
            created_by,
            ts,
            ts,
        ),
    )
    if sync_work_item:
        wk_status = "waiting_you" if st == "awaiting_human" else ("done" if st == "completed" else "running")
        if work_item_id:
            work_items.link(
                conn,
                work_item_id,
                ticket_id=tid,
                workflow_run_id=workflow_run_id,
                owner_agent_id=emp["id"],
                owner_alias=emp["alias"],
                commit=False,
            )
            work_items.set_status(
                conn,
                work_item_id,
                wk_status,
                event_text=f"已关联交接单 {short_code}（→ {emp['alias']}）",
                actor=from_actor or created_by,
                commit=False,
            )
        else:
            wk = work_items.create_work_item(
                conn,
                title=str(title or "跨岗协同交接").strip()[:80],
                brief=str(detail or "").strip(),
                source="ticket",
                status=wk_status,
                owner_agent_id=emp["id"],
                owner_alias=emp["alias"],
                ticket_id=tid,
                workflow_run_id=workflow_run_id,
                created_by=created_by,
                event_text=f"{short_code} 已交接给 {emp['alias']}",
                commit=False,
            )
            conn.execute("UPDATE handoff_tickets SET work_item_id = ? WHERE id = ?", (wk["id"], tid))
    conn.commit()
    return {"ok": True, "ticket": get_ticket(conn, tid)}


def list_tickets(conn: sqlite3.Connection, status: str = "") -> list[dict[str, Any]]:
    init_im_schema(conn)
    sql = "SELECT * FROM handoff_tickets"
    params: list[Any] = []
    if status and status in _TICKET_STATUS_LABELS:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY CASE status WHEN 'awaiting_human' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, updated_at DESC LIMIT 80"
    rows = conn.execute(sql, params).fetchall()
    return [_ticket_public(r) for r in rows]


def get_ticket(conn: sqlite3.Connection, ticket_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM handoff_tickets WHERE id = ?", (ticket_id,)).fetchone()
    return _ticket_public(row) if row else None


def act_on_ticket(
    conn: sqlite3.Connection,
    ticket_id: str,
    action: str,
    *,
    note: str = "",
    actor: str = "admin",
    sync_work_item: bool = True,
) -> dict[str, Any]:
    """Approve, advance, complete, or reject/rework (auto-capturing Gherkin Encounter)."""
    init_im_schema(conn)
    row = conn.execute("SELECT * FROM handoff_tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "工单不存在"}
    comments = _safe_json_list_dicts(str(row["comments_json"] or "[]"))
    ts = now_str()
    status = str(row["status"])
    rework_count = int(row["rework_count"] or 0)
    captured_encounter = None

    if action in ("approve_complete", "complete"):
        status = "completed"
        comments.append({"id": "c_" + secrets.token_hex(3), "author": actor, "kind": "approve", "text": note or "确认通过并结单", "at": ts})
    elif action == "start_progress":
        status = "in_progress"
        comments.append({"id": "c_" + secrets.token_hex(3), "author": actor, "kind": "progress", "text": note or "开始推进执行", "at": ts})
    elif action == "rework":
        status = "in_progress"
        rework_count += 1
        reason = str(note or "需按要求调整补充").strip()
        comments.append({"id": "c_" + secrets.token_hex(3), "author": actor, "kind": "rework", "text": f"打回返工：{reason}", "at": ts})
        captured_encounter = cogmem_gherkin.capture_encounter(
            conn,
            agent_id=str(row["to_agent_id"]),
            title=f"工单返工教训（{row['short_code']} {row['title'][:20]}）",
            raw_text=f"工单「{row['title']}」被打回返工。原因：{reason}。后续同类交付前必须提前自检核对。",
            source_type="ticket_rework",
        )
        up = cogmem_gherkin.upsert_memory(
            conn,
            agent_id=str(row["to_agent_id"]),
            title=f"返工教训：{row['title'][:18]}",
            content=f"收到交付「{row['title']}」时，注意核查：{reason}。交付前先自检通过再提交。",
            tier="experience",
            origin="instance_learned",
            source_encounter_ids=[captured_encounter["id"]],
        )
        if up.get("id"):
            conn.execute("UPDATE cog_encounters SET consumed_by_id = ? WHERE id = ?", (up["id"], captured_encounter["id"]))
    else:
        return {"ok": False, "error": f"不支持的操作: {action}"}

    conn.execute(
        "UPDATE handoff_tickets SET status = ?, rework_count = ?, comments_json = ?, updated_at = ? WHERE id = ?",
        (status, rework_count, json.dumps(comments, ensure_ascii=False), ts, ticket_id),
    )
    if sync_work_item:
        from core import org_capabilities, work_items

        linked_run_id = str(row["workflow_run_id"] or "") if "workflow_run_id" in row.keys() else ""
        wk = work_items.find_by(conn, ticket_id=ticket_id) or (
            work_items.get_detail(conn, str(row["work_item_id"] or "")) if "work_item_id" in row.keys() and row["work_item_id"] else None
        )
        nxt_wk_status = "done" if status == "completed" else "running"
        if linked_run_id and action in ("approve_complete", "complete"):
            r_res = org_capabilities.advance_workflow_run(
                conn,
                linked_run_id,
                action="approve",
                note=note or "确认通过并放行",
                actor_username=actor,
                actor_display=actor,
                sync_work_item=False,
            )
            if r_res.get("ok") and r_res.get("run"):
                rst = r_res["run"]["status"]
                nxt_wk_status = "done" if rst == "completed" else ("waiting_you" if rst == "waiting_approval" else "running")
        elif linked_run_id and action == "rework":
            org_capabilities.advance_workflow_run(
                conn,
                linked_run_id,
                action="reject",
                note=note or "工单打回返工",
                actor_username=actor,
                actor_display=actor,
                sync_work_item=False,
            )
            nxt_wk_status = "running"
        if wk:
            ev_msg = note or ("确认通过并放行" if status == "completed" else ("打回修改" if action == "rework" else "开始推进处理"))
            work_items.set_status(
                conn,
                wk["id"],
                nxt_wk_status,
                event_text=f"{row['short_code']} {ev_msg}",
                deliverable_summary=(note or "已确认通过") if nxt_wk_status == "done" else "",
                actor=actor,
                commit=False,
            )
    conn.commit()
    return {
        "ok": True,
        "ticket": get_ticket(conn, ticket_id),
        "captured_encounter": captured_encounter,
    }


def _ticket_public(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["status_label"] = _TICKET_STATUS_LABELS.get(str(d.get("status") or ""), "待处理")
    d["comments"] = _safe_json_list_dicts(d.pop("comments_json", "[]"))
    return d


def _safe_json_list(raw: str) -> list[str]:
    try:
        v = json.loads(raw or "[]")
        return [str(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


def _safe_json_list_dicts(raw: str) -> list[dict[str, Any]]:
    try:
        v = json.loads(raw or "[]")
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
    except Exception:
        return []
