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

APP_VERSION = "3.0.1"

BUILTIN_RELEASES: list[dict[str, Any]] = [
    {
        "version": "v3.0.1",
        "title": "网页端与手机端全面自适应升级（底部五项导航、全视图窄屏排版与安全区适配）",
        "date": "2026-12-16",
        "author": "系统内置",
        "items": [
            {"tag": "移动端", "tone": "blue", "text": "新增手机端底部五项主导航栏（首页 / 消息 / 工作 / 团队 / 办公室）与侧栏抽屉遮罩，同步未读与待拍板角标并支持安全区留白与防自动放大"},
            {"tag": "自适应", "tone": "green", "text": "重构桌面、平板（768px–1024px）与手机（<=768px）全视图响应式规则：覆盖对话、工作流画布抽屉、日程日历、弹窗抽屉及 /im 手机全屏排版"},
        ],
    },
    {
        "version": "v3.0.0",
        "title": "五项极简工作台架构、统一「📋 工作」中枢与角色解耦",
        "date": "2026-12-16",
        "author": "系统内置",
        "items": [
            {"tag": "导航", "tone": "blue", "text": "左侧主导航收口为极简 5 项（首页 / 消息 / 工作 / 团队 / 办公室）：「招人 · 开部门」并入团队，「MCP 与本机算力」并入「⚙️ 设置」"},
            {"tag": "工作", "tone": "green", "text": "上线统一「📋 工作」推进中枢：将对话转跟踪、跨岗交接单、成型工作流运行态与本机算力派活收拢到同一视角（等你拍板 / 推进中 / 已完成），一处批准或打回多端联动"},
            {"tag": "解耦", "tone": "purple", "text": "核心中枢角色全面按语义角色标识（role_key）调度并支持自定义昵称；开箱仅启用通用「会议闭环」流程，行业部门包与专职流程按需启用、保持通用底座纯净"},
        ],
    },
    {
        "version": "v2.10.0",
        "title": "全端统一「BYOA 本机算力 / 云端模型」下拉选择器（首页 + 消息 + 手机 IM）",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "选择器", "tone": "blue", "text": "在首页对话中枢、桌面消息聊天室与手机端 IM 同步上线算力与模型切换胶囊：一屏在「智能默认 / 本机 BYOA 算力节点 / 各云端大模型」之间秒切，未绑定节点点一下直达一键配置弹窗"},
            {"tag": "双兜底", "tone": "green", "text": "支持点选某台电脑后直接走 BYOA 本地拉取并在对话气泡展示来源角标；电脑离线或未接时自动平滑回退云端大模型"},
        ],
    },
    {
        "version": "v2.9.1",
        "title": "BYOA 本机算力升级：未配置一键复制给 AI 自动接入 + 多 CLI 引擎支持",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "BYOA", "tone": "blue", "text": "在「🔌 MCP 与本机算力」未绑定节点时新增「🤖 一键复制给我的 AI，让 AI 帮我配好 BYOA」卡片，并开放带鉴权的 /api/byoa/script 脚本直下接口"},
            {"tag": "引擎", "tone": "green", "text": "升级 scripts/byoa_agent.py：新增 --detect 本地环境体检与原生 codex / claude / vecli / ollama / openai_env 多模式调度，修复多参数自定义命令行解析"},
        ],
    },
    {
        "version": "v2.9.0",
        "title": "AI 密钥账户余额自动查询、多平台额度看板与低余额预警",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "余额", "tone": "blue", "text": "在「⚙️ 系统与 AI 设置」填入并保存 API Key 后自动查询实时余额：原生直连查询 DeepSeek、月之暗面 Kimi、硅基流动现金与赠金，自动探活豆包、通义千问、智谱 GLM 密钥并支持参考余额与一键跳转官网账单"},
            {"tag": "预警", "tone": "amber", "text": "新增首页 AI 大脑卡片余额直显、单平台低余额预警线与本台累计 Token 消耗统计（5 分钟自动缓存 + 一键并发刷新）"},
            {"tag": "协同", "tone": "green", "text": "新增只读 MCP 工具 get_ai_provider_balances，电脑端 AI 随时能帮你核查各模型余粮状态"},
        ],
    },
    {
        "version": "v2.8.0",
        "title": "自然同事对话体验与瑞驰同款点阵工作流画布、同源 SOP 及流转单",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "对话", "tone": "blue", "text": "优化全员数字同事说话口吻并支持聊天气泡 Markdown 排版渲染，去掉机械技能罗列与角标刷屏，像真人搭档一样自然交流"},
            {"tag": "画布", "tone": "green", "text": "重构「🔀 成型工作流」为点阵画布视图：支持横/竖排切换、缩放拖拽、琥珀色虚线「↩ 打回重修」循环箭头、节点详情抽屉与同源 SOP 手册在线编辑"},
            {"tag": "流转", "tone": "purple", "text": "上线「📋 业务流转单」追踪引擎与 MCP 工具：可一键发起流程单、人工确认放行或打回上游自动沉淀避坑经验"},
        ],
    },
    {
        "version": "v2.7.0",
        "title": "智能评估与防冲突一键升级：阿台更新顾问、个性化护栏与自动备份重启",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "升级", "tone": "blue", "text": "工作台内置「🔄 一键升级与 AI 评估中心」：直连 GitHub 检测新版本，自动热备份数据库、拉取更新、语法校验并平滑重启生效"},
            {"tag": "评估", "tone": "green", "text": "拒绝无脑硬盖：升级前由阿台（或通过 MCP 交给你自己的本地 AI）对照你的个性化配置、自改工作流与扩展模块评估更新价值与兼容性"},
            {"tag": "护栏", "tone": "purple", "text": "严密保护个性化设置：新增上游预置绝不强塞进现有办公室左栏；检测到改过内置源码自动拦截覆盖并生成 AI 按需合并单"},
        ],
    },
    {
        "version": "v2.6.0",
        "title": "全核心对齐版：一等公民 MCP 授权监控、BYOA 本地算力派活与跨端投递箱",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "算力", "tone": "blue", "text": "上线「🔌 MCP 与本机算力 (BYOA)」中枢：支持绑定家里 Mac mini / 办公室电脑心跳拉取执行，带高危拦截、3跳防环路、假成功拦截与离线自动切云端容灾"},
            {"tag": "安全", "tone": "green", "text": "升级 MCP 为一等公民：支持签发分权子钥匙（只读 / 读写 / BYOA）、实时工具调用审计日志与多成员独立个人 MCP 密钥"},
            {"tag": "协作", "tone": "purple", "text": "新增「📦 跨端文件投递箱」（手机与电脑 AI 互传 35MB 内临时文件，自动到期清理）、24h 事件门控员工自动复盘与「☀️ 今日早安语音简报」"},
        ],
    },
    {
        "version": "v2.5.0",
        "title": "正式开源交付版：安全护栏、一键搬家与插件防冲突升级",
        "date": "2026-12-15",
        "author": "系统内置",
        "items": [
            {"tag": "安全", "tone": "blue", "text": "为公网 /mcp 接口加上 Bearer Token 鉴权与登录防爆破限流，修复一处 MCP 后台锁等待并提示公网默认密码风险"},
            {"tag": "架构", "tone": "green", "text": "上线 custom_addons/ 免冲突扩展层 + scripts/upgrade.sh 一键备份升级 + 📥 导入恢复工作台快照，升级底盘绝不覆盖自写插件"},
            {"tag": "协同", "tone": "purple", "text": "新增「🔗 连接我的电脑 AI」一键配网卡片、85/15 公共扩展能力密钥仓（语音/生图/公众号仅存草稿锁）与每日费用熔断护栏"},
            {"tag": "交付", "tone": "blue", "text": "补齐 Docker 一键启动、Caddy 自动 HTTPS、GitHub Actions 测试绿标与 README 真机预览图库"},
        ],
    },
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
    target_role = "designer"
    if any(k in low for k in ("工作流", "流程", "纪要", "待办", "部门")):
        target_role = "secretary"
    elif any(k in low for k in ("员工", "技能", "skill", "招", "经验", "团队")):
        target_role = "hr"
    elif any(k in low for k in ("模块", "插件", "接口", "数据库", "备份", "设备", "邮箱", "api", "页面跳转")):
        target_role = "architect"
    elif any(k in low for k in ("界面", "风格", "配色", "排版", "布局", "好看", "菜单", "图标")):
        target_role = "designer"

    emp = hr_workforce.get_employee_by_role(conn, target_role, fallback_any=False)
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
    from core import hr_workforce

    init_studio_os_schema(conn)
    clean_text = str(content or "").strip()
    if not clean_text:
        return {"ok": False, "error": "写一句你想改或想加的想法吧"}
    cat = str(category or "功能模块").strip()[:20]
    emp = _pick_wish_specialist(conn, cat, clean_text)
    alias = emp["alias"] if emp else "体验设计师"
    role_key = hr_workforce.role_of(emp) or "designer"
    badge = f"[{emp['badge_icon']} {emp['alias']}（{emp['real_name']}）已上岗 · 已加载 {emp['memory_count']} 条记忆]" if emp else "[🎨 体验设计已收件]"

    advice_map = {
        "designer": "建议先用一句话说清“想在哪一屏减少点击或突出什么信息”，避免直接堆新弹窗和长表格，改完用 390px 手机端也测一下。",
        "architect": "如果这是独立业务能力，建议做成 modules/<新模块>/ 下的可开关模块；我已经把规范落点写进下方 AI 开发提示词，可直接复制发给开发助手。",
        "hr": "如果是加新手艺或新岗位，先想好这名同事的“具体产出”和“不能碰的红线”，也可以直接在「团队」里用一句话新增。",
        "secretary": "如果是跨岗位协作顺手流程，建议直接在「团队 → 成型工作流」底部用一句话让我或人事专员帮你把步骤串起来。",
    }
    advice = f"{badge}\n收到你的想法：「{clean_text[:80]}」。\n{advice_map.get(role_key, advice_map['designer'])}"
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

    # 6. Optional quick records (schedules, meetings, docs) & BYOA devices when query is present
    if q:
        try:
            for d in conn.execute("SELECT device_id, device_name, workspace_path FROM byoa_devices LIMIT 20").fetchall():
                if _hit(d["device_id"], d["device_name"], d["workspace_path"], "byoa", "电脑", "算力"):
                    results.append({
                        "group": "BYOA 算力节点",
                        "icon": "💻",
                        "title": f"{d['device_name']} ({d['device_id']})",
                        "sub": str(d["workspace_path"] or "本机电脑算力节点")[:46],
                        "action_type": "tab",
                        "tab": "byoa",
                        "target_id": d["device_id"],
                    })
        except Exception:
            pass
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
    from core import cogmem_gherkin, custom_builder, hr_workforce, org_capabilities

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

    custom_suites = custom_builder.list_custom_suites(conn)
    custom_mods = custom_builder.list_custom_modules(conn)
    for cm in custom_mods:
        rows = conn.execute("SELECT * FROM custom_module_items WHERE module_id = ?", (cm["id"],)).fetchall()
        cm["items"] = [dict(r) for r in rows]

    return {
        "schema": "agent-office-studio-backup-v2.5",
        "exported_at": now_str(),
        "app_version": f"v{APP_VERSION}",
        "settings": settings,
        "employees": exported_emps,
        "workflows": org_capabilities.list_workflows(conn),
        "custom_suites": custom_suites,
        "custom_modules": custom_mods,
        "changelog": list_changelog(conn, limit=50)["entries"],
        "wishes": list_wishes(conn),
    }


def import_studio_backup(
    conn: sqlite3.Connection,
    plugin_manager: Any,
    backup_data: dict[str, Any],
    *,
    mode: str = "merge",
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Restore studio settings, staff, plain memories, skills, workflows & custom suites/modules from exported JSON."""
    from core import cogmem_gherkin, custom_builder, db as db_mod, hr_workforce, org_capabilities

    if not isinstance(backup_data, dict) or ("employees" not in backup_data and "settings" not in backup_data):
        return {"ok": False, "error": "备份文件格式不正确，请上传从工作台导出的 agent-office-backup.json"}

    custom_builder.init_custom_builder_schema(conn)
    org_capabilities.init_capabilities_schema(conn)

    # 1. Safe settings (strictly reject secrets)
    in_settings = backup_data.get("settings") if isinstance(backup_data.get("settings"), dict) else {}
    for sk, sv in in_settings.items():
        skey = str(sk)
        if any(bad in skey.lower() for bad in ("token", "secret", "key", "password", "pwd")):
            continue
        if skey in ("studio_name", "lounge_mode", "onboarding_completed", "onboarding_checklist_dismissed"):
            db_mod.set_setting(conn, skey, str(sv))

    # 2. Employees + memories + skills
    catalog_keys = {t["template_key"] for t in hr_workforce.load_market_catalog()}
    existing_by_alias = {e["alias"]: e for e in hr_workforce.list_employees(conn, include_archived=True)}
    restored_emps = 0
    restored_mems = 0
    restored_skills = 0

    for emp_in in backup_data.get("employees") or []:
        if not isinstance(emp_in, dict) or not emp_in.get("alias"):
            continue
        alias = str(emp_in["alias"]).strip()
        target_emp = existing_by_alias.get(alias)
        if not target_emp:
            tkey = str(emp_in.get("template_key") or "").strip()
            if tkey and tkey in catalog_keys:
                res = hr_workforce.onboard_from_market(conn, tkey, actor_username=actor_username)
                target_emp = res.get("employee") if res.get("ok") else None
            if not target_emp:
                res = hr_workforce.recruit_custom_employee(
                    conn,
                    {
                        "alias": alias,
                        "real_name": emp_in.get("real_name") or alias,
                        "title": emp_in.get("title") or "专职顾问",
                        "department": emp_in.get("department_name") or "综合业务部",
                        "goal": emp_in.get("duties") or "协助工作室推进日常事务",
                        "red_lines": emp_in.get("red_lines") or "涉及对外承诺与付款需主理人确认",
                    },
                    actor_username=actor_username,
                    use_llm_polish=False,
                )
                target_emp = res.get("employee") if res.get("ok") else None
            if target_emp:
                existing_by_alias[alias] = target_emp
                restored_emps += 1

        if not target_emp:
            continue

        aid = target_emp["id"]
        cur_mem_titles = {m["title"] for m in cogmem_gherkin.list_memories(conn, aid, include_inactive=True)}
        for m in emp_in.get("memories") or []:
            if not isinstance(m, dict) or not m.get("title"):
                continue
            mtitle = str(m["title"]).strip()
            if mtitle in cur_mem_titles:
                continue
            scene = str(m.get("plain_scene") or "").strip()
            rule = str(m.get("plain_rule") or "").strip()
            content = f"遇到「{scene}」时：{rule}" if (scene and rule) else (rule or scene or mtitle)
            cogmem_gherkin.upsert_memory(
                conn,
                agent_id=aid,
                title=mtitle[:60],
                content=content,
                tier="procedure",
                origin="preset",
                force_direct=True,
            )
            cur_mem_titles.add(mtitle)
            restored_mems += 1

        cur_sk_names = {s["name"] for s in org_capabilities.list_employee_skills(conn, aid)}
        for sk in emp_in.get("skills") or []:
            if not isinstance(sk, dict) or not sk.get("name"):
                continue
            sname = str(sk["name"]).strip()
            if sname in cur_sk_names:
                continue
            conn.execute(
                """
                INSERT INTO emp_skills(id, agent_id, name, icon, summary, instruction, paired_module, origin, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'restored', ?, ?)
                """,
                (
                    "sk_" + secrets.token_hex(5),
                    aid,
                    sname[:40],
                    str(sk.get("icon") or "🛠️")[:4],
                    str(sk.get("summary") or "")[:140],
                    str(sk.get("instruction") or "")[:450],
                    str(sk.get("paired_module") or ""),
                    1 if sk.get("enabled", True) else 0,
                    now_str(),
                ),
            )
            cur_sk_names.add(sname)
            restored_skills += 1

    # 3. Custom Suites & Custom Modules (+ records)
    restored_suites = 0
    for cs in backup_data.get("custom_suites") or []:
        if not isinstance(cs, dict) or not cs.get("id"):
            continue
        cur_row = conn.execute("SELECT 1 FROM custom_department_suites WHERE id = ?", (cs["id"],)).fetchone()
        if not cur_row:
            conn.execute(
                """
                INSERT INTO custom_department_suites(
                    id, name, icon, tagline, employee_aliases_json, module_ids_json, workflow_ids_json, sort_order, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(cs["id"]),
                    str(cs.get("name") or "自定义办公室"),
                    str(cs.get("icon") or "🏢"),
                    str(cs.get("tagline") or ""),
                    json.dumps(cs.get("employee_aliases") or [], ensure_ascii=False),
                    json.dumps(cs.get("module_ids") or [], ensure_ascii=False),
                    json.dumps(cs.get("workflow_ids") or [], ensure_ascii=False),
                    int(cs.get("sort_order") or 60),
                    str(cs.get("created_at") or now_str()),
                ),
            )
            restored_suites += 1

    restored_mods = 0
    for cm in backup_data.get("custom_modules") or []:
        if not isinstance(cm, dict) or not cm.get("id"):
            continue
        cur_m = conn.execute("SELECT 1 FROM custom_modules WHERE id = ?", (cm["id"],)).fetchone()
        if not cur_m:
            conn.execute(
                """
                INSERT INTO custom_modules(
                    id, name, icon, category, suite_id, description, paired_agents_json, template_type, schema_json, external_url, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(cm["id"]),
                    str(cm.get("name") or "自定义模块"),
                    str(cm.get("icon") or "🧩"),
                    str(cm.get("category") or "自定义办公"),
                    str(cm.get("suite_id") or "suite_hq"),
                    str(cm.get("description") or ""),
                    json.dumps(cm.get("paired_agents") or [], ensure_ascii=False),
                    str(cm.get("template_type") or "table"),
                    json.dumps(cm.get("fields") or [], ensure_ascii=False),
                    str(cm.get("external_url") or ""),
                    str(cm.get("created_at") or now_str()),
                ),
            )
            restored_mods += 1
        for it in cm.get("items") or []:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO custom_module_items(
                    id, module_id, title, status, priority, owner_alias, fields_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(it["id"]),
                    str(cm["id"]),
                    str(it.get("title") or "事项"),
                    str(it.get("status") or "todo"),
                    str(it.get("priority") or "normal"),
                    str(it.get("owner_alias") or ""),
                    str(it.get("fields_json") or "{}"),
                    str(it.get("created_at") or now_str()),
                    str(it.get("updated_at") or now_str()),
                ),
            )

    # 4. Custom Workflows
    for wf in backup_data.get("workflows") or []:
        if not isinstance(wf, dict) or not wf.get("id"):
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO org_workflows(
                id, suite_id, name, icon, summary, trigger_hint, steps_json, enabled, version, run_count, updated_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(wf["id"]),
                str(wf.get("suite_id") or "suite_hq"),
                str(wf.get("name") or "导入流程"),
                str(wf.get("icon") or "🔀"),
                str(wf.get("summary") or ""),
                str(wf.get("trigger_hint") or ""),
                json.dumps(wf.get("steps") or [], ensure_ascii=False),
                1 if wf.get("enabled", True) else 0,
                int(wf.get("version") or 1),
                int(wf.get("run_count") or 0),
                "backup_import",
                now_str(),
                now_str(),
            ),
        )
    conn.commit()

    # Reload dynamic plugins & restore enabled module/suite layout
    if plugin_manager:
        custom_builder.load_custom_modules_into_manager(plugin_manager)
    if in_settings.get("enabled_plugins_json"):
        try:
            en_list = json.loads(in_settings["enabled_plugins_json"])
            if isinstance(en_list, list) and plugin_manager:
                for pid in en_list:
                    plugin_manager.set_plugin_enabled(conn, str(pid), True)
        except Exception:
            pass
    if in_settings.get("opened_offices_json"):
        try:
            op_list = json.loads(in_settings["opened_offices_json"])
            if isinstance(op_list, list):
                cur_op = org_capabilities.get_opened_suite_ids(conn)
                for sid in op_list:
                    if str(sid) not in cur_op:
                        cur_op.append(str(sid))
                org_capabilities.set_opened_suite_ids(conn, cur_op)
        except Exception:
            pass

    log_changelog_entry(
        conn,
        title="从备份快照恢复工作室配置",
        items=[{
            "tag": "搬家",
            "tone": "green",
            "text": f"恢复新员工 {restored_emps} 位、经验 {restored_mems} 条、技能 {restored_skills} 项、自建办公室 {restored_suites} 间、自建模块 {restored_mods} 个",
        }],
        author="工作室备份恢复",
    )
    return {
        "ok": True,
        "restored_employees": restored_emps,
        "restored_memories": restored_mems,
        "restored_skills": restored_skills,
        "restored_custom_suites": restored_suites,
        "restored_custom_modules": restored_mods,
        "office_tree": org_capabilities.build_sidebar_office_tree(conn, plugin_manager),
    }


def get_upgrade_and_addon_status(conn: sqlite3.Connection, plugin_manager: Any) -> dict[str, Any]:
    import subprocess
    git_clean = True
    is_git_repo = False
    local_sha = ""
    modified_files: list[str] = []
    try:
        r0 = subprocess.run(["git", "-C", BASE_DIR, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=4)
        if r0.returncode == 0:
            is_git_repo = True
            local_sha = (r0.stdout or "").strip()
            r1 = subprocess.run(["git", "-C", BASE_DIR, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, timeout=4)
            if r1.returncode == 0 and (r1.stdout or "").rstrip():
                git_clean = False
                modified_files = [ln[3:].strip().strip('"') for ln in (r1.stdout or "").splitlines() if len(ln) > 3]
    except Exception:
        pass

    all_plugs = plugin_manager.list_plugins(conn) if plugin_manager else []
    official_mods = [{"id": p["id"], "name": p["name"], "icon": p["icon"], "origin": p.get("origin", "official")} for p in all_plugs if not p.get("is_custom") and p.get("origin") == "official"]
    overridden_mods = [{"id": p["id"], "name": p["name"], "icon": p["icon"], "origin": "addon_override"} for p in all_plugs if p.get("is_override")]
    addon_mods = [{"id": p["id"], "name": p["name"], "icon": p["icon"], "origin": "custom_addon"} for p in all_plugs if p.get("origin") == "custom_addon"]
    zero_code_mods = [{"id": p["id"], "name": p["name"], "icon": p["icon"], "origin": "zero_code"} for p in all_plugs if p.get("is_custom")]

    ai_merge_prompt = (
        "请阅读本项目的 README.md 和 AGENTS.md，帮我把工作台无损升级到 GitHub 最新版本（保留我的自定义修改与数据库）：\n"
        f"- 当前本地改动的内置文件：{'、'.join(modified_files) if modified_files else '无'}\n"
        "请执行：\n"
        "1. 运行 `python scripts/upgrade.py --backup-only` 热备份 SQLite 数据库；\n"
        "2. 如我修改了内置插件源码，用 `python scripts/fork_plugin.py <模块id>` 移入免冲突的 custom_addons/ 目录；\n"
        "3. `git fetch origin main` 并合并升级（保留我的自定义改动），最后运行 `python tests/verify_core.py` 和 `python scripts/doctor.py` 验收。"
    )

    return {
        "ok": True,
        "app_version": f"v{APP_VERSION}",
        "is_git_repo": is_git_repo,
        "local_sha": local_sha,
        "tracked_clean": git_clean,
        "modified_tracked_files": modified_files,
        "official_modules": official_mods,
        "overridden_modules": overridden_mods,
        "custom_addon_modules": addon_mods,
        "zero_code_modules": zero_code_mods,
        "upgrade_cmd": "bash scripts/upgrade.sh",
        "fork_cmd_example": "python scripts/fork_plugin.py schedule_todos",
        "ai_merge_prompt": ai_merge_prompt,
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
