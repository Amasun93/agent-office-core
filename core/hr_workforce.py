"""HR Workforce, Digital Talent Market (One-Click Onboarding), Custom Recruiting & Task Routing."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from typing import Any

from core.db import BASE_DIR, now_str
from core import cogmem_gherkin, llm_gateway

PRESETS_PATH = os.path.join(BASE_DIR, "presets", "talent_market.json")

# Seat capacities per zone on the 48x22 pixel office grid (Lively, zero overlap)
ZONE_SEAT_CAPACITIES = {
    "maker": 8,
    "growth": 8,
    "strategy": 8,  # Row 1: 4 AI seats + Row 2: Owner + 3 AI seats (total 8 AI seats beside Owner)
}

FUNCTIONAL_ZONES: dict[str, dict[str, Any]] = {
    "核心班底": {"order": 0, "icon": "🏛️", "desc": "出厂自带 · 统筹派活、团队扩编、系统保障与极简界面把关"},
    "软件开发与硬件造物": {"order": 1, "icon": "🛠️", "desc": "写鸿蒙应用、画 3D 打印件、调传感器与嵌入式电路"},
    "自媒体内容获客": {"order": 2, "icon": "📣", "desc": "小红书图文/短视频选题、爆款封面、剪辑节奏与长文输出"},
    "卖货成交与算账": {"order": 3, "icon": "💰", "desc": "闲鱼询单转化、防到手刀售后、BOM 成本与利润核算"},
    "公文汇报与教研": {"order": 4, "icon": "📑", "desc": "大型国企周报/汇报材料、科创课程教案与参赛论文答辩"},
}

EXTRA_AVATAR_GENES = [
    {"hairStyle": "side_part_neat", "hair": "#1E293B", "outfit": "blazer_open", "shirt": "#2563EB", "accent": "#F8FAFC", "accessory": "rect_glasses", "prop": "clip"},
    {"hairStyle": "low_bun", "hair": "#263238", "outfit": "cardigan", "shirt": "#059669", "accent": "#ECFDF5", "accessory": "wire_glasses", "prop": "board"},
    {"hairStyle": "ponytail_side", "hair": "#3B2820", "outfit": "artist_scarf", "shirt": "#DB2777", "accent": "#FDE68A", "accessory": "hair_pin", "prop": "pen"},
    {"hairStyle": "messy_dev", "hair": "#1D1D1F", "outfit": "polo", "shirt": "#D97706", "accent": "#FFFFFF", "accessory": "earpiece", "prop": "chip"},
    {"hairStyle": "spiky_tuft", "hair": "#1F2937", "outfit": "hoodie", "shirt": "#7C3AED", "accent": "#EDE9FE", "accessory": "round_glasses", "prop": "chart"},
    {"hairStyle": "art_wave", "hair": "#2C2C2E", "outfit": "tech_vest", "shirt": "#0891B2", "accent": "#F1F5F9", "accessory": "half_glasses", "prop": "box"},
]


def init_hr_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS org_departments (
            id TEXT PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            zone_code TEXT NOT NULL DEFAULT 'strategy',
            sort_order INTEGER NOT NULL DEFAULT 10,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS digital_employees (
            id TEXT PRIMARY KEY,
            alias TEXT UNIQUE NOT NULL,
            real_name TEXT NOT NULL,
            title TEXT NOT NULL,
            department_id TEXT NOT NULL,
            reports_to TEXT NOT NULL DEFAULT 'admin',
            badge_icon TEXT NOT NULL DEFAULT '🤖',
            tagline TEXT NOT NULL DEFAULT '',
            soul_anchor TEXT NOT NULL,
            duties TEXT NOT NULL,
            red_lines TEXT NOT NULL,
            route_keywords_json TEXT NOT NULL DEFAULT '[]',
            avatar_genes_json TEXT NOT NULL DEFAULT '{}',
            seat_zone TEXT NOT NULL DEFAULT 'maker',
            seat_slot_index INTEGER NOT NULL DEFAULT -1,
            template_key TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_emp_status ON digital_employees(status, seat_zone, seat_slot_index);
        """
    )
    conn.commit()


def load_market_catalog() -> list[dict[str, Any]]:
    if not os.path.isfile(PRESETS_PATH):
        return []
    with open(PRESETS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else (data.get("templates") or [])


def _ensure_department(conn: sqlite3.Connection, dept_name: str, zone_code: str = "strategy") -> str:
    name = str(dept_name or "综合运营部").strip()[:40]
    row = conn.execute("SELECT id FROM org_departments WHERE name = ?", (name,)).fetchone()
    if row:
        return str(row["id"])
    did = "dept_" + secrets.token_hex(4)
    conn.execute(
        "INSERT INTO org_departments(id, name, zone_code, sort_order, created_at) VALUES (?, ?, ?, 20, ?)",
        (did, name, zone_code if zone_code in ZONE_SEAT_CAPACITIES else "strategy", now_str()),
    )
    return did


def allocate_seat_slot(conn: sqlite3.Connection, preferred_zone: str) -> tuple[str, int]:
    """Allocate a non-overlapping seat slot inside preferred zone, or spill to another open zone."""
    zones_order = [preferred_zone] + [z for z in ("strategy", "maker", "growth") if z != preferred_zone]
    for z in zones_order:
        if z not in ZONE_SEAT_CAPACITIES:
            continue
        cap = ZONE_SEAT_CAPACITIES[z]
        used_rows = conn.execute(
            "SELECT seat_slot_index FROM digital_employees WHERE status = 'active' AND seat_zone = ? AND seat_slot_index >= 0",
            (z,),
        ).fetchall()
        used = {int(r["seat_slot_index"]) for r in used_rows}
        for idx in range(cap):
            if idx not in used:
                return z, idx
    return preferred_zone if preferred_zone in ZONE_SEAT_CAPACITIES else "strategy", 0


def bootstrap_core_employees(conn: sqlite3.Connection) -> None:
    """Seed missing factory boot-core roles (阿秘, 阿招, 阿台, 阿设) idempotently."""
    init_hr_schema(conn)
    cogmem_gherkin.init_cogmem_schema(conn)
    existing_rows = conn.execute("SELECT alias, template_key FROM digital_employees").fetchall()
    existing_aliases = {str(r["alias"]) for r in existing_rows}
    existing_keys = {str(r["template_key"]) for r in existing_rows if r["template_key"]}
    is_fresh_boot = len(existing_rows) == 0
    if not is_fresh_boot:
        # Preserve already initialized personalized studios; new preset roles stay available on-demand in Talent Market.
        return

    catalog = load_market_catalog()
    for tpl in catalog:
        if not tpl.get("boot_core"):
            continue
        tkey = str(tpl.get("template_key") or "")
        alias = str(tpl.get("alias") or "")
        if alias in existing_aliases or (tkey and tkey in existing_keys):
            continue
        _install_employee_from_template(conn, tpl, post_welcome=False)
    conn.commit()


def _install_employee_from_template(
    conn: sqlite3.Connection,
    tpl: dict[str, Any],
    *,
    post_welcome: bool = True,
    actor_username: str = "admin",
) -> dict[str, Any]:
    alias = str(tpl.get("alias") or "").strip()
    if not alias:
        return {"ok": False, "error": "模板缺少花名 alias"}
    existing = conn.execute("SELECT * FROM digital_employees WHERE alias = ?", (alias,)).fetchone()
    if existing:
        if str(existing["status"]) == "active":
            return {"ok": False, "error": f"「{alias}」已在岗，无需重复入职", "employee": _emp_public(conn, existing)}
        # Reactivate archived employee
        zone = str(tpl.get("seat_zone") or existing["seat_zone"] or "strategy")
        alloc_zone, alloc_idx = allocate_seat_slot(conn, zone)
        conn.execute(
            "UPDATE digital_employees SET status = 'active', seat_zone = ?, seat_slot_index = ?, updated_at = ? WHERE id = ?",
            (alloc_zone, alloc_idx, now_str(), existing["id"]),
        )
        conn.commit()
        emp = _emp_public(conn, conn.execute("SELECT * FROM digital_employees WHERE id = ?", (existing["id"],)).fetchone())
        from core import org_capabilities
        org_capabilities.sync_employee_default_skills(conn, emp)
        if post_welcome:
            _emit_onboarding_welcome(conn, emp, actor_username=actor_username)
        return {"ok": True, "reactivated": True, "employee": emp}

    dept_name = str(tpl.get("department") or "综合运营部").strip()
    pref_zone = str(tpl.get("seat_zone") or "strategy").strip()
    if pref_zone not in ZONE_SEAT_CAPACITIES:
        pref_zone = "strategy"
    dept_id = _ensure_department(conn, dept_name, zone_code=pref_zone)
    alloc_zone, alloc_idx = allocate_seat_slot(conn, pref_zone)

    aid = "emp_" + secrets.token_hex(5)
    ts = now_str()
    genes = tpl.get("avatar_genes") if isinstance(tpl.get("avatar_genes"), dict) else {}
    if not genes:
        cnt = int(conn.execute("SELECT COUNT(*) FROM digital_employees").fetchone()[0])
        genes = dict(EXTRA_AVATAR_GENES[cnt % len(EXTRA_AVATAR_GENES)])
        genes.setdefault("skin", "#FCE0C8")

    conn.execute(
        """
        INSERT INTO digital_employees
            (id, alias, real_name, title, department_id, reports_to, badge_icon, tagline, soul_anchor,
             duties, red_lines, route_keywords_json, avatar_genes_json, seat_zone, seat_slot_index,
             template_key, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        (
            aid,
            alias,
            str(tpl.get("real_name") or alias),
            str(tpl.get("title") or "专职数字员工"),
            dept_id,
            str(tpl.get("reports_to") or "admin"),
            str(tpl.get("badge_icon") or "🤖"),
            str(tpl.get("tagline") or ""),
            str(tpl.get("soul_anchor") or ""),
            str(tpl.get("duties") or ""),
            str(tpl.get("red_lines") or "重大对外发布与资金审批需经主理人拍板确认"),
            json.dumps(tpl.get("route_keywords") or [], ensure_ascii=False),
            json.dumps(genes, ensure_ascii=False),
            alloc_zone,
            alloc_idx,
            str(tpl.get("template_key") or ""),
            ts,
            ts,
        ),
    )

    for mem in (tpl.get("memories") or []):
        if not isinstance(mem, dict):
            continue
        cogmem_gherkin.upsert_memory(
            conn,
            agent_id=aid,
            title=str(mem.get("title") or "岗位核心准则"),
            content=str(mem.get("gherkin") or mem.get("content") or ""),
            tier=str(mem.get("tier") or "principle"),
            origin="prototype_seed",
            concepts=mem.get("concepts") or [],
            force_direct=True,
        )
    conn.commit()

    row = conn.execute("SELECT * FROM digital_employees WHERE id = ?", (aid,)).fetchone()
    emp = _emp_public(conn, row)
    from core import org_capabilities
    org_capabilities.sync_employee_default_skills(conn, emp)
    if post_welcome:
        _emit_onboarding_welcome(conn, emp, actor_username=actor_username)
    return {"ok": True, "employee": emp}


def _emit_onboarding_welcome(conn: sqlite3.Connection, emp: dict[str, Any], actor_username: str = "admin") -> None:
    """Write an onboarding arrival greeting into DM & all-team room with mandatory badge header."""
    # Ensure im tables exist without circular import
    from core import im_collab

    im_collab.init_im_schema(conn)
    badge_line = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {emp['memory_count']} 条记忆]"
    duty_short = str(emp.get("duties") or "").strip()[:110]
    text = (
        f"{badge_line}\n"
        f"你好！我是{emp['alias']}（{emp['real_name']}），今天起在「{emp['department_name']}」担任{emp['title']}。\n"
        f"后面主要帮你负责{duty_short}{'...' if len(str(emp.get('duties') or '')) > 110 else ''}，有什么事直接在群里喊我或私聊交代就行。"
    )
    dm_id = im_collab.ensure_dm_room(conn, actor_username, emp["id"], f"{emp['alias']} · {emp['title']}")
    im_collab.append_message(
        conn,
        room_id=dm_id,
        sender_type="agent",
        sender_id=emp["id"],
        sender_name=f"{emp['alias']} · {emp['title']}",
        sender_badge=emp["badge_icon"],
        content=text,
        created_by=actor_username,
    )
    im_collab.append_message(
        conn,
        room_id="grp:all-team",
        sender_type="agent",
        sender_id=emp["id"],
        sender_name=f"{emp['alias']} · {emp['title']}",
        sender_badge=emp["badge_icon"],
        content=f"{badge_line}\n大家好，我是新入职的{emp['alias']}，负责{emp['title']}，随时可以在群里 @{emp['alias']} 协同。",
        created_by="system",
    )


def list_departments(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_hr_schema(conn)
    rows = conn.execute("SELECT * FROM org_departments ORDER BY sort_order ASC, created_at ASC").fetchall()
    return [dict(r) for r in rows]


def list_employees(conn: sqlite3.Connection, include_archived: bool = False) -> list[dict[str, Any]]:
    init_hr_schema(conn)
    sql = "SELECT * FROM digital_employees"
    if not include_archived:
        sql += " WHERE status = 'active'"
    sql += " ORDER BY created_at ASC"
    rows = conn.execute(sql).fetchall()
    return [_emp_public(conn, r) for r in rows]


def get_employee(conn: sqlite3.Connection, identifier: str) -> dict[str, Any] | None:
    init_hr_schema(conn)
    q = str(identifier or "").strip()
    if not q:
        return None
    row = conn.execute(
        "SELECT * FROM digital_employees WHERE id = ? OR alias = ? OR template_key = ?",
        (q, q, q),
    ).fetchone()
    if not row:
        row = conn.execute(
            "SELECT * FROM digital_employees WHERE status = 'active' AND (alias LIKE ? OR title LIKE ? OR real_name LIKE ?) LIMIT 1",
            (f"%{q}%", f"%{q}%", f"%{q}%"),
        ).fetchone()
    return _emp_public(conn, row) if row else None


def list_market_templates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_hr_schema(conn)
    catalog = load_market_catalog()
    active_rows = conn.execute(
        "SELECT alias, template_key FROM digital_employees WHERE status = 'active'"
    ).fetchall()
    active_aliases = {str(r["alias"]) for r in active_rows}
    active_keys = {str(r["template_key"]) for r in active_rows if r["template_key"]}

    out: list[dict[str, Any]] = []
    for tpl in catalog:
        tkey = str(tpl.get("template_key") or "")
        alias = str(tpl.get("alias") or "")
        cat = str(tpl.get("category") or "其他协作")
        zinfo = FUNCTIONAL_ZONES.get(cat, {"order": 9, "icon": "✨", "desc": "按业务需求随时一键扩编"})
        item = dict(tpl)
        item["onboarded"] = (tkey in active_keys) or (alias in active_aliases)
        mems = tpl.get("memories") or []
        item["memory_seed_count"] = len(mems)
        item["zone_order"] = zinfo["order"]
        item["zone_icon"] = zinfo["icon"]
        item["zone_desc"] = zinfo["desc"]
        item["plain_memories"] = [
            {
                "title": str(m.get("title") or "工作规范"),
                "tier_label": cogmem_gherkin.TIER_LABELS.get(str(m.get("tier") or "procedure"), "办事方法"),
                **cogmem_gherkin.gherkin_to_plain_card(str(m.get("gherkin") or m.get("content") or ""), str(m.get("title") or "")),
            }
            for m in mems
            if isinstance(m, dict)
        ]
        out.append(item)
    out.sort(key=lambda x: (int(x.get("zone_order", 9)), 0 if x.get("boot_core") else 1))
    return out


def onboard_from_market(conn: sqlite3.Connection, template_key: str, actor_username: str = "admin") -> dict[str, Any]:
    init_hr_schema(conn)
    catalog = load_market_catalog()
    tpl = next((x for x in catalog if str(x.get("template_key") or "") == template_key or str(x.get("alias") or "") == template_key), None)
    if not tpl:
        return {"ok": False, "error": f"人才市场中未找到模板: {template_key}"}
    return _install_employee_from_template(conn, tpl, post_welcome=True, actor_username=actor_username)


def _pick_unique_alias(prompt_text: str, existing_aliases: set[str]) -> tuple[str, str, str, str, str, str]:
    """Deterministically infer alias, real_name, title, dept, zone, icon from a single Chinese prompt."""
    t = str(prompt_text or "")
    presets = [
        (("客服", "售后", "退换", "快递", "物流", "发货", "回复买家"), "阿客", "林客", "售后与客服专员", "卖货成交与算账部", "growth", "💬"),
        (("法务", "合同", "协议", "专利", "商标", "版权", "条款"), "阿法", "周法", "合同与知识产权顾问", "综合事务部", "strategy", "⚖️"),
        (("英文", "翻译", "外贸", "出海", "amazon", "跨境", "英语"), "阿译", "沈译", "跨境与英文沟通专员", "内容与增长部", "growth", "🌐"),
        (("采购", "供应链", "工厂", "打样", "供应商", "询价"), "阿采", "陈采", "供应链与采购专员", "造物与研发部", "maker", "📦"),
        (("数据", "表格", "excel", "复盘", "分析", "统计"), "阿数", "吴数", "经营数据分析师", "策略经营部", "strategy", "📈"),
        (("测试", "质检", "qa", "bug", "排查"), "阿测", "赵测", "质量测试与验收专员", "造物与研发部", "maker", "🧪"),
        (("视频", "直播", "带货", "口播"), "阿播", "顾播", "直播与口播助教", "内容与增长部", "growth", "🎥"),
    ]
    chosen = ("阿助", "许助", "定制业务专员", "业务扩展部", "strategy", "✨")
    for kws, al, rn, ttl, dept, zn, ico in presets:
        if any(k in t.lower() for k in kws):
            chosen = (al, rn, ttl, dept, zn, ico)
            break

    alias, real_name, title, dept, zone, icon = chosen
    # Check if user explicitly named an alias like "叫阿X"
    import re as _re
    m = _re.search(r"(?:叫|花名|名为|称呼为?)?\s*(阿[\u4e00-\u9fff])", t)
    if m:
        alias = m.group(1)
        real_name = "林" + alias[1]

    if alias in existing_aliases:
        for ch in "助专帮星翼帆航睿远":
            cand = "阿" + ch
            if cand not in existing_aliases:
                alias = cand
                real_name = real_name[0] + ch
                break
    return alias, real_name, title, dept, zone, icon


def chat_generate_employee_draft(prompt_text: str, existing_aliases: set[str] | None = None) -> dict[str, Any]:
    """Convert one natural-language sentence into a structured employee draft (LLM if configured + offline fallback)."""
    p = str(prompt_text or "").strip()
    existing = existing_aliases or set()
    alias, real_name, title, dept, zone, icon = _pick_unique_alias(p, existing)
    clean_desc = p[:120] if p else "协助主理人处理日常专项事务并按要求输出清晰结果。"
    draft = {
        "alias": alias,
        "real_name": real_name,
        "title": title,
        "department": dept,
        "seat_zone": zone,
        "badge_icon": icon,
        "goal": clean_desc,
        "deliverables": f"按主理人一句话要求输出的「{title}」结果与可执行清单",
        "red_lines": "涉及对外正式承诺、发消息、花钱报价或删除重要数据前必须先让主理人确认。",
        "route_keywords": [alias, title[:4], p[:6].strip("，。！？ ")],
        "soul_anchor": f"先听清主理人的核心需求再动手，围绕「{clean_desc[:40]}」用大白话直接给能用结果。",
    }

    if p and llm_gateway.is_llm_ready(slot="primary"):
        sys_msg = (
            "你是阿招（人事主管）。主理人只会用一句大白话描述想招的数字员工，请你补全岗位档案并返回纯 JSON（不要多余解释）：\n"
            f"已有花名避重：{sorted(list(existing))}\n"
            'JSON格式：{"alias":"阿X(两个字不重名)","real_name":"两字姓名","title":"岗位名称(10字内)","department":"所属部门",'
            '"seat_zone":"strategy|maker|growth三选一","badge_icon":"1个emoji","goal":"清晰工作职责(60字内)",'
            '"deliverables":"主要产出的东西","red_lines":"必须由主理人拍板的一句红线","route_keywords":["关键词1","关键词2","关键词3","关键词4"],'
            '"soul_anchor":"一句话做事风格"}'
        )
        res = llm_gateway.chat_completion(
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": p}],
            slot="primary",
            temperature=0.35,
            max_tokens=700,
            timeout=25,
        )
        if res.get("ok"):
            parsed = cogmem_gherkin._extract_json_obj(str(res.get("content") or ""))
            if isinstance(parsed, dict) and parsed.get("alias") and parsed.get("title"):
                cand_alias = str(parsed["alias"]).strip()[:8]
                if cand_alias not in existing:
                    draft["alias"] = cand_alias
                for k in ("real_name", "title", "department", "badge_icon", "goal", "deliverables", "red_lines", "soul_anchor"):
                    if parsed.get(k):
                        draft[k] = str(parsed[k]).strip()
                if parsed.get("seat_zone") in ZONE_SEAT_CAPACITIES:
                    draft["seat_zone"] = parsed["seat_zone"]
                if isinstance(parsed.get("route_keywords"), list):
                    draft["route_keywords"] = [str(x).strip() for x in parsed["route_keywords"] if str(x).strip()][:8]
    return draft


def onboard_batch_from_market(
    conn: sqlite3.Connection,
    template_keys: list[str],
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Batch-onboard multiple selected market templates idempotently."""
    init_hr_schema(conn)
    onboarded: list[dict[str, Any]] = []
    skipped: list[str] = []
    for raw_key in (template_keys or []):
        tkey = str(raw_key or "").strip()
        if not tkey:
            continue
        res = onboard_from_market(conn, tkey, actor_username=actor_username)
        if res.get("ok") and res.get("employee"):
            onboarded.append(res["employee"])
        else:
            skipped.append(tkey)
    return {"ok": True, "onboarded": onboarded, "skipped": skipped, "count": len(onboarded)}


def polish_custom_jd_via_llm(payload: dict[str, Any]) -> dict[str, Any]:
    """Optional LLM polish for custom employee recruiting — runs safely outside DB_LOCK."""
    alias = str(payload.get("alias") or "").strip()[:16]
    title = str(payload.get("title") or "").strip()[:40]
    department = str(payload.get("department") or "业务扩展部").strip()[:32]
    goal = str(payload.get("goal") or payload.get("duties") or "").strip()
    deliverables = str(payload.get("deliverables") or "").strip()
    red_lines = str(payload.get("red_lines") or "涉及对外承诺、资金及不可逆操作前必须交主理人拍板确认").strip()
    if not alias or not title or not llm_gateway.is_llm_ready(slot="primary"):
        return {}

    polish_prompt = (
        f"你是组织人力总监阿招。请根据以下用人需求，输出 JSON 完善新员工档案：\n"
        f"花名：{alias}，岗位：{title}，部门：{department}，目标：{goal}，交付物：{deliverables}，红线：{red_lines}\n"
        '严格输出 JSON：{"soul_anchor":"一句话职业灵魂锚点","duties":"清晰职责(80字内)","keywords":["关键词1","关键词2","关键词3"],'
        '"memories":[{"tier":"principle","title":"核心原则","feature":"Feature名","given":"前置","when":"触发","then":"原则要求"},'
        '{"tier":"procedure","title":"标准做法","feature":"Feature名","given":"前置","when":"触发","then":"执行步骤"}]}'
    )
    res = llm_gateway.chat_completion(
        [{"role": "user", "content": polish_prompt}],
        slot="primary",
        temperature=0.4,
        max_tokens=900,
        timeout=25,
    )
    if not res.get("ok"):
        return {}
    parsed = cogmem_gherkin._extract_json_obj(str(res.get("content") or ""))
    return parsed if isinstance(parsed, dict) else {}


def recruit_custom_employee(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    *,
    actor_username: str = "admin",
    use_llm_polish: bool = True,
    polished_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    init_hr_schema(conn)
    alias = str(payload.get("alias") or "").strip()[:16]
    title = str(payload.get("title") or "").strip()[:40]
    if not alias or not title:
        return {"ok": False, "error": "请填写员工花名（如：阿法）与岗位名称"}

    real_name = str(payload.get("real_name") or "").strip()[:16] or alias
    department = str(payload.get("department") or "业务扩展部").strip()[:32]
    goal = str(payload.get("goal") or payload.get("duties") or "").strip()
    deliverables = str(payload.get("deliverables") or "").strip()
    red_lines = str(payload.get("red_lines") or "涉及对外承诺、资金及不可逆操作前必须交主理人拍板确认").strip()
    zone = str(payload.get("seat_zone") or "strategy").strip()
    if zone not in ZONE_SEAT_CAPACITIES:
        zone = "strategy"
    badge_icon = str(payload.get("badge_icon") or "✨").strip()[:4] or "✨"
    keywords = payload.get("route_keywords") or []
    if isinstance(keywords, str):
        keywords = [x.strip() for x in keywords.replace("，", ",").split(",") if x.strip()]

    duties = goal
    if deliverables:
        duties = f"{goal}\n核心交付物：{deliverables}".strip()
    soul_anchor = str(payload.get("soul_anchor") or "").strip() or (
        f"以「{title}」专业视角先核对事实边界与交付标准，再输出可落地的结构化结果；遇红线必停下请示。"
    )

    seed_memories: list[dict[str, Any]] = []
    parsed = polished_data if isinstance(polished_data, dict) else ({} if not use_llm_polish else polish_custom_jd_via_llm(payload))
    if parsed:
        if parsed.get("soul_anchor"):
            soul_anchor = str(parsed["soul_anchor"]).strip()
        if parsed.get("duties"):
            duties = str(parsed["duties"]).strip()
        if isinstance(parsed.get("keywords"), list) and not keywords:
            keywords = [str(k).strip() for k in parsed["keywords"] if str(k).strip()][:8]
        for m in (parsed.get("memories") or [])[:3]:
            if isinstance(m, dict):
                gtxt = cogmem_gherkin.ensure_gherkin_format(
                    str(m.get("title") or title),
                    {
                        "feature": m.get("feature") or m.get("title") or title,
                        "scenarios": [
                            {
                                "name": m.get("title") or "核心执行",
                                "given": m.get("given") or f"已激活「{title}」身份",
                                "when": m.get("when") or "收到对口业务任务",
                                "then": m.get("then") or duties[:80],
                            }
                        ],
                    },
                    tier=str(m.get("tier") or "principle"),
                )
                seed_memories.append({"tier": m.get("tier") or "principle", "title": m.get("title") or title, "gherkin": gtxt})

    if not seed_memories:
        seed_memories = [
            {
                "tier": "principle",
                "title": f"{alias}的岗位红线与职业锚点",
                "gherkin": cogmem_gherkin.ensure_gherkin_format(
                    f"{alias}的岗位红线与职业锚点",
                    f"{soul_anchor}。红线：{red_lines}",
                    tier="principle",
                ),
            },
            {
                "tier": "procedure",
                "title": f"{title}标准交付闭环",
                "gherkin": cogmem_gherkin.ensure_gherkin_format(
                    f"{title}标准交付闭环",
                    f"先核对已知输入与缺口。再按「{duties or title}」输出清晰结论并标明待确认项",
                    tier="procedure",
                ),
            },
        ]

    if not keywords:
        keywords = [alias, title[:6], department[:4]]

    tpl = {
        "template_key": f"custom_{secrets.token_hex(4)}",
        "alias": alias,
        "real_name": real_name,
        "title": title,
        "department": department,
        "badge_icon": badge_icon,
        "tagline": str(payload.get("tagline") or title),
        "seat_zone": zone,
        "soul_anchor": soul_anchor,
        "duties": duties or f"负责{title}相关任务执行与交付。",
        "red_lines": red_lines,
        "route_keywords": keywords,
        "memories": seed_memories,
    }
    return _install_employee_from_template(conn, tpl, post_welcome=True, actor_username=actor_username)


def _pick_unique_alias(prompt_text: str, existing_aliases: set[str]) -> tuple[str, str, str, str, str, str]:
    """Deterministically infer alias, real_name, title, dept, zone, icon from a single Chinese prompt."""
    t = str(prompt_text or "")
    presets = [
        (("客服", "售后", "退换", "快递", "物流", "发货", "回复买家"), "阿客", "林客", "售后与客服专员", "卖货成交与算账部", "growth", "💬"),
        (("法务", "合同", "协议", "专利", "商标", "版权", "条款"), "阿法", "周法", "合同与知识产权顾问", "综合事务部", "strategy", "⚖️"),
        (("英文", "翻译", "外贸", "出海", "amazon", "跨境", "英语"), "阿译", "沈译", "跨境与英文沟通专员", "内容与增长部", "growth", "🌐"),
        (("采购", "供应链", "工厂", "打样", "供应商", "询价"), "阿采", "陈采", "供应链与采购专员", "造物与研发部", "maker", "📦"),
        (("数据", "表格", "excel", "复盘", "分析", "统计"), "阿数", "吴数", "经营数据分析师", "策略经营部", "strategy", "📈"),
        (("测试", "质检", "qa", "bug", "排查"), "阿测", "赵测", "质量测试与验收专员", "造物与研发部", "maker", "🧪"),
        (("视频", "直播", "带货", "口播"), "阿播", "顾播", "直播与口播助教", "内容与增长部", "growth", "🎥"),
    ]
    chosen = ("阿助", "许助", "定制业务专员", "业务扩展部", "strategy", "✨")
    for kws, al, rn, ttl, dept, zn, ico in presets:
        if any(k in t.lower() for k in kws):
            chosen = (al, rn, ttl, dept, zn, ico)
            break

    alias, real_name, title, dept, zone, icon = chosen
    # Check if user explicitly named an alias like "叫阿X"
    import re as _re
    m = _re.search(r"(?:叫|花名|名为|称呼为?)?\s*(阿[\u4e00-\u9fff])", t)
    if m:
        alias = m.group(1)
        real_name = "林" + alias[1]

    if alias in existing_aliases:
        for ch in "助专帮星翼帆航睿远":
            cand = "阿" + ch
            if cand not in existing_aliases:
                alias = cand
                real_name = real_name[0] + ch
                break
    return alias, real_name, title, dept, zone, icon


def chat_generate_employee_draft(prompt_text: str, existing_aliases: set[str] | None = None) -> dict[str, Any]:
    """Convert one natural-language sentence into a structured employee draft (LLM if configured + offline fallback)."""
    p = str(prompt_text or "").strip()
    existing = existing_aliases or set()
    alias, real_name, title, dept, zone, icon = _pick_unique_alias(p, existing)
    clean_desc = p[:120] if p else "协助主理人处理日常专项事务并按要求输出清晰结果。"
    draft = {
        "alias": alias,
        "real_name": real_name,
        "title": title,
        "department": dept,
        "seat_zone": zone,
        "badge_icon": icon,
        "goal": clean_desc,
        "deliverables": f"按主理人一句话要求输出的「{title}」结果与可执行清单",
        "red_lines": "涉及对外正式承诺、发消息、花钱报价或删除重要数据前必须先让主理人确认。",
        "route_keywords": [alias, title[:4], p[:6].strip("，。！？ ")],
        "soul_anchor": f"先听清主理人的核心需求再动手，围绕「{clean_desc[:40]}」用大白话直接给能用结果。",
    }

    if p and llm_gateway.is_llm_ready(slot="primary"):
        sys_msg = (
            "你是阿招（人事主管）。主理人只会用一句大白话描述想招的数字员工，请你补全岗位档案并返回纯 JSON（不要多余解释）：\n"
            f"已有花名避重：{sorted(list(existing))}\n"
            'JSON格式：{"alias":"阿X(两个字不重名)","real_name":"两字姓名","title":"岗位名称(10字内)","department":"所属部门",'
            '"seat_zone":"strategy|maker|growth三选一","badge_icon":"1个emoji","goal":"清晰工作职责(60字内)",'
            '"deliverables":"主要产出的东西","red_lines":"必须由主理人拍板的一句红线","route_keywords":["关键词1","关键词2","关键词3","关键词4"],'
            '"soul_anchor":"一句话做事风格"}'
        )
        res = llm_gateway.chat_completion(
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": p}],
            slot="primary",
            temperature=0.35,
            max_tokens=700,
            timeout=25,
        )
        if res.get("ok"):
            parsed = cogmem_gherkin._extract_json_obj(str(res.get("content") or ""))
            if isinstance(parsed, dict) and parsed.get("alias") and parsed.get("title"):
                cand_alias = str(parsed["alias"]).strip()[:8]
                if cand_alias not in existing:
                    draft["alias"] = cand_alias
                for k in ("real_name", "title", "department", "badge_icon", "goal", "deliverables", "red_lines", "soul_anchor"):
                    if parsed.get(k):
                        draft[k] = str(parsed[k]).strip()
                if parsed.get("seat_zone") in ZONE_SEAT_CAPACITIES:
                    draft["seat_zone"] = parsed["seat_zone"]
                if isinstance(parsed.get("route_keywords"), list):
                    draft["route_keywords"] = [str(x).strip() for x in parsed["route_keywords"] if str(x).strip()][:8]
    return draft


ROLE_TEMPLATE_KEYS: dict[str, str] = {
    "secretary": "core_ami",
    "hr": "core_azhao",
    "architect": "core_atai",
    "designer": "core_ashe",
}
TEMPLATE_ROLE_KEYS: dict[str, str] = {v: k for k, v in ROLE_TEMPLATE_KEYS.items()}


def role_of(emp: dict[str, Any] | sqlite3.Row | None) -> str:
    """Return canonical system role_key (secretary/hr/architect/designer) or empty string."""
    if not emp:
        return ""
    if isinstance(emp, sqlite3.Row):
        tkey = str(emp["template_key"] or "").strip()
        rk = ""
    else:
        tkey = str(emp.get("template_key") or "").strip()
        rk = str(emp.get("role_key") or "").strip()
    if tkey in TEMPLATE_ROLE_KEYS:
        return TEMPLATE_ROLE_KEYS[tkey]
    return rk


def get_employee_by_role(
    conn: sqlite3.Connection,
    role: str,
    *,
    fallback_any: bool = True,
) -> dict[str, Any] | None:
    """Resolve an active digital employee by semantic role_key instead of hardcoded nickname."""
    init_hr_schema(conn)
    r = str(role or "").strip()
    tkey = ROLE_TEMPLATE_KEYS.get(r)
    if tkey:
        row = conn.execute(
            "SELECT * FROM digital_employees WHERE template_key = ? AND status = 'active' LIMIT 1",
            (tkey,),
        ).fetchone()
        if row:
            return _emp_public(conn, row)
    if not fallback_any:
        return None
    if r != "secretary":
        sec = conn.execute(
            "SELECT * FROM digital_employees WHERE template_key = ? AND status = 'active' LIMIT 1",
            (ROLE_TEMPLATE_KEYS["secretary"],),
        ).fetchone()
        if sec:
            return _emp_public(conn, sec)
    any_row = conn.execute(
        "SELECT * FROM digital_employees WHERE status = 'active' ORDER BY created_at ASC LIMIT 1"
    ).fetchone()
    return _emp_public(conn, any_row) if any_row else None


def _sync_alias_references(conn: sqlite3.Connection, agent_id: str, old_alias: str, new_alias: str, new_title: str) -> None:
    """Propagate alias/title updates to workflows, DM room titles, and work items."""
    if new_alias and old_alias and new_alias != old_alias:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='org_workflows'").fetchone():
            for wrow in conn.execute("SELECT id, steps_json FROM org_workflows").fetchall():
                try:
                    steps = json.loads(wrow["steps_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(steps, list):
                    continue
                changed = False
                for st in steps:
                    if isinstance(st, dict):
                        if str(st.get("actor_alias") or "") == old_alias:
                            st["actor_alias"] = new_alias
                            changed = True
                        if str(st.get("owner_name") or "") == old_alias:
                            st["owner_name"] = new_alias
                            changed = True
                if changed:
                    conn.execute(
                        "UPDATE org_workflows SET steps_json = ? WHERE id = ?",
                        (json.dumps(steps, ensure_ascii=False), wrow["id"]),
                    )
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_items'").fetchone():
            conn.execute(
                "UPDATE work_items SET owner_alias = ? WHERE owner_agent_id = ?",
                (new_alias, agent_id),
            )
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='im_rooms'").fetchone():
        dm_title = f"{new_alias} · {new_title}"
        for rrow in conn.execute("SELECT id, members_json FROM im_rooms WHERE kind = 'dm'").fetchall():
            try:
                members = json.loads(rrow["members_json"] or "[]")
            except Exception:
                members = []
            if agent_id in members or str(rrow["id"]).endswith(f":{agent_id}"):
                conn.execute("UPDATE im_rooms SET title = ? WHERE id = ?", (dm_title, rrow["id"]))


def update_employee(conn: sqlite3.Connection, agent_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_hr_schema(conn)
    row = conn.execute("SELECT * FROM digital_employees WHERE id = ?", (agent_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "数字员工不存在"}
    old_alias = str(row["alias"] or "").strip()
    new_alias = str(payload.get("alias") if "alias" in payload else old_alias).strip()
    if not (1 <= len(new_alias) <= 12):
        return {"ok": False, "error": "昵称长度需在 1 到 12 个字之间"}
    if new_alias != old_alias:
        dup = conn.execute(
            "SELECT id FROM digital_employees WHERE alias = ? AND id != ?",
            (new_alias, agent_id),
        ).fetchone()
        if dup:
            return {"ok": False, "error": f"「{new_alias}」已被其他同事占用"}
    title = str(payload.get("title") if "title" in payload else row["title"]).strip()
    duties = str(payload.get("duties") if "duties" in payload else row["duties"]).strip()
    soul_anchor = str(payload.get("soul_anchor") if "soul_anchor" in payload else row["soul_anchor"]).strip()
    red_lines = str(payload.get("red_lines") if "red_lines" in payload else row["red_lines"]).strip()
    tagline = str(payload.get("tagline") if "tagline" in payload else row["tagline"]).strip()
    kws = payload.get("route_keywords")
    if kws is not None:
        if isinstance(kws, str):
            kws_list = [x.strip() for x in kws.replace("，", ",").split(",") if x.strip()]
        else:
            kws_list = [str(x).strip() for x in kws if str(x).strip()]
        kws_json = json.dumps(kws_list, ensure_ascii=False)
    else:
        kws_json = str(row["route_keywords_json"])

    conn.execute(
        """
        UPDATE digital_employees
        SET alias = ?, title = ?, duties = ?, soul_anchor = ?, red_lines = ?, tagline = ?, route_keywords_json = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_alias, title, duties, soul_anchor, red_lines, tagline, kws_json, now_str(), agent_id),
    )
    if new_alias != old_alias or title != str(row["title"] or "").strip():
        _sync_alias_references(conn, agent_id, old_alias, new_alias, title)
    conn.commit()
    return {"ok": True, "employee": _emp_public(conn, conn.execute("SELECT * FROM digital_employees WHERE id = ?", (agent_id,)).fetchone())}


def archive_employee(conn: sqlite3.Connection, agent_id: str) -> dict[str, Any]:
    init_hr_schema(conn)
    row = conn.execute("SELECT * FROM digital_employees WHERE id = ?", (agent_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "数字员工不存在"}
    if role_of(row) in ("secretary", "hr"):
        return {"ok": False, "error": "「总控秘书」与「组织人事」为核心底座中枢，不可卸岗停用"}
    conn.execute("UPDATE digital_employees SET status = 'archived', seat_slot_index = -1, updated_at = ? WHERE id = ?", (now_str(), agent_id))
    conn.commit()
    return {"ok": True, "alias": str(row["alias"])}


def export_employee_as_template(conn: sqlite3.Connection, agent_id: str) -> dict[str, Any] | None:
    emp = get_employee(conn, agent_id)
    if not emp:
        return None
    mems = cogmem_gherkin.list_memories(conn, emp["id"], include_inactive=False)
    return {
        "schema_version": "agent-office-template-v1",
        "template_key": emp.get("template_key") or f"shared_{emp['alias']}",
        "category": "导入模板",
        "alias": emp["alias"],
        "real_name": emp["real_name"],
        "title": emp["title"],
        "department": emp["department_name"],
        "badge_icon": emp["badge_icon"],
        "tagline": emp["tagline"],
        "seat_zone": emp["seat_zone"],
        "soul_anchor": emp["soul_anchor"],
        "duties": emp["duties"],
        "red_lines": emp["red_lines"],
        "route_keywords": emp["route_keywords"],
        "avatar_genes": emp["avatar_genes"],
        "memories": [
            {
                "tier": m["tier"],
                "title": m["title"],
                "gherkin": m["gherkin_text"],
                "concepts": m["concepts"],
            }
            for m in mems[:12]
        ],
    }


def import_market_template(conn: sqlite3.Connection, tpl_data: dict[str, Any], actor_username: str = "admin") -> dict[str, Any]:
    if not isinstance(tpl_data, dict) or not tpl_data.get("alias"):
        return {"ok": False, "error": "无效的岗位模板 JSON（缺少 alias）"}
    return _install_employee_from_template(conn, tpl_data, post_welcome=True, actor_username=actor_username)


def route_task(conn: sqlite3.Connection, task_text: str) -> dict[str, Any]:
    """Match the best active specialist employee for a natural language task."""
    init_hr_schema(conn)
    employees = list_employees(conn, include_archived=False)
    text = str(task_text or "").lower()
    best_emp = None
    best_score = 0
    matched_kws: list[str] = []

    for emp in employees:
        score = 0
        hits = []
        if emp["alias"].lower() in text:
            score += 10
            hits.append(emp["alias"])
        for kw in emp.get("route_keywords") or []:
            k = str(kw).strip().lower()
            if k and k in text:
                score += 3 if len(k) >= 3 else 2
                hits.append(str(kw))
        # Slight penalty for fallback secretary so specialists win ties
        if role_of(emp) == "secretary" and score > 0:
            score = max(1, score - 1)
        if score > best_score:
            best_score = score
            best_emp = emp
            matched_kws = hits

    if not best_emp:
        best_emp = next((e for e in employees if role_of(e) == "secretary"), employees[0] if employees else None)
    return {
        "employee": best_emp,
        "score": best_score,
        "matched_keywords": matched_kws,
        "fallback_to_secretary": best_score == 0,
    }


def route_best_specialist(
    conn: sqlite3.Connection,
    task_text: str,
    *,
    allow_auto_onboard: bool = False,
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Match the best specialist across active staff, optionally auto-onboarding from the market if unhired."""
    res = route_task(conn, task_text)
    if not allow_auto_onboard:
        return res

    cur_emp = res.get("employee")
    cur_score = int(res.get("score") or 0)
    if cur_emp and role_of(cur_emp) != "secretary" and cur_score >= 2:
        return res

    text = str(task_text or "").lower()
    active_aliases = {e["alias"] for e in list_employees(conn, include_archived=False)}
    best_tpl = None
    best_tpl_score = 0
    best_tpl_hits: list[str] = []
    for tpl in load_market_catalog():
        if tpl["alias"] in active_aliases:
            continue
        sc = 0
        hits: list[str] = []
        if tpl["alias"].lower() in text:
            sc += 10
            hits.append(tpl["alias"])
        for kw in tpl.get("route_keywords") or []:
            k = str(kw).strip().lower()
            if k and k in text:
                sc += 3 if len(k) >= 3 else 2
                hits.append(str(kw))
        if sc > best_tpl_score:
            best_tpl_score = sc
            best_tpl = tpl
            best_tpl_hits = hits

    if best_tpl and best_tpl_score > cur_score and best_tpl_score >= 2:
        ob = onboard_from_market(conn, best_tpl["template_key"], actor_username=actor_username)
        if ob.get("ok") and ob.get("employee"):
            return {
                "employee": ob["employee"],
                "score": best_tpl_score,
                "matched_keywords": best_tpl_hits,
                "fallback_to_secretary": False,
                "auto_onboarded": True,
            }
    return res


def _emp_public(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    dept = conn.execute("SELECT name FROM org_departments WHERE id = ?", (d["department_id"],)).fetchone()
    mem_cnt_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM cog_memories WHERE agent_id = ? AND active = 1 AND trust_state = 'trusted'",
        (d["id"],),
    ).fetchone()
    enc_cnt_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM cog_encounters WHERE agent_id = ? AND consumed_by_id = ''",
        (d["id"],),
    ).fetchone()
    try:
        kws = json.loads(d.pop("route_keywords_json", "[]") or "[]")
    except Exception:
        kws = []
    try:
        genes = json.loads(d.pop("avatar_genes_json", "{}") or "{}")
    except Exception:
        genes = {}
    d["department_name"] = str(dept["name"]) if dept else "综合部"
    d["role_key"] = role_of(row)
    d["route_keywords"] = kws if isinstance(kws, list) else []
    d["avatar_genes"] = genes if isinstance(genes, dict) else {}
    d["memory_count"] = int(mem_cnt_row["cnt"]) if mem_cnt_row else 0
    d["pending_encounter_count"] = int(enc_cnt_row["cnt"]) if enc_cnt_row else 0
    return d
