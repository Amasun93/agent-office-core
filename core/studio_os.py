"""DSM-style Self-Designable Studio OS: Dual-Track Changelog, DIY Wish Workshop, Ctrl+K Search & Backup."""

from __future__ import annotations

import json
import os
import platform
import secrets
import socket
import sqlite3
import sys
from typing import Any

from core.db import BASE_DIR, now_str

APP_VERSION = "2.4.0"

BUILTIN_RELEASES: list[dict[str, Any]] = [
    {
        "version": "v2.4.0",
        "title": "拖拽菜单、阿秘月历日程与自由搭建工作室",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "体验", "tone": "blue", "text": "精简左侧栏并支持 HTML5 拖拽重排菜单与已开办公室顺序；开箱向导完成后自动收起；版本说明交由系统与 AI 自动维护"},
            {"tag": "日程", "tone": "green", "text": "升级「📅 日程与待办」为阿秘对话驱动 + 月/周/清单三视图，打通滴答清单双向同步、只读日历订阅（.ics）与飞书/钉钉/企微 Webhook"},
            {"tag": "共创", "tone": "purple", "text": "部门市场一句话直跳「🧭 阿招」共创用人需求，并支持零代码新建自定义办公室与清单/看板/外嵌办公模块"},
            {"tag": "部署", "tone": "blue", "text": "上线「🏗️ 装修办公室」一键部署向导：先判断有无云服务器再匹配本地运行或 SSH 自动上架方案"},
        ],
    },
    {
        "version": "v2.3.0",
        "title": "部门市场与按需生长的办公室二级菜单",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "体验", "tone": "blue", "text": "商店改名为更直观的「🏬 部门市场」，左侧栏「办公室配置」默认零预置负担——只有在添加员工并开启配套功能后，才按一级办公室 + 二级工具菜单自然生长"},
        ],
    },
    {
        "version": "v2.2.0",
        "title": "预制部门、技能工作流与自定义桌面",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "架构", "tone": "blue", "text": "打通「预制部门与模块」：支持 5 大预制部门一键开张（人 + 工作模块 + 技能卡 + 成型工作流一次配齐），单雇员工自动推荐配套工作环境"},
            {"tag": "能力", "tone": "green", "text": "上线「团队能力与工作流」管理台：查看每位同事的工作经验、配套技能卡与工作流，支持一句大白话新增技能卡或对话调整流程步骤"},
            {"tag": "桌面", "tone": "purple", "text": "新增类群晖 DSM 自设计细节：版本更新日志、💡 定制与提想法工坊（含外部 AI 开发指令）、⌘K 全局秒搜、侧栏折叠、自定义菜单及配置备份"},
        ],
    },
    {
        "version": "v2.1.0",
        "title": "居中白瓷对话舞台",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "体验", "tone": "blue", "text": "升级首页「Chat is all you need.」极简编辑级对话舞台、光学呼吸光标与双层浮动输入台"},
            {"tag": "交互", "tone": "green", "text": "支持全站自然语言自动找到最合适的专职同事办妥事情"},
        ],
    },
    {
        "version": "v2.0.0",
        "title": "大白话工作经验本与 9 款内置工作模块",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "团队", "tone": "blue", "text": "出厂班底加入界面与视觉设计师「阿设」，新增鸿蒙原生开发「阿鸿」，共 16 位预置数字员工"},
            {"tag": "模块", "tone": "green", "text": "内置日程待办、会议纪要、推进看板、常用资料库、随手记账、客户询单、选题排期、AI 邮箱与米家/3D打印智能设备中心"},
        ],
    },
    {
        "version": "v1.0.0",
        "title": "数字员工协同底座首发",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "底座", "tone": "blue", "text": "内置双端 IM 对话协同、2.5D 赛博像素办公室、国内大模型密钥网关与 4 步开箱向导"},
        ],
    },
]


def init_studio_os_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS studio_changelog (
            id TEXT PRIMARY KEY,
            version TEXT NOT NULL,
            title TEXT NOT NULL,
            items_json TEXT NOT NULL DEFAULT '[]',
            author TEXT NOT NULL DEFAULT '工作室自进化',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS studio_wishes (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL DEFAULT '功能模块',
            content TEXT NOT NULL,
            assigned_alias TEXT NOT NULL DEFAULT '阿设',
            assigned_advice TEXT NOT NULL DEFAULT '',
            ai_prompt TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            created_by TEXT NOT NULL DEFAULT 'admin',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _bump_patch_version(latest_ver: str) -> str:
    clean = str(latest_ver or APP_VERSION).lstrip("vV").strip()
    parts = [int(p) if p.isdigit() else 0 for p in clean.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    parts[2] += 1
    return f"v{parts[0]}.{parts[1]}.{parts[2]}"


def log_changelog_entry(
    conn: sqlite3.Connection,
    *,
    title: str,
    items: list[dict[str, str]] | list[str],
    version: str = "",
    author: str = "工作室自进化",
) -> dict[str, Any]:
    init_studio_os_schema(conn)
    clean_title = str(title or "工作室自定义更新").strip()[:80]
    norm_items: list[dict[str, str]] = []
    for it in (items or []):
        if isinstance(it, dict):
            txt = str(it.get("text") or "").strip()
            if txt:
                norm_items.append({
                    "tag": str(it.get("tag") or "定制").strip()[:10],
                    "tone": str(it.get("tone") or "blue").strip(),
                    "text": txt[:240],
                })
        elif str(it).strip():
            norm_items.append({"tag": "定制", "tone": "blue", "text": str(it).strip()[:240]})
    if not norm_items:
        norm_items.append({"tag": "记录", "tone": "blue", "text": clean_title})

    ver = str(version or "").strip()
    if not ver:
        row = conn.execute("SELECT version FROM studio_changelog ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        ver = _bump_patch_version(str(row["version"]) if row else APP_VERSION)
    if not ver.lower().startswith("v"):
        ver = "v" + ver

    cid = "chg_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO studio_changelog(id, version, title, items_json, author, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (cid, ver, clean_title, json.dumps(norm_items, ensure_ascii=False), str(author or "工作室自进化")[:32], ts),
    )
    conn.commit()
    return {
        "id": cid,
        "version": ver,
        "title": clean_title,
        "date": ts.split(" ")[0],
        "author": author,
        "items": norm_items,
        "is_custom": True,
    }


def list_changelog(conn: sqlite3.Connection, limit: int = 30) -> dict[str, Any]:
    init_studio_os_schema(conn)
    rows = conn.execute(
        "SELECT * FROM studio_changelog ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (limit,),
    ).fetchall()
    custom_entries: list[dict[str, Any]] = []
    for r in rows:
        try:
            items = json.loads(r["items_json"] or "[]")
        except Exception:
            items = []
        custom_entries.append({
            "id": r["id"],
            "version": r["version"],
            "title": r["title"],
            "date": str(r["created_at"]).split(" ")[0],
            "author": r["author"],
            "items": items if isinstance(items, list) else [],
            "is_custom": True,
        })
    latest_version = custom_entries[0]["version"] if custom_entries else f"v{APP_VERSION}"
    return {
        "app_version": f"v{APP_VERSION}",
        "latest_version": latest_version,
        "custom_count": len(custom_entries),
        "entries": custom_entries + BUILTIN_RELEASES,
    }


def build_diy_ai_prompt(category: str, wish_text: str, assigned_alias: str) -> str:
    return (
        f"请帮我在当前的 AgentOffice Core（我的数字员工协同工作台）上实现一个自定义需求。\n"
        f"【需求分类】{category}\n"
        f"【期望变化】{wish_text}\n"
        f"【架构约定】\n"
        f"1. 如果是新业务功能，优先在 modules/<模块名>/ 下以独立模块（manifest.json + backend.py + panel.js）实现，保持轻量化（Python 标准库 + SQLite + 原生 JS）。\n"
        f"2. 界面严格继承 web/static/tokens.css 与 web/static/app.css 的白瓷克制留白风格（由「{assigned_alias}」风格把关），保持「对话优先、极简少填表、全大白话不暴露技术术语」，支持电脑 1440px 与手机 390px 双端。\n"
        f"3. 完成后请顺手在控制台调用 POST /api/changelog 或 MCP 工具 log_studio_changelog 写入一条版本进化记录。"
    )


def _pick_wish_specialist(conn: sqlite3.Connection, category: str, text: str) -> dict[str, Any] | None:
    from core import hr_workforce

    low = f"{category} {text}".lower()
    preferred = "阿设"
    if any(k in low for k in ("工作流", "流程", "纪要", "待办", "部门")):
        preferred = "阿秘"
    elif any(k in low for k in ("员工", "技能", "skill", "招", "经验", "团队")):
        preferred = "阿招"
    elif any(k in low for k in ("模块", "插件", "接口", "数据库", "备份", "设备", "邮箱", "api", "页面跳转")):
        preferred = "阿台"
    elif any(k in low for k in ("界面", "风格", "配色", "排版", "布局", "好看", "菜单", "图标")):
        preferred = "阿设"

    emp = hr_workforce.get_employee(conn, preferred)
    if emp:
        return emp
    routed = hr_workforce.route_task(conn, text)
    return routed.get("employee")


def create_wish(
    conn: sqlite3.Connection,
    *,
    category: str,
    content: str,
    username: str = "admin",
) -> dict[str, Any]:
    init_studio_os_schema(conn)
    clean_text = str(content or "").strip()
    if not clean_text:
        return {"ok": False, "error": "写一句你想改或想加的想法吧"}
    cat = str(category or "功能模块").strip()[:20]
    emp = _pick_wish_specialist(conn, cat, clean_text)
    alias = emp["alias"] if emp else "阿设"
    badge = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {emp['memory_count']} 条记忆]" if emp else "[🎨 阿设已收件]"

    advice_map = {
        "阿设": "建议先用一句话说清“想在哪一屏减少点击或突出什么信息”，避免直接堆新弹窗和长表格，改完用 390px 手机端也测一下。",
        "阿台": "如果这是独立业务能力，建议做成 modules/<新模块>/ 下的可开关模块；我已经把规范落点写进下方 AI 开发提示词，可直接复制发给开发助手。",
        "阿招": "如果是加新手艺或新岗位，先想好这名同事的“具体产出”和“不能碰的红线”，也可以直接在「团队能力与工作流」里用一句话新增。",
        "阿秘": "如果是跨岗位协作顺手流程，建议直接在「成型工作流」底部用一句话让我或阿招帮你把步骤串起来。",
    }
    advice = f"{badge}\n收到你的想法：「{clean_text[:80]}」。\n{advice_map.get(alias, advice_map['阿设'])}"
    ai_prompt = build_diy_ai_prompt(cat, clean_text, alias)

    wid = "wish_" + secrets.token_hex(5)
    ts = now_str()
    conn.execute(
        """
        INSERT INTO studio_wishes
            (id, category, content, assigned_alias, assigned_advice, ai_prompt, status, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (wid, cat, clean_text, alias, advice, ai_prompt, username, ts, ts),
    )
    conn.commit()
    return {
        "ok": True,
        "wish": {
            "id": wid,
            "category": cat,
            "content": clean_text,
            "assigned_alias": alias,
            "assigned_advice": advice,
            "ai_prompt": ai_prompt,
            "status": "pending",
            "created_at": ts,
            "updated_at": ts,
        },
    }


def list_wishes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    init_studio_os_schema(conn)
    rows = conn.execute("SELECT * FROM studio_wishes ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC LIMIT 40").fetchall()
    return [dict(r) for r in rows]


def update_wish_status(conn: sqlite3.Connection, wish_id: str, status: str) -> dict[str, Any]:
    init_studio_os_schema(conn)
    st = "done" if str(status).strip() == "done" else "pending"
    row = conn.execute("SELECT * FROM studio_wishes WHERE id = ?", (wish_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "未找到该定制想法"}
    ts = now_str()
    conn.execute("UPDATE studio_wishes SET status = ?, updated_at = ? WHERE id = ?", (st, ts, wish_id))
    conn.commit()
    chg = None
    if st == "done":
        chg = log_changelog_entry(
            conn,
            title=f"落地定制：{str(row['content'])[:28]}",
            items=[{"tag": str(row["category"])[:6], "tone": "green", "text": str(row["content"])}],
            author=f"{row['assigned_alias']}协作验收",
        )
    updated = dict(conn.execute("SELECT * FROM studio_wishes WHERE id = ?", (wish_id,)).fetchone())
    return {"ok": True, "wish": updated, "changelog_entry": chg}


def global_search(conn: sqlite3.Connection, plugin_manager: Any, query: str) -> dict[str, Any]:
    from core import hr_workforce, org_capabilities

    q = str(query or "").strip().lower()
    results: list[dict[str, Any]] = []

    def _hit(*fields: Any) -> bool:
        if not q:
            return True
        return any(q in str(f or "").lower() for f in fields)

    # 1. Prebuilt department suites
    for s in org_capabilities.list_department_suites(conn, plugin_manager):
        if _hit(s["name"], s["tagline"], "部门", "预制", " ".join(e["alias"] for e in s["employees_detail"])):
            results.append({
                "group": "预制部门",
                "icon": s["icon"],
                "title": s["name"],
                "sub": f"{s['hired_count']}/{s['total_employees']} 人在岗 · {s['tagline'][:42]}",
                "action_type": "tab",
                "tab": "plugins",
                "target_id": s["id"],
            })

    # 2. Active employees & Market templates
    active_emps = hr_workforce.list_employees(conn, include_archived=False)
    for e in active_emps:
        if _hit(e["alias"], e["real_name"], e["title"], e["department_name"], e["duties"], " ".join(e.get("route_keywords") or [])):
            results.append({
                "group": "在岗员工",
                "icon": e["badge_icon"],
                "title": f"{e['alias']}（{e['real_name']}）",
                "sub": f"{e['title']} · {e['department_name']}",
                "action_type": "capability",
                "tab": "workforce",
                "target_id": e["id"],
            })

    # 3. Employee Skills
    org_capabilities.init_capabilities_schema(conn)
    skill_rows = conn.execute(
        """
        SELECT s.*, e.alias, e.badge_icon AS emp_icon
        FROM emp_skills s
        JOIN digital_employees e ON e.id = s.agent_id
        WHERE e.status = 'active'
        ORDER BY s.created_at DESC
        """
    ).fetchall()
    for sk in skill_rows:
        if _hit(sk["name"], sk["summary"], sk["instruction"], sk["alias"], "技能", "skill"):
            results.append({
                "group": "配套技能卡",
                "icon": sk["icon"] or "🛠️",
                "title": f"{sk['name']}（{sk['alias']}）",
                "sub": str(sk["summary"] or sk["instruction"])[:54],
                "action_type": "capability",
                "tab": "workforce",
                "target_id": sk["agent_id"],
            })

    # 4. Formed Workflows
    for wf in org_capabilities.list_workflows(conn):
        step_txt = " ".join(f"{st.get('actor_alias','')} {st.get('title','')}" for st in wf.get("steps") or [])
        if _hit(wf["name"], wf["summary"], step_txt, "工作流", "流程"):
            results.append({
                "group": "成型工作流",
                "icon": wf["icon"],
                "title": wf["name"],
                "sub": f"{len(wf.get('steps') or [])} 步接力 · {wf['summary'][:45]}",
                "action_type": "workflow",
                "tab": "workforce",
                "target_id": wf["id"],
            })

    # 5. Workspace Modules
    if plugin_manager:
        for p in plugin_manager.list_plugins(conn):
            if _hit(p["name"], p["description"], p["category"], " ".join(p.get("paired_agents") or []), "模块", "插件"):
                results.append({
                    "group": "工作模块",
                    "icon": p["icon"],
                    "title": p["name"],
                    "sub": ("已开启 · " if p["enabled"] else "未开启 · ") + p["description"][:42],
                    "action_type": "module" if p["enabled"] else "tab",
                    "tab": "plugin" if p["enabled"] else "plugins",
                    "target_id": p["id"],
                })

    # 6. Optional quick records (schedules, meetings, docs) when query is present
    if q:
        for table, grp, ico, pid, sql in (
            ("mod_schedule_todos", "日程待办", "📅", "schedule_todos", "SELECT id, title, due_date AS sub FROM mod_schedule_todos ORDER BY created_at DESC LIMIT 20"),
            ("mod_meeting_notes", "会议纪要", "🎙️", "meeting_notes", "SELECT id, title, summary AS sub FROM mod_meeting_notes ORDER BY created_at DESC LIMIT 15"),
            ("mod_knowledge_docs", "常用资料", "🗂️", "knowledge_docs", "SELECT id, title, category AS sub FROM mod_knowledge_docs ORDER BY created_at DESC LIMIT 15"),
        ):
            try:
                rows = conn.execute(sql).fetchall()
                for r in rows:
                    if _hit(r["title"], r["sub"]):
                        results.append({
                            "group": grp,
                            "icon": ico,
                            "title": str(r["title"]),
                            "sub": str(r["sub"] or "")[:50],
                            "action_type": "module",
                            "tab": "plugin",
                            "target_id": pid,
                        })
            except Exception:
                pass

    return {"ok": True, "query": query, "results": results[:40]}


def export_studio_backup(conn: sqlite3.Connection) -> dict[str, Any]:
    """Export safe workbench snapshot excluding secrets, API keys, passwords, and tokens."""
    from core import cogmem_gherkin, hr_workforce, org_capabilities

    settings = {}
    for k, v in conn.execute("SELECT key, value FROM sys_settings").fetchall():
        sk = str(k)
        if any(bad in sk.lower() for bad in ("token", "secret", "key", "password", "pwd")):
            continue
        settings[sk] = str(v)

    employees = hr_workforce.list_employees(conn, include_archived=True)
    exported_emps = []
    for emp in employees:
        mems = cogmem_gherkin.list_memories(conn, emp["id"], include_inactive=False)
        skills = org_capabilities.list_employee_skills(conn, emp["id"])
        exported_emps.append({
            "alias": emp["alias"],
            "real_name": emp["real_name"],
            "title": emp["title"],
            "department_name": emp["department_name"],
            "template_key": emp.get("template_key"),
            "status": emp.get("status"),
            "duties": emp["duties"],
            "red_lines": emp["red_lines"],
            "memories": [{"title": m["title"], "plain_scene": m["plain_scene"], "plain_rule": m["plain_rule"], "origin": m["origin"]} for m in mems],
            "skills": skills,
        })

    return {
        "schema": "agent-office-studio-backup-v2.2",
        "exported_at": now_str(),
        "app_version": f"v{APP_VERSION}",
        "settings": settings,
        "employees": exported_emps,
        "workflows": org_capabilities.list_workflows(conn),
        "changelog": list_changelog(conn, limit=50)["entries"],
        "wishes": list_wishes(conn),
    }


def _detect_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def get_deploy_captain_info(host_header: str = "") -> dict[str, Any]:
    """Return environment diagnostics & ready-to-copy Deployment Captain AI prompts."""
    lan_ip = _detect_lan_ip()
    raw_host = str(host_header or "").strip() or f"{lan_ip}:3100"
    port = raw_host.split(":")[-1] if ":" in raw_host else "3100"
    if not port.isdigit():
        port = "3100"
    is_local_host = raw_host.startswith(("127.0.0.1", "localhost"))
    lan_url = f"http://{lan_ip}:{port}" if is_local_host else f"http://{raw_host}"

    prompt_captain = (
        "请阅读本项目的 README.md 和 AGENTS.md，并作为我的「🏗️ 办公室装修队队长」帮我完成启动与上架。\n"
        "请先用大白话问我：\n"
        "1. 我打算只在本机（Mac mini / Windows / 树莓派）先自己用，还是已经租好了云服务器要上架给外网或手机随时访问？\n"
        "2. 如果我选择本机运行，请检查我的 Python 环境、拉起服务并给出本机与手机同 Wi-Fi 访问地址，提醒我只需去「系统与 AI 设置」填一个 DeepSeek/豆包等模型 Key 就能开用。\n"
        "3. 如果我有云服务器，再依次让我提供：服务器公网 IP、SSH 用户名与端口（默认 root / 22）、登录方式（密码或密钥路径）、希望访问的端口（默认 3100），以及是否已有域名。"
        "拿到后请帮我准备一键上传部署（保留服务器上的 data/ 数据库），设置 systemd 开机自启、放行防火墙端口并做 `/api/health` 线上验收；若我有域名，可顺带帮我配置 Nginx 反向代理。"
    )
    prompt_cloud_quick = (
        "我有云服务器，请按 README.md 和 AGENTS.md 用 `scripts/deploy_remote.sh` 帮我把「我的数字工作室」上架上线：\n"
        "- 服务器 IP：<填公网IP，例如 1.2.3.4>\n"
        "- SSH 用户与端口：<默认 root / 22>\n"
        "- 目标端口：<默认 3100>\n"
        "- 域名（选填）：<没有就留空，先用 http://公网IP:端口 访问>\n"
        "注意保留远端 data/ 文件夹，配置 systemd 常驻并在完成后验证 `/api/health` 返回正常。"
    )
    return {
        "ok": True,
        "app_version": f"v{APP_VERSION}",
        "os_name": f"{platform.system()} {platform.release()}",
        "python_version": sys.version.split()[0],
        "base_dir": BASE_DIR,
        "lan_ip": lan_ip,
        "port": port,
        "lan_url": lan_url,
        "current_host": raw_host,
        "prompt_captain": prompt_captain,
        "prompt_cloud_quick": prompt_cloud_quick,
    }
