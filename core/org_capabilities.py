"""Organization Capabilities: Prebuilt Department Suites, Employee Skills & Formed Workflows."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
from typing import Any

from core.db import BASE_DIR, DB_LOCK, get_db, get_setting, now_str, set_setting
from core import cogmem_gherkin, llm_gateway

SUITES_PATH = os.path.join(BASE_DIR, "presets", "department_suites.json")

PRIMARY_MODULE_SUITE: dict[str, str] = {
    "schedule_todos": "suite_hq",
    "meeting_notes": "suite_hq",
    "knowledge_docs": "suite_hq",
    "smart_devices": "suite_maker",
    "project_board": "suite_maker",
    "easy_ledger": "suite_commerce_fin",
    "ai_mailbox": "suite_commerce_fin",
    "client_leads": "suite_commerce_fin",
    "media_planner": "suite_media",
}


def _load_suites_preset() -> dict[str, Any]:
    if not os.path.isfile(SUITES_PATH):
        return {"suites": [], "employee_bundles": {}, "workflows": []}
    with open(SUITES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {"suites": [], "employee_bundles": {}, "workflows": []}


def init_capabilities_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS emp_skills (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '🛠️',
            summary TEXT NOT NULL DEFAULT '',
            instruction TEXT NOT NULL DEFAULT '',
            paired_module TEXT NOT NULL DEFAULT '',
            origin TEXT NOT NULL DEFAULT 'preset',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_emp_skills_agent ON emp_skills(agent_id, enabled);

        CREATE TABLE IF NOT EXISTS org_workflows (
            id TEXT PRIMARY KEY,
            suite_id TEXT NOT NULL DEFAULT 'suite_hq',
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '🔀',
            summary TEXT NOT NULL DEFAULT '',
            trigger_hint TEXT NOT NULL DEFAULT '',
            steps_json TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            run_count INTEGER NOT NULL DEFAULT 0,
            updated_by TEXT NOT NULL DEFAULT 'system',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_org_wf_suite ON org_workflows(suite_id, enabled);

        CREATE TABLE IF NOT EXISTS org_workflow_runs (
            id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            workflow_name TEXT NOT NULL,
            workflow_version INTEGER NOT NULL DEFAULT 1,
            title TEXT NOT NULL,
            context_note TEXT NOT NULL DEFAULT '',
            steps_snapshot_json TEXT NOT NULL DEFAULT '[]',
            current_step_index INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'running',
            step_logs_json TEXT NOT NULL DEFAULT '[]',
            started_by TEXT NOT NULL DEFAULT 'admin',
            started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_org_wf_runs ON org_workflow_runs(workflow_id, status, updated_at DESC);
        """
    )
    for col_ddl in (
        "ALTER TABLE org_workflows ADD COLUMN category TEXT NOT NULL DEFAULT '业务协作流'",
        "ALTER TABLE org_workflows ADD COLUMN edges_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE org_workflows ADD COLUMN sop_markdown TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE org_workflows ADD COLUMN change_log_json TEXT NOT NULL DEFAULT '[]'",
    ):
        try:
            conn.execute(col_ddl)
        except Exception:
            pass
    conn.commit()


def sync_employee_default_skills(conn: sqlite3.Connection, emp: dict[str, Any]) -> None:
    """Idempotently ensure an employee has preset/default skills in emp_skills."""
    init_capabilities_schema(conn)
    cnt = int(conn.execute("SELECT COUNT(*) FROM emp_skills WHERE agent_id = ?", (emp["id"],)).fetchone()[0])
    if cnt > 0:
        return
    preset = _load_suites_preset()
    bundles = preset.get("employee_bundles") or {}
    bundle = bundles.get(emp["alias"]) or {}
    skills = list(bundle.get("skills") or [])
    if not skills:
        # Custom-recruited employee fallback skills
        duties = str(emp.get("duties") or emp.get("title") or "专项任务")
        skills = [
            {
                "name": f"{emp['title'][:10]}专业执行",
                "icon": emp.get("badge_icon") or "🛠️",
                "paired_module": "",
                "summary": duties[:60],
                "instruction": f"围绕「{duties[:90]}」直接输出可落地结果，缺事实处标[待核]。",
            },
            {
                "name": "底线核验与拍板提示",
                "icon": "🛡️",
                "paired_module": "",
                "summary": "涉及重要对外承诺、金额或不可逆改动时先列选项请主理人确认。",
                "instruction": f"严格遵守红线：{emp.get('red_lines') or '重大操作需主理人确认'}",
            },
        ]
    ts = now_str()
    for sk in skills:
        sid = "sk_" + secrets.token_hex(5)
        conn.execute(
            """
            INSERT INTO emp_skills(id, agent_id, name, icon, summary, instruction, paired_module, origin, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'preset', 1, ?)
            """,
            (
                sid,
                emp["id"],
                str(sk.get("name") or "专业技能")[:40],
                str(sk.get("icon") or "🛠️"),
                str(sk.get("summary") or "")[:180],
                str(sk.get("instruction") or "")[:500],
                str(sk.get("paired_module") or "")[:40],
                ts,
            ),
        )
    conn.commit()


def bootstrap_capabilities(conn: sqlite3.Connection) -> None:
    """Seed preset workflows and preset skills for active employees without clobbering existing studios."""
    from core import hr_workforce

    init_capabilities_schema(conn)
    existing_wf_count = int(conn.execute("SELECT COUNT(*) FROM org_workflows").fetchone()[0])
    preset = _load_suites_preset()
    ts = now_str()
    for wf in (preset.get("workflows") or []):
        wid = str(wf.get("id") or "").strip()
        if not wid:
            continue
        exists = conn.execute("SELECT 1 FROM org_workflows WHERE id = ?", (wid,)).fetchone()
        if exists:
            continue
        wf_enabled = 1 if (existing_wf_count == 0 and wid == "wf_meeting_closed_loop") else 0
        conn.execute(
            """
            INSERT INTO org_workflows
                (id, suite_id, name, icon, summary, trigger_hint, steps_json, enabled, version, run_count, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 'system', ?, ?)
            """,
            (
                wid,
                str(wf.get("suite_id") or "suite_hq"),
                str(wf.get("name") or wid),
                str(wf.get("icon") or "🔀"),
                str(wf.get("summary") or ""),
                str(wf.get("trigger_hint") or ""),
                json.dumps(wf.get("steps") or [], ensure_ascii=False),
                wf_enabled,
                ts,
                ts,
            ),
        )
    conn.commit()

    for emp in hr_workforce.list_employees(conn, include_archived=False):
        sync_employee_default_skills(conn, emp)


_SUITE_CATEGORY_MAP: dict[str, str] = {
    "suite_hq": "日常统筹与督办",
    "suite_maker": "研发与3D造物",
    "suite_commerce_fin": "电商与财务关账",
    "suite_media": "自媒体内容生产",
    "suite_gov_edu": "汇报与课程教研",
}


def _normalize_wf_steps(raw_steps: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_steps, list):
        return []
    normed: list[dict[str, Any]] = []
    for idx, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            continue
        st = dict(raw)
        step_id = str(st.get("id") or f"step_{idx}").strip()[:40]
        actor_type = str(st.get("actor_type") or ("human" if st.get("node_type") in ("human_approval", "human_task") else "agent")).strip()
        actor_alias = str(st.get("actor_alias") or st.get("owner_name") or ("主理人" if actor_type == "human" else "阿秘")).strip()
        node_type = str(st.get("node_type") or "").strip()
        if node_type not in ("agent", "human_approval", "human_task", "tool"):
            if actor_type == "human":
                node_type = "human_approval"
            elif st.get("module_id") and not actor_alias:
                node_type = "tool"
            else:
                node_type = "agent"

        title = str(st.get("title") or f"第{idx}步").strip()
        skill_name = str(st.get("skill_name") or "").strip()
        raw_sk_list = st.get("skill_names")
        if isinstance(raw_sk_list, list):
            skill_names = [str(x).strip() for x in raw_sk_list if str(x).strip()]
        elif skill_name:
            skill_names = [skill_name]
        else:
            skill_names = []

        prev_title = normed[-1]["title"] if normed else ""
        default_in = "主理人交代的任务需求、参考背景与原始素材" if idx == 1 else f"上一步「{prev_title}」的输出产物"
        default_out = (
            "拍板通过结论（放行下一环节），或写明退回微调的具体意见"
            if node_type == "human_approval"
            else f"完成「{title}」并沉淀可核验的结果或文档"
        )
        owner_name = str(st.get("owner_name") or ("主理人" if actor_type == "human" else actor_alias)).strip()
        note = str(st.get("note") or st.get("instructions") or "").strip()

        normed.append({
            **st,
            "id": step_id,
            "step_no": idx,
            "node_type": node_type,
            "actor_type": actor_type,
            "actor_alias": actor_alias,
            "owner_name": owner_name,
            "title": title,
            "skill_name": skill_name or (skill_names[0] if skill_names else ""),
            "skill_names": skill_names,
            "module_id": str(st.get("module_id") or "").strip(),
            "inputs": str(st.get("inputs") or default_in).strip(),
            "outputs": str(st.get("outputs") or default_out).strip(),
            "instructions": str(st.get("instructions") or note).strip(),
            "note": note,
        })
    return normed


def _default_edges_for_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(steps) < 2:
        return []
    edges: list[dict[str, Any]] = []
    for i in range(len(steps) - 1):
        a, b = steps[i], steps[i + 1]
        if a.get("node_type") == "human_approval":
            kind = "branch"
            label = "✅ 确认放行"
        elif b.get("node_type") == "human_approval":
            kind = "forward"
            label = "提请把关"
        else:
            kind = "forward"
            label = f"交接 {b.get('actor_alias') or '下步'}"
        edges.append({
            "id": f"e_{i + 1}",
            "from": a["id"],
            "to": b["id"],
            "kind": kind,
            "label": label,
        })
        if b.get("node_type") == "human_approval" and a.get("actor_type") == "agent":
            edges.append({
                "id": f"e_loop_{i + 1}",
                "from": b["id"],
                "to": a["id"],
                "kind": "loop",
                "label": f"↩ 打回{a.get('actor_alias') or '上游'}微调",
            })
    return edges


def _normalize_wf_edges(raw_edges: Any, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    valid_ids = {s["id"] for s in steps}
    step_idx = {s["id"]: i for i, s in enumerate(steps)}
    if not isinstance(raw_edges, list) or not raw_edges:
        return _default_edges_for_steps(steps)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for idx, item in enumerate(raw_edges, start=1):
        if not isinstance(item, dict):
            continue
        src = str(item.get("from") or "").strip()
        dst = str(item.get("to") or "").strip()
        if src not in valid_ids or dst not in valid_ids or src == dst:
            continue
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in ("forward", "branch", "loop"):
            kind = "loop" if step_idx.get(dst, 0) < step_idx.get(src, 0) else "forward"
        pk = (src, dst, kind)
        if pk in seen:
            continue
        seen.add(pk)
        out.append({
            "id": str(item.get("id") or f"e_{idx}").strip()[:40],
            "from": src,
            "to": dst,
            "kind": kind,
            "label": str(item.get("label") or "").strip()[:48],
        })
    return out or _default_edges_for_steps(steps)


def _default_sop_for_workflow(wf: dict[str, Any], steps: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
    lines = [
        f"# 《{wf.get('name') or '协作流程'}》标准操作手册（SOP）",
        "",
        "## 1. 适用场景与触发方式",
        f"- **流程目的**：{wf.get('summary') or '团队协同按固定环节推进并把关交付。'}",
        f"- **何时启动**：{wf.get('trigger_hint') or '在对话中直接点名该流程，或从工作流中心发起流转单。'}",
        "",
        "## 2. 各节点分工与交付标准",
    ]
    for idx, st in enumerate(steps, start=1):
        sk = f" · 技能：`{', '.join(st.get('skill_names') or [])}`" if st.get("skill_names") else ""
        lines.append(f"{idx}. **{st.get('title')}**（负责：**{st.get('owner_name')}**{sk}）")
        lines.append(f"   - 输入：{st.get('inputs')}")
        lines.append(f"   - 产出：{st.get('outputs')}")
        if st.get("instructions"):
            lines.append(f"   - 要点：{st.get('instructions')}")

    loops = [e for e in edges if e.get("kind") == "loop"]
    lines.extend(["", "## 3. 拍板红线与打回重修机制"])
    if loops:
        step_by_id = {s["id"]: s for s in steps}
        for lp in loops:
            f_title = (step_by_id.get(lp["from"]) or {}).get("title") or lp["from"]
            t_title = (step_by_id.get(lp["to"]) or {}).get("title") or lp["to"]
            t_owner = (step_by_id.get(lp["to"]) or {}).get("owner_name") or "上游同事"
            lines.append(f"- 若在「{f_title}」验收不通过，按意见直接退回至「{t_title}（{t_owner}）」微调重提，系统会自动记为避坑经验。")
    else:
        lines.append("- 涉及对外发布、报价定价或不可逆改动时，必须等待主理人确认通过后再执行。")
    return "\n".join(lines)


def _norm_wf_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    try:
        raw_steps = json.loads(d.pop("steps_json", "[]") or "[]")
    except Exception:
        raw_steps = []
    steps = _normalize_wf_steps(raw_steps)
    try:
        raw_edges = json.loads(d.pop("edges_json", "[]") or "[]")
    except Exception:
        raw_edges = []
    edges = _normalize_wf_edges(raw_edges, steps)
    try:
        chg_log = json.loads(d.pop("change_log_json", "[]") or "[]")
    except Exception:
        chg_log = []

    d["steps"] = steps
    d["edges"] = edges
    d["has_loops"] = any(e.get("kind") == "loop" for e in edges)
    d["category"] = str(d.get("category") or "").strip() or _SUITE_CATEGORY_MAP.get(str(d.get("suite_id") or ""), "业务协作流")
    if d["category"] == "业务协作流" and str(d.get("suite_id") or "") in _SUITE_CATEGORY_MAP:
        d["category"] = _SUITE_CATEGORY_MAP[str(d.get("suite_id"))]
    d["sop_markdown"] = str(d.get("sop_markdown") or "").strip() or _default_sop_for_workflow(d, steps, edges)
    d["change_log"] = chg_log if isinstance(chg_log, list) else []
    d["enabled"] = bool(d.get("enabled", 1))
    return d


def list_workflows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_capabilities_schema(conn)
    rows = conn.execute("SELECT * FROM org_workflows ORDER BY created_at ASC, rowid ASC").fetchall()
    return [_norm_wf_row(r) for r in rows]


def list_employee_skills(conn: sqlite3.Connection, agent_id: str) -> list[dict[str, Any]]:
    init_capabilities_schema(conn)
    rows = conn.execute(
        "SELECT * FROM emp_skills WHERE agent_id = ? ORDER BY CASE origin WHEN 'preset' THEN 0 ELSE 1 END, created_at ASC",
        (agent_id,),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["enabled"] = bool(d.get("enabled", 1))
        out.append(d)
    return out


def get_active_skills_prompt_block(conn: sqlite3.Connection, agent_id: str) -> str:
    skills = [s for s in list_employee_skills(conn, agent_id) if s["enabled"]]
    if not skills:
        return ""
    lines = []
    for s in skills[:6]:
        mod_hint = f"（关联模块：{s['paired_module']}）" if s.get("paired_module") else ""
        lines.append(f"- 【{s['name']}】{mod_hint}：{s['instruction'] or s['summary']}")
    return "\n".join(lines)


def add_employee_skill_from_text(
    conn: sqlite3.Connection,
    agent_id: str,
    text: str,
    *,
    paired_module: str = "",
) -> dict[str, Any]:
    from core import chat_actions, hr_workforce

    init_capabilities_schema(conn)
    emp = hr_workforce.get_employee(conn, agent_id)
    if not emp:
        return {"ok": False, "error": "员工不存在"}
    clean = str(text or "").strip()
    if len(clean) < 3:
        return {"ok": False, "error": "用一句话描述你想让他新学什么技能"}

    # Split optional "技能名：具体做法" or synthesize concise name
    m = re.match(r"^([^：:\n]{2,18})[：:]\s*(.+)$", clean)
    if m:
        sk_name = m.group(1).strip()
        sk_body = m.group(2).strip()
    else:
        sk_name = re.sub(r"^(?:请|帮我|学会|新增|增加)\s*", "", clean).strip()[:16]
        sk_body = clean

    inferred_mod = paired_module or chat_actions._match_plugin_id(clean)
    sid = "sk_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO emp_skills(id, agent_id, name, icon, summary, instruction, paired_module, origin, enabled, created_at)
        VALUES (?, ?, ?, '✨', ?, ?, ?, 'custom', 1, ?)
        """,
        (sid, emp["id"], sk_name, sk_body[:140], sk_body[:450], inferred_mod, ts),
    )
    conn.commit()
    skill = dict(conn.execute("SELECT * FROM emp_skills WHERE id = ?", (sid,)).fetchone())
    skill["enabled"] = True
    return {"ok": True, "skill": skill, "employee": emp}


def toggle_employee_skill(conn: sqlite3.Connection, agent_id: str, skill_id: str, enabled: bool) -> dict[str, Any]:
    init_capabilities_schema(conn)
    row = conn.execute("SELECT * FROM emp_skills WHERE id = ? AND agent_id = ?", (skill_id, agent_id)).fetchone()
    if not row:
        return {"ok": False, "error": "未找到该技能卡"}
    conn.execute("UPDATE emp_skills SET enabled = ? WHERE id = ?", (1 if enabled else 0, skill_id))
    conn.commit()
    return {"ok": True, "enabled": enabled}


def delete_employee_skill(conn: sqlite3.Connection, agent_id: str, skill_id: str) -> dict[str, Any]:
    init_capabilities_schema(conn)
    row = conn.execute("SELECT * FROM emp_skills WHERE id = ? AND agent_id = ?", (skill_id, agent_id)).fetchone()
    if not row:
        return {"ok": False, "error": "未找到该技能卡"}
    conn.execute("DELETE FROM emp_skills WHERE id = ?", (skill_id,))
    conn.commit()
    return {"ok": True}


def _get_all_suites_and_bundles(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    from core import custom_builder

    preset = _load_suites_preset()
    bundles = dict(preset.get("employee_bundles") or {})
    primary_map = dict(PRIMARY_MODULE_SUITE)

    suites: list[dict[str, Any]] = []
    for raw in preset.get("suites") or []:
        s = dict(raw)
        s["module_ids"] = list(raw.get("module_ids") or [])
        s["employee_keys"] = list(raw.get("employee_keys") or [])
        s["employee_aliases"] = list(raw.get("employee_aliases") or [])
        s["workflow_ids"] = list(raw.get("workflow_ids") or [])
        s["is_custom"] = False
        suites.append(s)

    custom_suites = custom_builder.list_custom_suites(conn)
    suites.extend(custom_suites)

    suites_by_id = {s["id"]: s for s in suites}
    for cm in custom_builder.list_custom_modules(conn):
        mid = cm["id"]
        sid = cm.get("suite_id") or "suite_hq"
        primary_map[mid] = sid
        if sid in suites_by_id and mid not in suites_by_id[sid]["module_ids"]:
            suites_by_id[sid]["module_ids"].append(mid)

    return suites, bundles, primary_map


def list_department_suites(conn: sqlite3.Connection, plugin_manager: Any) -> list[dict[str, Any]]:
    from core import hr_workforce

    init_capabilities_schema(conn)
    suites, bundles, _ = _get_all_suites_and_bundles(conn)
    market_by_key = {t["template_key"]: t for t in hr_workforce.load_market_catalog()}
    active_emps = hr_workforce.list_employees(conn, include_archived=False)
    active_by_key = {e.get("template_key"): e for e in active_emps if e.get("template_key")}
    active_by_alias = {e["alias"]: e for e in active_emps}

    plugins = plugin_manager.list_plugins(conn) if plugin_manager else []
    plugins_by_id = {p["id"]: p for p in plugins}
    workflows = list_workflows(conn)
    wf_by_id = {w["id"]: w for w in workflows}

    out: list[dict[str, Any]] = []
    for s in sorted(suites, key=lambda x: x.get("sort_order", 10)):
        emp_details = []
        hired_cnt = 0
        seen_aliases: set[str] = set()
        for tk in s.get("employee_keys") or []:
            tpl = market_by_key.get(tk)
            if not tpl:
                continue
            seen_aliases.add(tpl["alias"])
            act = active_by_key.get(tk) or active_by_alias.get(tpl["alias"])
            is_hired = bool(act)
            if is_hired:
                hired_cnt += 1
            emp_details.append({
                "template_key": tk,
                "alias": tpl["alias"],
                "real_name": tpl["real_name"],
                "title": tpl["title"],
                "badge_icon": tpl["badge_icon"],
                "tagline": tpl["tagline"],
                "onboarded": is_hired,
                "agent_id": act["id"] if act else "",
                "skills_count": len((bundles.get(tpl["alias"]) or {}).get("skills") or []),
            })
        for al in s.get("employee_aliases") or []:
            if al in seen_aliases:
                continue
            act = active_by_alias.get(al)
            if act:
                hired_cnt += 1
                emp_details.append({
                    "template_key": act.get("template_key") or "",
                    "alias": act["alias"],
                    "real_name": act["real_name"],
                    "title": act["title"],
                    "badge_icon": act["badge_icon"],
                    "tagline": act.get("duties", "")[:48],
                    "onboarded": True,
                    "agent_id": act["id"],
                    "skills_count": 0,
                })

        mod_details = []
        mods_on = 0
        for mid in s.get("module_ids") or []:
            pm = plugins_by_id.get(mid)
            if pm:
                if pm.get("enabled"):
                    mods_on += 1
                mod_details.append({
                    "id": mid,
                    "name": pm["name"],
                    "icon": pm["icon"],
                    "enabled": bool(pm.get("enabled")),
                    "is_custom": bool(pm.get("is_custom")),
                })

        wf_details = []
        for wid in s.get("workflow_ids") or []:
            w = wf_by_id.get(wid)
            if w:
                wf_details.append({"id": wid, "name": w["name"], "icon": w["icon"], "step_count": len(w["steps"])})

        out.append({
            "id": s["id"],
            "name": s["name"],
            "icon": s["icon"],
            "tagline": s["tagline"],
            "is_custom": bool(s.get("is_custom")),
            "hired_count": hired_cnt,
            "total_employees": len(emp_details),
            "modules_enabled_count": mods_on,
            "total_modules": len(mod_details),
            "is_opened": s["id"] in get_opened_suite_ids(conn),
            "fully_activated": bool(emp_details or mod_details) and hired_cnt == len(emp_details) and mods_on == len(mod_details),
            "employees_detail": emp_details,
            "modules_detail": mod_details,
            "workflows_detail": wf_details,
        })
    return out


def get_opened_suite_ids(conn: sqlite3.Connection) -> list[str]:
    raw = get_setting(conn, "opened_offices_json", "[]")
    try:
        arr = json.loads(raw) if raw else []
        if isinstance(arr, list):
            seen: list[str] = []
            for x in arr:
                sx = str(x).strip()
                if sx and sx not in seen:
                    seen.append(sx)
            return seen
    except Exception:
        pass
    return []


def set_opened_suite_ids(conn: sqlite3.Connection, suite_ids: list[str]) -> list[str]:
    clean: list[str] = []
    for x in suite_ids:
        sx = str(x).strip()
        if sx and sx not in clean:
            clean.append(sx)
    set_setting(conn, "opened_offices_json", json.dumps(clean, ensure_ascii=False))
    conn.commit()
    return clean


def reorder_opened_suites(conn: sqlite3.Connection, plugin_manager: Any, suite_ids: list[str]) -> dict[str, Any]:
    """Reorder opened 1st-level Office Rooms in the sidebar."""
    cur = get_opened_suite_ids(conn)
    new_order: list[str] = []
    for sid in suite_ids:
        clean = str(sid or "").strip()
        if clean and clean in cur and clean not in new_order:
            new_order.append(clean)
    for sid in cur:
        if sid not in new_order:
            new_order.append(sid)
    set_opened_suite_ids(conn, new_order)
    return {"ok": True, "opened": new_order, "office_tree": build_sidebar_office_tree(conn, plugin_manager)}


def on_module_toggled(conn: sqlite3.Connection, plugin_manager: Any, plugin_id: str, enabled: bool) -> None:
    """Keep opened_offices_json synchronized whenever a workspace tool is turned on or off."""
    suites, _, primary_map = _get_all_suites_and_bundles(conn)
    suites_by_id = {s["id"]: s for s in suites}
    opened = get_opened_suite_ids(conn)
    enabled_ids = plugin_manager.get_enabled_ids(conn) if plugin_manager else set()

    if enabled:
        covered = any(plugin_id in (suites_by_id.get(sid, {}).get("module_ids") or []) for sid in opened)
        if not covered:
            primary_sid = primary_map.get(plugin_id, "suite_hq")
            if primary_sid in suites_by_id and primary_sid not in opened:
                opened.append(primary_sid)
                set_opened_suite_ids(conn, opened)
    else:
        kept = []
        for sid in opened:
            suite_obj = suites_by_id.get(sid, {})
            mods = suite_obj.get("module_ids") or []
            if suite_obj.get("is_custom") or any(m in enabled_ids for m in mods):
                kept.append(sid)
        if kept != opened:
            set_opened_suite_ids(conn, kept)


def build_sidebar_office_tree(conn: sqlite3.Connection, plugin_manager: Any) -> list[dict[str, Any]]:
    """Build dynamic 1st-level (Office Room) + 2nd-level (Configured Tools) hierarchy for the sidebar."""
    from core import hr_workforce

    suites, bundles, primary_map = _get_all_suites_and_bundles(conn)
    suites_by_id = {s["id"]: s for s in suites}
    enabled_ids = plugin_manager.get_enabled_ids(conn) if plugin_manager else set()
    plugins_by_id = {p["id"]: p for p in (plugin_manager.list_plugins(conn) if plugin_manager else [])}
    active_emps = hr_workforce.list_employees(conn, include_archived=False)

    explicit_opened = set(get_opened_suite_ids(conn))
    opened = list(get_opened_suite_ids(conn))
    # Auto-cover any enabled module not yet attached to an opened suite
    for mid in sorted(enabled_ids):
        if not any(mid in (suites_by_id.get(sid, {}).get("module_ids") or []) for sid in opened):
            psid = primary_map.get(mid, "suite_hq")
            if psid in suites_by_id and psid not in opened:
                opened.append(psid)

    tree: list[dict[str, Any]] = []
    for sid in opened:
        s = suites_by_id.get(sid)
        if not s:
            continue
        mods = []
        for mid in s.get("module_ids") or []:
            if mid in enabled_ids and mid in plugins_by_id:
                pm = plugins_by_id[mid]
                mods.append({"id": mid, "name": pm["name"], "icon": pm["icon"], "is_custom": bool(pm.get("is_custom"))})
        if not mods and sid not in explicit_opened:
            continue
        alias_set = set(s.get("employee_aliases") or [])
        room_emps = [
            {"id": e["id"], "alias": e["alias"], "badge_icon": e["badge_icon"]}
            for e in active_emps
            if (bundles.get(e["alias"]) or {}).get("suite_id") == sid or e["alias"] in alias_set
        ]
        tree.append({
            "id": sid,
            "name": s["name"],
            "icon": s["icon"],
            "is_custom": bool(s.get("is_custom")),
            "modules": mods,
            "employees": room_emps,
            "first_agent_id": room_emps[0]["id"] if room_emps else "",
        })
    return tree


def equip_employee_office(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    emp_identifier: str,
    module_ids: list[str],
) -> dict[str, Any]:
    """Ensure the employee's office room is opened in sidebar and enable selected tools."""
    from core import hr_workforce

    emp = hr_workforce.get_employee(conn, emp_identifier)
    if not emp:
        return {"ok": False, "error": "员工不存在"}
    preset = _load_suites_preset()
    bundle = (preset.get("employee_bundles") or {}).get(emp["alias"]) or {}
    sid = str(bundle.get("suite_id") or "suite_hq")
    opened = get_opened_suite_ids(conn)
    if sid not in opened:
        opened.append(sid)
        set_opened_suite_ids(conn, opened)

    enabled_names: list[str] = []
    if plugin_manager:
        for mid in module_ids:
            r = plugin_manager.set_plugin_enabled(conn, str(mid), True)
            if r.get("ok") and r.get("plugin"):
                enabled_names.append(r["plugin"]["name"])

    return {
        "ok": True,
        "employee": emp,
        "suite_id": sid,
        "enabled_modules": enabled_names,
        "office_tree": build_sidebar_office_tree(conn, plugin_manager),
    }


def activate_department_suite(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    suite_id: str,
    *,
    actor_username: str = "admin",
) -> dict[str, Any]:
    from core import hr_workforce, studio_os

    suites, _, _ = _get_all_suites_and_bundles(conn)
    suite = next((s for s in suites if s["id"] == suite_id or s["name"] in str(suite_id)), None)
    if not suite:
        return {"ok": False, "error": f"未找到办公室：{suite_id}"}

    # Open this 1st-level office room BEFORE enabling modules so shared modules stay scoped here
    opened = get_opened_suite_ids(conn)
    if suite["id"] not in opened:
        opened.append(suite["id"])
        set_opened_suite_ids(conn, opened)

    hired_aliases: list[str] = []
    for tk in suite.get("employee_keys") or []:
        res = hr_workforce.onboard_from_market(conn, tk, actor_username=actor_username)
        if res.get("ok") and res.get("employee"):
            sync_employee_default_skills(conn, res["employee"])
            hired_aliases.append(res["employee"]["alias"])

    enabled_modules: list[str] = []
    if plugin_manager:
        cur_on = plugin_manager.get_enabled_ids(conn)
        for mid in suite.get("module_ids") or []:
            if mid not in cur_on:
                r = plugin_manager.set_plugin_enabled(conn, mid, True)
                if r.get("ok") and r.get("plugin"):
                    enabled_modules.append(r["plugin"]["name"])

    for wid in suite.get("workflow_ids") or []:
        conn.execute("UPDATE org_workflows SET enabled = 1, updated_at = ? WHERE id = ?", (now_str(), wid))
    conn.commit()

    studio_os.log_changelog_entry(
        conn,
        title=f"开张「{suite['name']}」",
        items=[
            {
                "tag": "办公室",
                "tone": "blue",
                "text": f"配置好「{suite['name']}」"
                + (f"，入驻：{'、'.join(hired_aliases)}" if hired_aliases else "")
                + (f"，开启办公配置：{'、'.join(enabled_modules)}" if enabled_modules else ""),
            }
        ],
        author="部门市场装配",
    )
    return {
        "ok": True,
        "suite": suite,
        "hired_aliases": hired_aliases,
        "enabled_modules": enabled_modules,
        "office_tree": build_sidebar_office_tree(conn, plugin_manager),
    }


def deactivate_department_suite(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    suite_id: str,
) -> dict[str, Any]:
    """Close an office room from the sidebar and turn off tools unused by remaining opened rooms."""
    suites, _, _ = _get_all_suites_and_bundles(conn)
    suites_by_id = {s["id"]: s for s in suites}
    target = suites_by_id.get(suite_id)
    if not target:
        return {"ok": False, "error": f"未找到办公室：{suite_id}"}

    remaining = [sid for sid in get_opened_suite_ids(conn) if sid != suite_id]
    set_opened_suite_ids(conn, remaining)
    still_needed: set[str] = set()
    for rsid in remaining:
        for mid in (suites_by_id.get(rsid, {}).get("module_ids") or []):
            still_needed.add(mid)

    if plugin_manager:
        for mid in target.get("module_ids") or []:
            if mid not in still_needed:
                plugin_manager.set_plugin_enabled(conn, mid, False)

    return {"ok": True, "office_tree": build_sidebar_office_tree(conn, plugin_manager)}


def get_employee_recommendations(conn: sqlite3.Connection, plugin_manager: Any, emp_or_alias: str) -> dict[str, Any]:
    from core import hr_workforce

    emp = hr_workforce.get_employee(conn, emp_or_alias)
    if not emp:
        return {"suite": None, "recommended_modules": [], "recommended_workflows": []}
    preset = _load_suites_preset()
    bundle = (preset.get("employee_bundles") or {}).get(emp["alias"]) or {}
    rec_mod_ids = list(bundle.get("recommended_modules") or [])
    plugins = plugin_manager.list_plugins(conn) if plugin_manager else []
    p_map = {p["id"]: p for p in plugins}
    rec_mods = []
    for mid in rec_mod_ids:
        pm = p_map.get(mid)
        if pm:
            rec_mods.append({
                "id": mid,
                "name": pm["name"],
                "icon": pm["icon"],
                "description": pm["description"],
                "enabled": bool(pm.get("enabled")),
            })
    wfs = [
        w for w in list_workflows(conn)
        if any(st.get("actor_alias") == emp["alias"] for st in w.get("steps") or [])
    ]
    suites = preset.get("suites") or []
    suite_obj = next((s for s in suites if s["id"] == bundle.get("suite_id")), None)
    return {
        "suite": {"id": suite_obj["id"], "name": suite_obj["name"], "icon": suite_obj["icon"]} if suite_obj else None,
        "recommended_modules": rec_mods,
        "recommended_workflows": [{"id": w["id"], "name": w["name"], "icon": w["icon"]} for w in wfs],
    }


def get_employee_capabilities(conn: sqlite3.Connection, plugin_manager: Any, agent_id: str) -> dict[str, Any]:
    from core import hr_workforce

    emp = hr_workforce.get_employee(conn, agent_id)
    if not emp:
        return {"ok": False, "error": "员工不存在"}
    sync_employee_default_skills(conn, emp)
    skills = list_employee_skills(conn, emp["id"])
    mems = cogmem_gherkin.list_memories(conn, emp["id"], include_inactive=False)
    pending_apps = [a for a in cogmem_gherkin.list_approval_queue(conn, status="pending") if a["agent_id"] == emp["id"]]
    recs = get_employee_recommendations(conn, plugin_manager, emp["id"])

    # Merge skill paired_modules into recommended_modules
    seen_mids = {m["id"] for m in recs["recommended_modules"]}
    plugins = {p["id"]: p for p in (plugin_manager.list_plugins(conn) if plugin_manager else [])}
    for sk in skills:
        pm_id = sk.get("paired_module")
        if pm_id and pm_id not in seen_mids and pm_id in plugins:
            pm = plugins[pm_id]
            seen_mids.add(pm_id)
            recs["recommended_modules"].append({
                "id": pm_id,
                "name": pm["name"],
                "icon": pm["icon"],
                "description": pm["description"],
                "enabled": bool(pm.get("enabled")),
            })

    return {
        "ok": True,
        "employee": emp,
        "skills": skills,
        "memories": mems,
        "pending_approvals": pending_apps,
        "paired_modules": recs["recommended_modules"],
        "related_workflows": recs["recommended_workflows"],
        "suite": recs["suite"],
    }


def _renumber_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for idx, st in enumerate(steps, start=1):
        item = dict(st)
        item["step_no"] = idx
        out.append(item)
    return out


def _infer_step_from_clause(conn: sqlite3.Connection, clause: str) -> dict[str, Any]:
    from core import chat_actions, hr_workforce

    clean = str(clause or "").strip()
    is_human = any(k in clean for k in ("主理人", "我自己", "我拍板", "我审核", "人工确认", "我定"))
    if is_human:
        return {
            "actor_type": "human",
            "actor_alias": "主理人",
            "title": clean[:26] or "主理人拍板确认",
            "skill_name": "",
            "module_id": chat_actions._match_plugin_id(clean),
            "note": clean,
        }
    emp = None
    m_alias = re.search(r"(阿[\u4e00-\u9fff])", clean)
    if m_alias:
        emp = hr_workforce.get_employee(conn, m_alias.group(1))
    if not emp:
        routed = hr_workforce.route_task(conn, clean)
        emp = routed.get("employee")
    sec_emp = hr_workforce.get_employee_by_role(conn, "secretary")
    alias = emp["alias"] if emp else (sec_emp["alias"] if sec_emp else "总控秘书")
    skills = list_employee_skills(conn, emp["id"]) if emp else []
    mod_id = chat_actions._match_plugin_id(clean)
    matched_skill = next((sk["name"] for sk in skills if mod_id and sk.get("paired_module") == mod_id), "")
    if not matched_skill and skills:
        matched_skill = skills[0]["name"]
    title = re.sub(r"^(?:让|由|交给|请)?\s*阿[\u4e00-\u9fff]\s*", "", clean).strip()[:26] or f"{alias}协同处理"
    return {
        "actor_type": "agent",
        "actor_alias": alias,
        "title": title,
        "skill_name": matched_skill,
        "module_id": mod_id,
        "note": clean,
    }


def conversational_edit_workflow(
    conn: sqlite3.Connection,
    prompt_text: str,
    *,
    target_wf_id: str = "",
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Create or modify a formed workflow using plain Chinese, auto-routing to the best coordinator."""
    from core import hr_workforce, studio_os

    init_capabilities_schema(conn)
    text = str(prompt_text or "").strip()
    if len(text) < 3:
        return {"ok": False, "error": "写一句你想怎么新建或调整工作流的话吧"}

    # Auto-pick the best employee to handle this workflow change
    sec_emp = hr_workforce.get_employee_by_role(conn, "secretary")
    hr_emp = hr_workforce.get_employee_by_role(conn, "hr", fallback_any=False) or sec_emp
    handler = sec_emp or hr_emp
    if "招" in text or "岗位" in text or "技能" in text:
        handler = hr_emp or handler
    badge = f"[{handler['badge_icon']} {handler['alias']}（{handler['real_name']}）已上岗 · 已加载 {handler['memory_count']} 条记忆]" if handler else "[📋 统筹中枢已处理]"

    wfs = list_workflows(conn)
    target_wf = next((w for w in wfs if target_wf_id and w["id"] == target_wf_id), None)
    if not target_wf:
        m_title = re.search(r"[《「]([^》」]+)[》」]", text)
        if m_title:
            kw = m_title.group(1)
            target_wf = next((w for w in wfs if kw in w["name"]), None)
    if not target_wf:
        target_wf = next((w for w in wfs if any(part in text for part in w["name"].split("与") if len(part) >= 2)), None)

    is_create = any(k in text for k in ("新建", "新增一条", "加一条", "创建工作流", "建一个流程")) and not any(
        k in text for k in ("加一步", "后面加", "第")
    )
    ts = now_str()

    if is_create or not target_wf:
        # Create new formed workflow from sentence
        name_m = re.search(r"[《「]([^》」]+)[》」]", text)
        wf_name = name_m.group(1).strip() if name_m else re.sub(r"^(?:帮我)?(?:新建|创建|加一条)\s*", "", text).split("，")[0][:24]
        clauses = [c.strip() for c in re.split(r"[，,；;。]|然后|接着|最后|再让", text) if len(c.strip()) >= 3]
        steps: list[dict[str, Any]] = []
        for cl in clauses[:5]:
            if any(k in cl for k in ("新建", "创建", "工作流", "流程")) and "阿" not in cl and "主理人" not in cl:
                continue
            steps.append(_infer_step_from_clause(conn, cl))
        if not steps:
            steps.append(_infer_step_from_clause(conn, text))
        if steps[-1]["actor_type"] != "human":
            steps.append({
                "actor_type": "human",
                "actor_alias": "主理人",
                "title": "主理人确认定稿",
                "skill_name": "",
                "module_id": "",
                "note": "关键对外结果与拍板由主理人把关",
            })
        steps = _renumber_steps(steps)
        wid = "wf_custom_" + secrets.token_hex(4)
        conn.execute(
            """
            INSERT INTO org_workflows
                (id, suite_id, name, icon, summary, trigger_hint, steps_json, enabled, version, run_count, updated_by, created_at, updated_at)
            VALUES (?, 'suite_hq', ?, '🔀', ?, ?, ?, 1, 1, 0, ?, ?, ?)
            """,
            (
                wid,
                wf_name or "自定义协作流程",
                text[:100],
                f"对团队说：按《{wf_name or '自定义协作流程'}》推进",
                json.dumps(steps, ensure_ascii=False),
                actor_username,
                ts,
                ts,
            ),
        )
        conn.commit()
        created = _norm_wf_row(conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wid,)).fetchone())
        studio_os.log_changelog_entry(
            conn,
            title=f"新建工作流《{created['name']}》",
            items=[{"tag": "工作流", "tone": "green", "text": f"{len(steps)} 步接力流程：{text[:80]}"}],
            author=handler["alias"] if handler else "总控秘书",
        )
        return {
            "ok": True,
            "action": "created",
            "workflow": created,
            "handler_employee": handler,
            "reply_text": f"{badge}\n已为你新建成型工作流《{created['name']}》（共 {len(steps)} 步），可以随时点击「▶ 按此流程派活」开跑。",
        }

    # Modify existing workflow
    steps = list(target_wf["steps"])
    if any(k in text for k in ("删掉", "去掉", "删除", "移除")):
        del_idx = -1
        dm = re.search(r"第\s*(\d+)\s*步", text)
        if dm:
            del_idx = int(dm.group(1)) - 1
        else:
            am = re.search(r"(阿[\u4e00-\u9fff])", text)
            if am:
                del_idx = next((i for i, st in enumerate(steps) if st.get("actor_alias") == am.group(1)), -1)
        if 0 <= del_idx < len(steps) and len(steps) > 1:
            removed = steps.pop(del_idx)
            action_desc = f"移除第 {del_idx + 1} 步（{removed.get('actor_alias')} · {removed.get('title')}）"
        else:
            return {"ok": False, "error": "没定位到要删哪一步，可以说“删掉第2步”"}
    else:
        # Insert step or rework loop
        has_loop_intent = any(k in text for k in ("打回", "返工", "重修", "退回", "循环"))
        target_edges = list(target_wf.get("edges") or [])
        if has_loop_intent and not any(k in text for k in ("加一步", "增加一步", "插入一步", "删掉", "去掉")):
            rev_human = next((s for s in reversed(steps) if s.get("node_type") == "human_approval" or s.get("actor_type") == "human"), steps[-1])
            am = re.search(r"(阿[\u4e00-\u9fff])", text)
            target_step = None
            if am:
                target_step = next((s for s in steps if s.get("actor_alias") == am.group(1)), None)
            if not target_step:
                dm_loop = re.search(r"第\s*(\d+)\s*步", text)
                if dm_loop:
                    idx_l = max(0, min(len(steps) - 1, int(dm_loop.group(1)) - 1))
                    target_step = steps[idx_l]
            if not target_step and len(steps) >= 2:
                target_step = steps[0]
            if target_step and rev_human and target_step["id"] != rev_human["id"]:
                lbl = f"↩ 打回{target_step['actor_alias']}重修"
                target_edges = [e for e in target_edges if not (e.get("from") == rev_human["id"] and e.get("to") == target_step["id"] and e.get("kind") == "loop")]
                target_edges.append({
                    "id": "e_loop_" + secrets.token_hex(2),
                    "from": rev_human["id"],
                    "to": target_step["id"],
                    "kind": "loop",
                    "label": lbl,
                })
                action_desc = f"新增返工循环连线：{rev_human['title']} → {target_step['actor_alias']}（{target_step['title']}）"
            else:
                return {"ok": False, "error": "没找到可打回的目标节点，可以说“不通过时打回给阿模重修”"}
        else:
            clause = re.sub(r"^.*?(?:加一步|增加一步|加上|插入一步)\s*", "", text).strip() or text
            new_step = _infer_step_from_clause(conn, clause)
            insert_pos = len(steps)
            if steps and steps[-1].get("actor_type") == "human":
                insert_pos = len(steps) - 1
            pm = re.search(r"第\s*(\d+)\s*步(?:后|后面)", text)
            if pm:
                insert_pos = min(len(steps), max(0, int(pm.group(1))))
            else:
                after_m = re.search(r"在\s*(阿[\u4e00-\u9fff])\s*(?:后面|之后)", text)
                if after_m:
                    found_i = next((i for i, st in enumerate(steps) if st.get("actor_alias") == after_m.group(1)), -1)
                    if found_i >= 0:
                        insert_pos = found_i + 1
            steps.insert(insert_pos, new_step)
            target_edges = []  # Recompute normalized edges cleanly when topology changes
            action_desc = f"在第 {insert_pos + 1} 步加入「{new_step['actor_alias']} · {new_step['title']}」"

    steps = _normalize_wf_steps(_renumber_steps(steps))
    if "target_edges" not in locals() or not target_edges:
        edges = _default_edges_for_steps(steps)
    else:
        edges = _normalize_wf_edges(target_edges, steps)
    new_ver = int(target_wf.get("version") or 1) + 1
    chg_log = list(target_wf.get("change_log") or [])
    chg_log.insert(0, {"version": new_ver, "at": ts, "by": actor_username, "note": action_desc})
    conn.execute(
        "UPDATE org_workflows SET steps_json = ?, edges_json = ?, change_log_json = ?, version = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (
            json.dumps(steps, ensure_ascii=False),
            json.dumps(edges, ensure_ascii=False),
            json.dumps(chg_log[:20], ensure_ascii=False),
            new_ver,
            actor_username,
            ts,
            target_wf["id"],
        ),
    )
    conn.commit()
    updated = _norm_wf_row(conn.execute("SELECT * FROM org_workflows WHERE id = ?", (target_wf["id"],)).fetchone())
    studio_os.log_changelog_entry(
        conn,
        title=f"调整工作流《{updated['name']}》v{new_ver}",
        items=[{"tag": "工作流", "tone": "blue", "text": action_desc}],
        author=handler["alias"] if handler else "总控秘书",
    )
    return {
        "ok": True,
        "action": "updated",
        "workflow": updated,
        "handler_employee": handler,
        "reply_text": f"{badge}\n已更新《{updated['name']}》（v{new_ver}）：{action_desc}。",
    }


def set_workflow_enabled(conn: sqlite3.Connection, wf_id: str, enabled: bool) -> dict[str, Any]:
    init_capabilities_schema(conn)
    row = conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "工作流不存在"}
    conn.execute(
        "UPDATE org_workflows SET enabled = ?, updated_at = ? WHERE id = ?",
        (1 if enabled else 0, now_str(), wf_id),
    )
    conn.commit()
    return {"ok": True, "workflow": _norm_wf_row(conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone())}


def update_workflow_sop(
    conn: sqlite3.Connection,
    wf_id: str,
    sop_markdown: str,
    *,
    change_note: str = "",
    actor_username: str = "admin",
) -> dict[str, Any]:
    from core import studio_os

    init_capabilities_schema(conn)
    row = conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "工作流不存在"}
    cur = _norm_wf_row(row)
    new_sop = str(sop_markdown or "").strip()[:12000]
    if not new_sop:
        return {"ok": False, "error": "SOP 手册内容不能为空"}
    new_ver = int(cur.get("version") or 1) + 1
    ts = now_str()
    note = str(change_note or "更新流程 SOP 操作手册").strip()[:120]
    chg_log = list(cur.get("change_log") or [])
    chg_log.insert(0, {"version": new_ver, "at": ts, "by": actor_username, "note": note})
    conn.execute(
        "UPDATE org_workflows SET sop_markdown = ?, change_log_json = ?, version = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (new_sop, json.dumps(chg_log[:20], ensure_ascii=False), new_ver, actor_username, ts, wf_id),
    )
    conn.commit()
    updated = _norm_wf_row(conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone())
    studio_os.log_changelog_entry(
        conn,
        title=f"同步《{updated['name']}》SOP 手册 v{new_ver}",
        items=[{"tag": "SOP", "tone": "blue", "text": note}],
        author="流程体系自进化",
    )
    return {"ok": True, "workflow": updated}


def build_agent_workflow_protocol(conn: sqlite3.Connection, agent_id: str, alias: str, *, max_chars: int = 900) -> str:
    """Inject live workflow responsibilities & handoff red lines into the colleague's chat prompt."""
    init_capabilities_schema(conn)
    wfs = [w for w in list_workflows(conn) if w.get("enabled")]
    lines: list[str] = []
    for w in wfs:
        steps = w.get("steps") or []
        my_steps = [(idx, st) for idx, st in enumerate(steps) if st.get("actor_alias") == alias]
        if not my_steps:
            continue
        parts = []
        for idx, st in my_steps:
            nxt = steps[idx + 1] if idx + 1 < len(steps) else None
            nxt_txt = f" → 完成后交给{nxt['owner_name']}" if nxt else ""
            parts.append(f"第{idx + 1}步「{st['title']}」{nxt_txt}")
        lines.append(f"- 《{w['name']}》V{w.get('version', 1)}：你负责 {'；'.join(parts)}")
    if not lines:
        return ""
    joined = "\n".join(lines)
    return joined[:max_chars]


def _format_run_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    try:
        steps = json.loads(d.pop("steps_snapshot_json", "[]") or "[]")
    except Exception:
        steps = []
    try:
        logs = json.loads(d.pop("step_logs_json", "[]") or "[]")
    except Exception:
        logs = []
    steps = steps if isinstance(steps, list) else []
    cur_idx = int(d.get("current_step_index") or 0)
    cur_step = steps[cur_idx] if 0 <= cur_idx < len(steps) else None
    total = max(1, len(steps))
    pct = 100 if d.get("status") == "completed" else int(round((cur_idx / total) * 100))
    d["steps"] = steps
    d["step_logs"] = logs if isinstance(logs, list) else []
    d["current_step"] = cur_step
    d["progress_pct"] = pct
    return d


def list_workflow_runs(conn: sqlite3.Connection, workflow_id: str = "", status: str = "", limit: int = 30) -> list[dict[str, Any]]:
    init_capabilities_schema(conn)
    clauses: list[str] = []
    params: list[Any] = []
    if workflow_id:
        clauses.append("workflow_id = ?")
        params.append(workflow_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(100, int(limit))))
    rows = conn.execute(
        f"SELECT * FROM org_workflow_runs {where} ORDER BY updated_at DESC, rowid DESC LIMIT ?",
        tuple(params),
    ).fetchall()
    return [_format_run_row(r) for r in rows]


def _insert_workflow_run_record(
    conn: sqlite3.Connection,
    wf: dict[str, Any],
    *,
    title: str = "",
    context_note: str = "",
    username: str = "admin",
    display_name: str = "主理人",
) -> dict[str, Any]:
    steps = wf["steps"]
    ts = now_str()
    run_id = "wfr_" + secrets.token_hex(4)
    first_step = steps[0]
    init_status = "waiting_approval" if first_step.get("node_type") == "human_approval" else "running"
    clean_note = str(context_note or title or "").strip()
    clean_title = str(title or "").strip()[:100]
    final_title = clean_title or f"{wf['name']} · {ts[:10]}"
    logs = [{
        "at": ts,
        "action": "started",
        "step_index": 0,
        "step_title": first_step.get("title") or "第 1 步",
        "actor": display_name or username,
        "note": clean_note[:240] or "发起流转单",
    }]
    conn.execute(
        """
        INSERT INTO org_workflow_runs
            (id, workflow_id, workflow_name, workflow_version, title, context_note,
             steps_snapshot_json, current_step_index, status, step_logs_json,
             started_by, started_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            wf["id"],
            wf["name"],
            int(wf.get("version") or 1),
            final_title,
            clean_note[:800],
            json.dumps(steps, ensure_ascii=False),
            init_status,
            json.dumps(logs, ensure_ascii=False),
            display_name or username,
            ts,
            ts,
        ),
    )
    conn.execute("UPDATE org_workflows SET run_count = run_count + 1, updated_at = ? WHERE id = ?", (ts, wf["id"]))
    return _format_run_row(conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone())


def start_workflow_run(
    plugin_manager: Any,
    wf_id: str,
    title: str = "",
    *,
    context_note: str = "",
    username: str = "admin",
    display_name: str = "主理人",
    work_item_id: str = "",
    sync_work_item: bool = True,
) -> dict[str, Any]:
    from core import hr_workforce, work_items

    clean_note = str(context_note or title or "").strip()
    with DB_LOCK:
        conn = get_db()
        try:
            init_capabilities_schema(conn)
            row = conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone()
            if not row:
                return {"ok": False, "error": "目标工作流不存在"}
            wf = _norm_wf_row(row)
            steps = wf["steps"]
            if not steps:
                return {"ok": False, "error": "该工作流没有可用步骤"}

            active_aliases = {e["alias"] for e in hr_workforce.list_employees(conn, include_archived=False)}
            catalog_by_alias = {t["alias"]: t for t in hr_workforce.load_market_catalog()}
            first_emp = None
            for st in steps:
                mid = str(st.get("module_id") or "").strip()
                if mid and plugin_manager and mid not in plugin_manager.get_enabled_ids(conn):
                    plugin_manager.set_plugin_enabled(conn, mid, True)
                if st.get("actor_type") == "agent":
                    al = str(st.get("actor_alias") or "").strip()
                    if al and al not in active_aliases and al in catalog_by_alias:
                        hr_workforce.onboard_from_market(conn, catalog_by_alias[al]["template_key"], actor_username=username)
                        active_aliases.add(al)
                    if not first_emp and al:
                        first_emp = hr_workforce.get_employee(conn, al)

            run_obj = _insert_workflow_run_record(
                conn,
                wf,
                title=title,
                context_note=clean_note,
                username=username,
                display_name=display_name,
            )
            wk_obj = None
            if sync_work_item:
                wk_status = "waiting_you" if run_obj["status"] == "waiting_approval" else "running"
                owner = first_emp or hr_workforce.get_employee_by_role(conn, "secretary")
                if work_item_id:
                    wk_obj = work_items.link(
                        conn,
                        work_item_id,
                        workflow_id=wf["id"],
                        workflow_run_id=run_obj["id"],
                        owner_agent_id=owner["id"] if owner else "",
                        owner_alias=owner["alias"] if owner else "",
                        commit=False,
                    )
                    work_items.set_status(
                        conn,
                        work_item_id,
                        wk_status,
                        event_text=f"已启动工作流《{wf['name']}》",
                        actor=display_name or username,
                        commit=False,
                    )
                else:
                    wk_obj = work_items.create_work_item(
                        conn,
                        title=run_obj["title"],
                        brief=clean_note,
                        source="workflow",
                        status=wk_status,
                        owner_agent_id=owner["id"] if owner else "",
                        owner_alias=owner["alias"] if owner else "",
                        workflow_id=wf["id"],
                        workflow_run_id=run_obj["id"],
                        created_by=username,
                        event_text=f"启动《{wf['name']}》流转单",
                        commit=False,
                    )
            conn.commit()
            return {"ok": True, "run": run_obj, "workflow": wf, "work_item": wk_obj}
        finally:
            conn.close()


def advance_workflow_run(
    conn: sqlite3.Connection,
    run_id: str,
    action: str = "complete",
    *,
    note: str = "",
    reject_to_index: int | None = None,
    actor_username: str = "admin",
    actor_display: str = "主理人",
    sync_work_item: bool = True,
) -> dict[str, Any]:
    from core import hr_workforce, work_items

    init_capabilities_schema(conn)
    row = conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "流转单不存在"}
    if row["status"] in ("completed", "cancelled"):
        return {"ok": False, "error": "该流转单已完结"}

    run_d = _format_run_row(row)
    steps = run_d["steps"]
    logs = list(run_d["step_logs"])
    cur_idx = int(run_d["current_step_index"] or 0)
    if cur_idx < 0 or cur_idx >= len(steps):
        return {"ok": False, "error": "当前步骤索引无效"}
    cur_step = steps[cur_idx]

    act = str(action or "complete").strip().lower()
    if act not in ("complete", "approve", "reject", "cancel"):
        return {"ok": False, "error": "不支持的流转操作"}

    ts = now_str()
    actor_label = actor_display or actor_username or "主理人"
    clean_note = str(note or "").strip()[:400]

    if act == "cancel":
        logs.append({
            "at": ts,
            "action": "cancelled",
            "step_index": cur_idx,
            "step_title": cur_step.get("title") or "",
            "actor": actor_label,
            "note": clean_note or "终止流转单",
        })
        conn.execute(
            "UPDATE org_workflow_runs SET status = 'cancelled', step_logs_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(logs, ensure_ascii=False), ts, run_id),
        )
        if sync_work_item:
            wk = work_items.find_by(conn, workflow_run_id=run_id)
            if wk:
                work_items.set_status(conn, wk["id"], "archived", event_text=clean_note or "流程已取消归档", actor=actor_label, commit=False)
        conn.commit()
        return {"ok": True, "run": _format_run_row(conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone())}

    if act == "reject":
        tgt_idx = max(0, cur_idx - 1) if reject_to_index is None else max(0, min(int(reject_to_index), cur_idx))
        tgt_step = steps[tgt_idx]
        logs.append({
            "at": ts,
            "action": "rejected",
            "step_index": cur_idx,
            "step_title": cur_step.get("title") or "",
            "target_step_index": tgt_idx,
            "actor": actor_label,
            "note": clean_note or f"打回第 {tgt_idx + 1} 步「{tgt_step.get('title')}」修改",
        })
        new_status = "waiting_approval" if tgt_step.get("node_type") == "human_approval" else "running"
        conn.execute(
            "UPDATE org_workflow_runs SET current_step_index = ?, status = ?, step_logs_json = ?, updated_at = ? WHERE id = ?",
            (tgt_idx, new_status, json.dumps(logs, ensure_ascii=False), ts, run_id),
        )
        # Auto-teach target agent if rejected back to an AI step
        captured = None
        if tgt_step.get("actor_type") == "agent" and tgt_step.get("actor_alias"):
            emp = hr_workforce.get_employee(conn, tgt_step["actor_alias"])
            if emp:
                lesson = clean_note or f"流转单《{row['title']}》在「{cur_step.get('title')}」被打回返工"
                enc = cogmem_gherkin.capture_encounter(
                    conn,
                    agent_id=emp["id"],
                    title=f"流程打回经验：{tgt_step.get('title', '')[:20]}",
                    raw_text=f"在《{row['workflow_name']}》执行「{tgt_step.get('title')}」时要注意：{lesson}",
                    source_type="rework",
                )
                up = cogmem_gherkin.upsert_memory(
                    conn,
                    agent_id=emp["id"],
                    title=f"避免返工：{tgt_step.get('title', '')[:16]}",
                    content=lesson,
                    tier="experience",
                    origin="instance_learned",
                    source_encounter_ids=[enc["id"]],
                )
                if up.get("id"):
                    conn.execute("UPDATE cog_encounters SET consumed_by_id = ? WHERE id = ?", (up["id"], enc["id"]))
                captured = {"agent": emp["alias"], "encounter_id": enc["id"]}
        if sync_work_item:
            wk = work_items.find_by(conn, workflow_run_id=run_id)
            if wk:
                work_items.set_status(
                    conn,
                    wk["id"],
                    "waiting_you" if new_status == "waiting_approval" else "running",
                    event_text=clean_note or f"打回至「{tgt_step.get('title')}」",
                    actor=actor_label,
                    commit=False,
                )
        conn.commit()
        return {
            "ok": True,
            "captured_encounter": captured,
            "run": _format_run_row(conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone()),
        }

    logs.append({
        "at": ts,
        "action": "approved" if cur_step.get("node_type") == "human_approval" else "completed",
        "step_index": cur_idx,
        "step_title": cur_step.get("title") or "",
        "actor": actor_label,
        "note": clean_note or "本步已完成并放行",
    })
    next_idx = cur_idx + 1
    if next_idx >= len(steps):
        conn.execute(
            "UPDATE org_workflow_runs SET status = 'completed', step_logs_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(logs, ensure_ascii=False), ts, run_id),
        )
        nxt_status = "completed"
    else:
        nxt_step = steps[next_idx]
        nxt_status = "waiting_approval" if nxt_step.get("node_type") == "human_approval" else "running"
        conn.execute(
            "UPDATE org_workflow_runs SET current_step_index = ?, status = ?, step_logs_json = ?, updated_at = ? WHERE id = ?",
            (next_idx, nxt_status, json.dumps(logs, ensure_ascii=False), ts, run_id),
        )
    if sync_work_item:
        wk = work_items.find_by(conn, workflow_run_id=run_id)
        if wk:
            wk_st = "done" if nxt_status == "completed" else ("waiting_you" if nxt_status == "waiting_approval" else "running")
            work_items.set_status(
                conn,
                wk["id"],
                wk_st,
                event_text=clean_note or f"完成「{cur_step.get('title')}」",
                deliverable_summary=(clean_note or "流程全部完成") if wk_st == "done" else "",
                actor=actor_label,
                commit=False,
            )
    conn.commit()
    return {"ok": True, "run": _format_run_row(conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_id,)).fetchone())}


def run_workflow_dispatch(
    plugin_manager: Any,
    wf_id: str,
    task_brief: str,
    *,
    username: str = "admin",
    display_name: str = "工作室主理人",
) -> dict[str, Any]:
    """Run a formed workflow: create run + unified work_item, relay via grp:all-team, advance AI steps, and wire human gate."""
    from core import hr_workforce, im_collab, work_items

    clean_brief = str(task_brief or "").strip()
    if not clean_brief:
        return {"ok": False, "error": "写一句本次要跑这个流程的具体事情吧"}

    sec_alias = "总控秘书"
    owner_emp = None
    run_obj: dict[str, Any] = {}
    wk_obj: dict[str, Any] = {}
    with DB_LOCK:
        conn = get_db()
        try:
            init_capabilities_schema(conn)
            row = conn.execute("SELECT * FROM org_workflows WHERE id = ?", (wf_id,)).fetchone()
            if not row:
                return {"ok": False, "error": "未找到该工作流"}
            wf = _norm_wf_row(row)

            sec_emp = hr_workforce.get_employee_by_role(conn, "secretary")
            if sec_emp:
                sec_alias = sec_emp["alias"]

            active_aliases = {e["alias"] for e in hr_workforce.list_employees(conn, include_archived=False)}
            catalog_by_alias = {t["alias"]: t for t in hr_workforce.load_market_catalog()}
            relay_aliases: list[str] = []
            for st in wf["steps"]:
                mid = str(st.get("module_id") or "").strip()
                if mid and plugin_manager and mid not in plugin_manager.get_enabled_ids(conn):
                    plugin_manager.set_plugin_enabled(conn, mid, True)
                if st.get("actor_type") == "agent":
                    al = str(st.get("actor_alias") or "").strip()
                    if al and al not in active_aliases and al in catalog_by_alias:
                        hr_workforce.onboard_from_market(conn, catalog_by_alias[al]["template_key"], actor_username=username)
                        active_aliases.add(al)
                    if al and al in active_aliases and al not in relay_aliases:
                        relay_aliases.append(al)

            owner_emp = (hr_workforce.get_employee(conn, relay_aliases[0]) if relay_aliases else None) or sec_emp
            run_obj = _insert_workflow_run_record(
                conn,
                wf,
                title=f"《{wf['name'][:18]}》{clean_brief[:42]}",
                context_note=clean_brief,
                username=username,
                display_name=display_name,
            )
            wk_obj = work_items.create_work_item(
                conn,
                title=run_obj["title"],
                brief=clean_brief,
                source="workflow",
                status="waiting_you" if run_obj["status"] == "waiting_approval" else "running",
                owner_agent_id=owner_emp["id"] if owner_emp else "",
                owner_alias=owner_emp["alias"] if owner_emp else (relay_aliases[0] if relay_aliases else sec_alias),
                room_id="grp:all-team",
                workflow_id=wf["id"],
                workflow_run_id=run_obj["id"],
                created_by=username,
                event_text=f"按成型工作流《{wf['name']}》启动全员接力",
                commit=False,
            )
            conn.commit()
        finally:
            conn.close()

    mentions = " ".join(f"@{a}" for a in relay_aliases) if relay_aliases else f"@{sec_alias}"
    kickoff_msg = f"{mentions} 按成型工作流《{wf['name']}》协作推进：{clean_brief}"
    chat_res = im_collab.send_chat_and_reply(
        room_id="grp:all-team",
        user_text=kickoff_msg,
        username=username,
        display_name=display_name,
        plugin_context_fn=plugin_manager.build_agent_plugin_context if plugin_manager else None,
        plugin_manager=plugin_manager,
    )

    ticket_created = None
    with DB_LOCK:
        conn = get_db()
        try:
            init_capabilities_schema(conn)
            for _ in range(len(wf["steps"]) + 1):
                rrow = conn.execute("SELECT * FROM org_workflow_runs WHERE id = ?", (run_obj["id"],)).fetchone()
                if not rrow:
                    break
                cur_run = _format_run_row(rrow)
                if cur_run["status"] in ("completed", "cancelled"):
                    run_obj = cur_run
                    break
                cur_step = cur_run.get("current_step") or {}
                if cur_step.get("node_type") == "human_approval" or cur_step.get("actor_type") == "human":
                    run_obj = cur_run
                    break
                step_actor = str(cur_step.get("actor_alias") or sec_alias)
                adv = advance_workflow_run(
                    conn,
                    run_obj["id"],
                    action="complete",
                    note=f"{step_actor} 已完成首轮接力产出",
                    actor_username="system",
                    actor_display=step_actor,
                    sync_work_item=True,
                )
                if not adv.get("ok"):
                    break
                run_obj = adv.get("run") or cur_run

            human_step = next((st for st in wf["steps"] if st.get("actor_type") == "human"), None)
            if human_step and (relay_aliases or sec_alias):
                target_agent = relay_aliases[-1] if relay_aliases else sec_alias
                tk_res = im_collab.create_handoff_ticket(
                    conn,
                    title=f"《{wf['name'][:16]}》待你拍板",
                    from_actor="工作流自动流转",
                    to_agent_identifier=target_agent,
                    detail=f"任务：{clean_brief[:100]}；待确认节点：{human_step.get('title')}",
                    created_by=username,
                    work_item_id=wk_obj["id"],
                    workflow_run_id=run_obj["id"],
                    sync_work_item=False,
                )
                if tk_res.get("ok"):
                    ticket_created = tk_res["ticket"]
                    work_items.link(conn, wk_obj["id"], ticket_id=ticket_created["id"], commit=False)
                    work_items.set_status(
                        conn,
                        wk_obj["id"],
                        "waiting_you",
                        event_text=f"待你拍板节点「{human_step.get('title')}」（{ticket_created['short_code']}）",
                        actor="系统流转",
                        commit=False,
                    )
            wk_obj = work_items.get_detail(conn, wk_obj["id"]) or wk_obj
            conn.commit()
        finally:
            conn.close()

    return {
        "ok": True,
        "workflow": wf,
        "room_id": "grp:all-team",
        "replies": chat_res.get("replies") or [],
        "ticket": ticket_created,
        "handoff_ticket": ticket_created,
        "run": run_obj,
        "work_item": wk_obj,
        "chat": chat_res,
    }
