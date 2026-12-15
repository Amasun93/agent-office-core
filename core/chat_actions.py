"""Dialog-First ('Chat is all you need') Intent & Action Dispatcher.

Translates plain spoken/typed sentences from Home or IM directly into real
operations across built-in plugins, digital workforce onboarding/recruiting,
and handoff tickets — zero form-filling required.
"""

from __future__ import annotations

import datetime
import re
import sqlite3
from typing import Any

from core.db import DB_LOCK, get_db, now_str
from core import hr_workforce

_PLUGIN_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("schedule_todos", ("日程", "待办", "日历", "提醒板")),
    ("meeting_notes", ("会议纪要", "会议记录", "听记", "语音纪要")),
    ("project_board", ("推进看板", "项目看板", "项目板")),
    ("easy_ledger", ("记账本", "随手记账", "账本", "记账")),
    ("client_leads", ("客户询单", "客户本", "线索本", "询单")),
    ("media_planner", ("自媒体选题", "选题排期", "新媒体")),
    ("knowledge_docs", ("常用资料", "资料库")),
    ("ai_mailbox", ("ai邮箱", "AI邮箱", "邮箱助手", "邮箱")),
    ("smart_devices", ("智能设备", "米家", "设备中心", "3d打印", "3D打印")),
]

_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}


def parse_natural_date_time(text: str) -> dict[str, Any]:
    """Deterministically parse Chinese date & time expressions from a sentence."""
    raw = str(text or "")
    now = datetime.datetime.now()
    target_date = now.date()
    has_explicit_date = False

    if "大后天" in raw:
        target_date = now.date() + datetime.timedelta(days=3)
        has_explicit_date = True
    elif "后天" in raw:
        target_date = now.date() + datetime.timedelta(days=2)
        has_explicit_date = True
    elif "明天" in raw or "明日" in raw:
        target_date = now.date() + datetime.timedelta(days=1)
        has_explicit_date = True
    elif "今天" in raw or "今日" in raw or "今晚" in raw:
        target_date = now.date()
        has_explicit_date = True
    else:
        wm = re.search(r"(下)?(?:周|星期)([一二三四五六日天])", raw)
        if wm:
            day_map = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
            target_wd = day_map[wm.group(2)]
            cur_wd = now.weekday()
            diff = (target_wd - cur_wd) % 7
            if wm.group(1):
                diff = diff + 7 if diff > 0 else 7
            elif diff == 0:
                diff = 7
            target_date = now.date() + datetime.timedelta(days=diff)
            has_explicit_date = True
        else:
            dm = re.search(r"(\d{1,2})[月/-](\d{1,2})日?", raw)
            if dm:
                try:
                    target_date = datetime.date(now.year, int(dm.group(1)), int(dm.group(2)))
                    has_explicit_date = True
                except Exception:
                    pass

    time_str = ""
    tm = re.search(r"(上午|早上|凌晨|中午|下午|傍晚|晚上|今晚)?\s*(\d{1,2}|[一二两三四五六七八九十]{1,3})[点:：](\d{1,2}|半)?分?", raw)
    if tm:
        period = tm.group(1) or ""
        hr_tok = tm.group(2)
        hr = int(hr_tok) if hr_tok.isdigit() else _CN_NUM.get(hr_tok, -1)
        if 0 <= hr <= 24:
            if period in ("下午", "傍晚", "晚上", "今晚") and 1 <= hr < 12:
                hr += 12
            elif period == "中午" and 1 <= hr <= 5:
                hr += 12
            min_tok = tm.group(3)
            minute = 30 if min_tok == "半" else (int(min_tok) if (min_tok and min_tok.isdigit()) else 0)
            if 0 <= hr <= 23 and 0 <= minute <= 59:
                time_str = f"{hr:02d}:{minute:02d}"

    return {
        "has_date_or_time": has_explicit_date or bool(time_str),
        "date": target_date.strftime("%Y-%m-%d"),
        "time": time_str,
        "kind": "schedule" if (has_explicit_date or time_str) else "todo",
    }


def _match_plugin_id(text: str) -> str:
    low = str(text or "").lower()
    for pid, kws in _PLUGIN_KEYWORDS:
        if any(k.lower() in low for k in kws):
            return pid
    return ""


def _ensure_plugin_on(conn: sqlite3.Connection, plugin_manager: Any, pid: str) -> None:
    if plugin_manager and pid not in plugin_manager.get_enabled_ids(conn):
        plugin_manager.set_plugin_enabled(conn, pid, True)


def try_execute_chat_action(
    *,
    text: str,
    username: str,
    display_name: str,
    plugin_manager: Any,
) -> dict[str, Any]:
    """Inspect a user chat utterance and execute concrete plugin/HR/ticket actions when intent is explicit."""
    s = str(text or "").strip()
    if not s:
        return {"receipts": [], "context_note": ""}

    user_obj = {"username": username, "display_name": display_name or username}
    receipts: list[dict[str, Any]] = []
    notes: list[str] = []

    # 0. Prebuilt Department Suite Activation: 开张/启用 <部门名称>
    if any(v in s for v in ("开张", "启用", "开启", "配齐", "搭建")) and any(
        d in s for d in ("部门", "财务", "研发", "造物", "自媒体", "内容", "教研", "公文", "总办", "卖货")
    ) and not any(q in s for q in ("？", "?", "怎么", "步骤")):
        from core import org_capabilities

        suite_map = [
            ("suite_commerce_fin", ("财务", "卖货", "算账", "关账", "闲鱼")),
            ("suite_maker", ("研发", "造物", "硬件", "鸿蒙", "3d")),
            ("suite_media", ("自媒体", "内容", "小红书", "获客")),
            ("suite_gov_edu", ("政企", "公文", "教研", "汇报", "论文")),
            ("suite_hq", ("总办", "底座", "核心")),
        ]
        target_sid = ""
        for sid, kws in suite_map:
            if any(k in s.lower() for k in kws):
                target_sid = sid
                break
        if target_sid:
            with DB_LOCK:
                conn = get_db()
                try:
                    act_res = org_capabilities.activate_department_suite(conn, plugin_manager, target_sid, actor_username=username)
                finally:
                    conn.close()
            if act_res.get("ok"):
                suite = act_res["suite"]
                receipts.append({
                    "icon": suite["icon"],
                    "title": f"已开张预制部门「{suite['name']}」",
                    "summary": f"新上岗 {len(act_res['hired_aliases'])} 人 · 开启 {len(act_res['enabled_modules'])} 个工作模块",
                    "target_tab": "workforce",
                    "plugin_id": "",
                })
                notes.append(f"系统动作已执行：已配齐预制部门「{suite['name']}」。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 1. Explicit Module/Plugin Toggle: 打开/启用/开启/关闭 <模块名>
    if re.match(r"^(?:帮我)?(?:打开|启用|开启|安装|挂载)\s*[^\n]{1,24}$", s) or (
        any(v in s for v in ("打开", "启用", "开启", "关闭", "关掉")) and ("模块" in s or "插件" in s or _match_plugin_id(s))
        and not any(q in s for q in ("怎么", "为什么", "如何", "？", "?"))
        and len(s) <= 28
    ):
        want_enable = not any(v in s for v in ("关闭", "关掉", "禁用", "隐藏"))
        pid = _match_plugin_id(s)
        if pid and plugin_manager:
            with DB_LOCK:
                conn = get_db()
                try:
                    res = plugin_manager.set_plugin_enabled(conn, pid, want_enable)
                finally:
                    conn.close()
            if res.get("ok"):
                meta = res["plugin"]
                act_lbl = "开启" if want_enable else "收起隐藏"
                receipts.append({
                    "icon": meta["icon"],
                    "title": f"已为你{act_lbl}「{meta['name']}」",
                    "summary": "已同步更新左侧菜单，点此直接查看。" if want_enable else "可随时在预制部门与模块重新开启。",
                    "target_tab": "plugin" if want_enable else "plugins",
                    "plugin_id": pid,
                })
                notes.append(f"系统动作已执行：已{act_lbl}工作模块「{meta['name']}」。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 2. Explicit Market Onboarding or Chat-Recruit
    if any(v in s for v in ("上岗", "招进来", "请来", "入职")) and not any(q in s for q in ("？", "?", "怎么", "合理")):
        from core import org_capabilities

        with DB_LOCK:
            conn = get_db()
            try:
                catalog = hr_workforce.load_market_catalog()
                matched_tpl = next((t for t in catalog if t["alias"] in s and not t.get("boot_core")), None)
                if matched_tpl:
                    res = hr_workforce.onboard_from_market(conn, matched_tpl["template_key"], actor_username=username)
                    if res.get("ok"):
                        emp = res["employee"]
                        recs = org_capabilities.get_employee_recommendations(conn, plugin_manager, emp["id"])
                        rec_names = [m["name"] for m in recs.get("recommended_modules") or [] if not m.get("enabled")]
                        rec_hint = f" · 推荐配套模块：{'、'.join(rec_names)}" if rec_names else ""
                        receipts.append({
                            "icon": emp["badge_icon"],
                            "title": f"「{emp['alias']}」已一键上岗",
                            "summary": f"{emp['title']} · 已加载 {emp['memory_count']} 条经验{rec_hint}",
                            "target_tab": "workforce",
                            "plugin_id": "",
                        })
                        notes.append(f"系统动作已执行：已为「{emp['alias']}」办理入职{rec_hint}。")
                        return {"receipts": receipts, "context_note": "\n".join(notes)}
            finally:
                conn.close()

    m_rec = re.match(r"^(?:帮我|请阿招|给阿招)?\s*(?:新招|招一个|招位|招募一个|建个新员工|新增员工)[：:\s]*(.+)$", s)
    if m_rec and not any(q in s for q in ("怎么", "合理", "需要", "？", "?")):
        desc = m_rec.group(1).strip()
        if len(desc) >= 4:
            with DB_LOCK:
                conn = get_db()
                try:
                    existing_aliases = {e["alias"] for e in hr_workforce.list_employees(conn, include_archived=True)}
                finally:
                    conn.close()
            draft = hr_workforce.chat_generate_employee_draft(desc, existing_aliases)
            with DB_LOCK:
                conn = get_db()
                try:
                    rec_res = hr_workforce.recruit_custom_employee(
                        conn,
                        draft,
                        actor_username=username,
                        use_llm_polish=False,
                    )
                finally:
                    conn.close()
            if rec_res.get("ok"):
                emp = rec_res["employee"]
                receipts.append({
                    "icon": emp["badge_icon"],
                    "title": f"已为你招入新同事「{emp['alias']}」",
                    "summary": f"{emp['title']} · 点击前往团队花名册或赛博办公室查看",
                    "target_tab": "workforce",
                    "plugin_id": "",
                })
                notes.append(f"系统动作已执行：已按对话要求创建新数字员工「{emp['alias']}（{emp['title']}）」。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 3. Handoff Ticket: 给阿X派个单 / 交接单
    m_tkt = re.match(r"^(?:给|让)?\s*(阿[\u4e00-\u9fff])\s*(?:派个?单|发个?工单|交接一下)[：:\s]*(.+)$", s)
    if m_tkt:
        from core import im_collab

        alias_target, detail = m_tkt.group(1), m_tkt.group(2).strip()
        with DB_LOCK:
            conn = get_db()
            try:
                t_res = im_collab.create_handoff_ticket(
                    conn,
                    title=detail[:28] or f"派单给{alias_target}",
                    from_actor=display_name or username,
                    to_agent_identifier=alias_target,
                    detail=detail,
                    created_by=username,
                )
            finally:
                conn.close()
        if t_res.get("ok"):
            tk = t_res["ticket"]
            receipts.append({
                "icon": "📋",
                "title": f"已给{tk['to_agent_name']}派发工单 {tk['short_code']}",
                "summary": tk["title"],
                "target_tab": "chatroom",
                "plugin_id": "",
            })
            notes.append(f"系统动作已执行：已向 {tk['to_agent_name']} 派发交接单 {tk['short_code']}。")

    # 4. Easy Ledger: 记一笔 / 收了X元 / 花了X元
    has_amt = bool(re.search(r"(\d+(?:\.\d+)?)\s*(?:元|块|rmb|¥|￥)?", s, re.I))
    if has_amt and (
        re.match(r"^(?:帮我)?记一?笔", s)
        or (any(k in s for k in ("花了", "消费", "支出", "买了", "付了", "收了", "进账", "卖了", "卖出", "收款", "赚了"))
            and any(u in s for u in ("元", "块", "￥", "¥"))
            and len(s) <= 80)
    ):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "easy_ledger", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "easy_ledger")
                    finally:
                        conn.close()
                ent = resp.get("entry") or {}
                sign_lbl = "收入" if ent.get("kind") == "income" else "支出"
                receipts.append({
                    "icon": "💰",
                    "title": f"已记{sign_lbl} ¥{ent.get('amount', 0)}",
                    "summary": f"{ent.get('category', '日常')} · {ent.get('note', s[:30])}",
                    "target_tab": "plugin",
                    "plugin_id": "easy_ledger",
                })
                notes.append(f"系统动作已执行：已写入随手记账本（{sign_lbl} {ent.get('amount')} 元，本月净结余 ¥{resp.get('net_month', 0)}）。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 5. Meeting Notes: 整理成会议纪要 / 会议听记
    if re.search(r"(?:整理|记一下|存成|存为)?(?:会议纪要|语音纪要|开会记录)[：:\s]", s) or (
        len(s) >= 24 and any(k in s for k in ("整理会议", "开完会", "刚才开会", "帮我提炼纪要"))
    ):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "meeting_notes", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "meeting_notes")
                    finally:
                        conn.close()
                mobj = resp.get("meeting") or {}
                receipts.append({
                    "icon": "🎙️",
                    "title": f"已提炼会议纪要：{mobj.get('title', '新会议')[:22]}",
                    "summary": f"拆出 {len(mobj.get('todos') or [])} 条行动项",
                    "target_tab": "plugin",
                    "plugin_id": "meeting_notes",
                })
                notes.append(f"系统动作已执行：已生成结构化会议纪要《{mobj.get('title')}》。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 6. Client Leads: 记个客户 / 询单
    if re.match(r"^(?:帮我)?(?:记个?|新增|记录)?(?:客户|买家|询单|线索)[：:\s]+", s):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "client_leads", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "client_leads")
                    finally:
                        conn.close()
                lead = resp.get("lead") or {}
                receipts.append({
                    "icon": "🎯",
                    "title": f"已记入客户本：{lead.get('name', '新客户')}",
                    "summary": lead.get("need_summary", s[:40]),
                    "target_tab": "plugin",
                    "plugin_id": "client_leads",
                })
                notes.append(f"系统动作已执行：已记录客户线索「{lead.get('name')}」。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 7. Media Planner: 记个小红书选题 / 视频选题
    if re.match(r"^(?:帮我)?(?:记个?|加个?|写个)?(?:小红书|抖音|短视频|自媒体)?\s*选题[：:\s]+", s):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "media_planner", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "media_planner")
                    finally:
                        conn.close()
                item = resp.get("item") or {}
                receipts.append({
                    "icon": "📣",
                    "title": f"已放入选题排期：{item.get('title', s[:20])}",
                    "summary": f"{item.get('platform', '小红书')} · 灵感池",
                    "target_tab": "plugin",
                    "plugin_id": "media_planner",
                })
                notes.append(f"系统动作已执行：已保存自媒体选题《{item.get('title')}》。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 8. Project Board: 新开个项目 / 加个推进事
    if re.match(r"^(?:帮我)?(?:新开|新建|加一个?|记个?)\s*项目[：:\s]+", s):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "project_board", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "project_board")
                    finally:
                        conn.close()
                proj = resp.get("project") or {}
                receipts.append({
                    "icon": "📊",
                    "title": f"已加入推进看板：{proj.get('title', s[:20])}",
                    "summary": "状态：💡 想法待启动",
                    "target_tab": "plugin",
                    "plugin_id": "project_board",
                })
                notes.append(f"系统动作已执行：已创建推进事项《{proj.get('title')}》。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 9. Knowledge Docs: 存进资料库
    if re.match(r"^(?:帮我)?(?:存入|存进|记入|加进)?资料库[：:\s]+", s):
        if plugin_manager:
            st, resp, _ = plugin_manager.dispatch_route("POST", "knowledge_docs", "/quick", {}, {"text": s}, user_obj)
            if st == 200 and resp.get("ok"):
                with DB_LOCK:
                    conn = get_db()
                    try:
                        _ensure_plugin_on(conn, plugin_manager, "knowledge_docs")
                    finally:
                        conn.close()
                doc = resp.get("doc") or {}
                receipts.append({
                    "icon": "🗂️",
                    "title": f"已存入常用资料库：{doc.get('title', '新资料')}",
                    "summary": "全体数字员工回答问题时都会先参考它",
                    "target_tab": "plugin",
                    "plugin_id": "knowledge_docs",
                })
                notes.append(f"系统动作已执行：已将《{doc.get('title')}》写入个人常用资料库。")
                return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 10. Schedule & Todos: 记日程 / 记待办 / 提醒我...
    dt_info = parse_natural_date_time(s)
    is_explicit_todo = bool(
        re.match(r"^(?:帮我)?(?:记一条?|加一条?|记录|新建|安排)?\s*(?:待办|日程|提醒我?)[：:\s]*", s)
        or (dt_info["has_date_or_time"] and any(v in s for v in ("提醒", "别忘了", "要开会", "要去", "要寄", "要交", "约了")))
    )
    if is_explicit_todo and plugin_manager and not any(q in s for q in ("梳理", "有哪些", "多少条", "？", "?")):
        st, resp, _ = plugin_manager.dispatch_route("POST", "schedule_todos", "/quick", {}, {"text": s}, user_obj)
        if st == 200 and resp.get("ok"):
            with DB_LOCK:
                conn = get_db()
                try:
                    _ensure_plugin_on(conn, plugin_manager, "schedule_todos")
                finally:
                    conn.close()
            it = resp.get("item") or {}
            kind_lbl = "日程" if it.get("kind") == "schedule" else "待办"
            when_str = f"{it.get('due_date') or ''} {it.get('due_time') or ''}".strip() or "未指定时间"
            receipts.append({
                "icon": "📅" if it.get("kind") == "schedule" else "✅",
                "title": f"已记入{kind_lbl}：{it.get('title', s[:24])}",
                "summary": f"时间：{when_str}",
                "target_tab": "plugin",
                "plugin_id": "schedule_todos",
            })
            notes.append(f"系统动作已执行：已写入「日程与待办」（{kind_lbl}：{it.get('title')}，时间：{when_str}）。")
            return {"receipts": receipts, "context_note": "\n".join(notes)}

    # 11. Smart Devices / Printer / Mailbox Quick Query Context
    if plugin_manager and any(k in s for k in ("打印机", "空气净化器", "米家", "设备状态")):
        st, resp, _ = plugin_manager.dispatch_route("GET", "smart_devices", "/overview", {}, {}, user_obj)
        if st == 200 and resp.get("ok"):
            notes.append(f"智能设备实时快照：{resp.get('summary_text', '')}")
    if plugin_manager and any(k in s for k in ("邮件", "收件箱", "邮箱")):
        st, resp, _ = plugin_manager.dispatch_route("GET", "ai_mailbox", "/overview", {}, {}, user_obj)
        if st == 200 and resp.get("ok"):
            notes.append(f"AI邮箱实时快照：{resp.get('summary_text', '')}")

    return {"receipts": receipts, "context_note": "\n".join(notes)}
