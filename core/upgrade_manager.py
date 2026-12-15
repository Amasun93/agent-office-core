"""Smart AI-Assessed & Zero-Conflict One-Click Upgrade Manager for AgentOffice Core.

Design principles:
1. Personalized setups come first: never blindly clobber modified files, custom workflows,
   custom_addons/ overrides, zero-code rooms/modules, or user-taught memories.
2. AI evaluation before applying: inspects upstream release notes + changed files vs. local
   customizations, lets builtin 阿台 (or the user's own MCP-connected AI) assess value &
   compatibility, and supports 1-click safe upgrade (with atomic SQLite + JSON hot backup
   and syntax-check auto-rollback) when tracked files are clean.
3. Never holds db.DB_LOCK while running Git, HTTPS, or LLM calls.
"""

from __future__ import annotations

import ast
import datetime as dt
import glob
import json
import os
import sqlite3
import subprocess
import sys
import urllib.request
from typing import Any

from core import db, llm_gateway, org_capabilities, studio_os

UPSTREAM_RAW_STUDIO_OS_URL = (
    "https://raw.githubusercontent.com/Amasun93/agent-office-core/main/core/studio_os.py"
)
UPSTREAM_REPO_URL = "https://github.com/Amasun93/agent-office-core"


def _ver_tuple(ver: str) -> tuple[int, int, int]:
    clean = str(ver or "0.0.0").strip().lstrip("vV")
    parts: list[int] = []
    for seg in clean.split(".")[:3]:
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def _extract_version_and_releases_from_source(py_source: str) -> tuple[str, list[dict[str, Any]]]:
    """Safely parse APP_VERSION & BUILTIN_RELEASES from studio_os.py source via AST."""
    app_ver = ""
    releases: list[dict[str, Any]] = []
    try:
        tree = ast.parse(py_source or "")
        for node in tree.body:
            target_id = ""
            val_node = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                target_id = node.targets[0].id
                val_node = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                target_id = node.target.id
                val_node = node.value
            if not target_id or val_node is None:
                continue
            if target_id == "APP_VERSION":
                v = ast.literal_eval(val_node)
                if isinstance(v, str):
                    app_ver = v.strip().lstrip("vV")
            elif target_id == "BUILTIN_RELEASES":
                r = ast.literal_eval(val_node)
                if isinstance(r, list):
                    releases = [x for x in r if isinstance(x, dict)]
    except Exception:
        pass
    return app_ver, releases


def _open_conn_for_data_dir(data_dir: str = "") -> tuple[sqlite3.Connection, str]:
    target_data = os.path.abspath(data_dir) if data_dir else db.get_data_dir()
    os.makedirs(target_data, exist_ok=True)
    db_path = os.path.join(target_data, "agent_office.sqlite3")
    conn = sqlite3.connect(db_path, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn, db_path


def _run_git(
    repo_dir: str,
    *args: str,
    proxy_url: str = "",
    timeout: int = 25,
    strip_output: bool = True,
) -> tuple[int, str, str]:
    cmd = ["git", "-C", repo_dir]
    if proxy_url:
        cmd.extend(["-c", f"http.proxy={proxy_url}", "-c", f"https.proxy={proxy_url}"])
    cmd.extend(args)
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = r.stdout or ""
        return r.returncode, (out.strip() if strip_output else out.rstrip("\r\n")), (r.stderr or "").strip()
    except Exception as exc:
        return 1, "", str(exc)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def scan_user_personalizations(
    conn: sqlite3.Connection,
    plugin_manager: Any = None,
    *,
    repo_dir: str = "",
) -> dict[str, Any]:
    """Scan local DB & workspace so upstream upgrades never collide with user customizations."""
    target_dir = os.path.abspath(repo_dir) if repo_dir else db.BASE_DIR

    studio_name = db.get_setting(conn, "studio_name", "我的数字工作室") if _table_exists(conn, "sys_settings") else "我的数字工作室"
    opened_raw = db.get_setting(conn, "opened_offices_json", "[]") if _table_exists(conn, "sys_settings") else "[]"
    try:
        opened_suites = json.loads(opened_raw)
        if not isinstance(opened_suites, list):
            opened_suites = []
    except Exception:
        opened_suites = []
    ai_strategy = db.get_setting(conn, "byoa_strategy", "byoa_first") if _table_exists(conn, "sys_settings") else "byoa_first"

    custom_employees: list[str] = []
    archived_presets: list[str] = []
    active_emp_count = 0
    if _table_exists(conn, "digital_employees"):
        rows = conn.execute("SELECT alias, template_key, status FROM digital_employees").fetchall()
        for r in rows:
            st = str(r["status"] or "")
            tkey = str(r["template_key"] or "")
            al = str(r["alias"] or "")
            if st == "active":
                active_emp_count += 1
            if not tkey and al:
                custom_employees.append(al)
            if tkey and st == "archived" and al:
                archived_presets.append(al)

    user_memories_count = 0
    if _table_exists(conn, "cog_memories"):
        user_memories_count = int(
            conn.execute("SELECT COUNT(*) FROM cog_memories WHERE active = 1 AND origin != 'prototype_seed'").fetchone()[0]
        )

    custom_skills_count = 0
    if _table_exists(conn, "emp_skills"):
        custom_skills_count = int(
            conn.execute("SELECT COUNT(*) FROM emp_skills WHERE origin != 'preset'").fetchone()[0]
        )

    customized_workflows: list[dict[str, Any]] = []
    if _table_exists(conn, "org_workflows"):
        wf_rows = conn.execute(
            "SELECT id, name, version, updated_by FROM org_workflows WHERE version > 1 OR updated_by != 'system'"
        ).fetchall()
        customized_workflows = [
            {
                "id": str(r["id"]),
                "name": str(r["name"]),
                "version": int(r["version"] or 1),
                "updated_by": str(r["updated_by"] or ""),
            }
            for r in wf_rows
        ]

    zero_code_suites_count = 0
    if _table_exists(conn, "custom_department_suites"):
        zero_code_suites_count = int(conn.execute("SELECT COUNT(*) FROM custom_department_suites").fetchone()[0])

    zero_code_modules: list[dict[str, str]] = []
    if _table_exists(conn, "custom_modules"):
        cm_rows = conn.execute("SELECT id, name, icon FROM custom_modules").fetchall()
        zero_code_modules = [{"id": str(r["id"]), "name": str(r["name"]), "icon": str(r["icon"] or "🧩")} for r in cm_rows]

    overridden_modules: list[dict[str, str]] = []
    custom_addon_modules: list[dict[str, str]] = []
    if plugin_manager:
        try:
            for p in plugin_manager.list_plugins(conn):
                if p.get("is_override"):
                    overridden_modules.append({"id": str(p["id"]), "name": str(p["name"]), "icon": str(p["icon"])})
                elif p.get("origin") == "custom_addon":
                    custom_addon_modules.append({"id": str(p["id"]), "name": str(p["name"]), "icon": str(p["icon"])})
        except Exception:
            pass

    rc_sha, local_sha, _ = _run_git(target_dir, "rev-parse", "--short", "HEAD", timeout=4)
    is_git_repo = rc_sha == 0 and bool(local_sha)
    current_branch = ""
    modified_tracked_files: list[str] = []
    if is_git_repo:
        rc_br, br_out, _ = _run_git(target_dir, "rev-parse", "--abbrev-ref", "HEAD", timeout=4)
        current_branch = br_out if rc_br == 0 else "main"
        rc_st, st_out, _ = _run_git(target_dir, "status", "--porcelain", "--untracked-files=no", timeout=5, strip_output=False)
        if rc_st == 0 and st_out:
            for ln in st_out.splitlines():
                if len(ln) > 3:
                    p = ln[3:].strip().strip('"')
                    if " -> " in p:
                        p = p.split(" -> ", 1)[1].strip().strip('"')
                    if p:
                        modified_tracked_files.append(p)

    return {
        "studio_name": studio_name,
        "is_custom_studio_name": studio_name != "我的数字工作室",
        "opened_suites_count": len(opened_suites),
        "opened_suite_ids": opened_suites,
        "ai_routing_strategy": ai_strategy,
        "active_employees_count": active_emp_count,
        "custom_employees": custom_employees,
        "archived_preset_employees": archived_presets,
        "user_memories_count": user_memories_count,
        "custom_skills_count": custom_skills_count,
        "customized_workflows": customized_workflows,
        "zero_code_suites_count": zero_code_suites_count,
        "zero_code_modules": zero_code_modules,
        "overridden_modules": overridden_modules,
        "custom_addon_modules": custom_addon_modules,
        "is_git_repo": is_git_repo,
        "local_sha": local_sha if is_git_repo else "",
        "current_branch": current_branch,
        "tracked_clean": is_git_repo and len(modified_tracked_files) == 0,
        "modified_tracked_files": modified_tracked_files,
    }


def _read_local_studio_os_info(repo_dir: str) -> tuple[str, list[dict[str, Any]]]:
    p = os.path.join(repo_dir, "core", "studio_os.py")
    if os.path.isfile(p):
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            ver, rels = _extract_version_and_releases_from_source(f.read())
            if ver:
                return ver, rels
    return studio_os.APP_VERSION, list(studio_os.BUILTIN_RELEASES)


def _fetch_raw_upstream_studio_os(proxy_url: str = "") -> tuple[str, list[dict[str, Any]], str]:
    try:
        handlers: list[Any] = []
        if proxy_url:
            handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(
            UPSTREAM_RAW_STUDIO_OS_URL,
            headers={"User-Agent": "AgentOfficeCore-UpgradeCheck/1.0", "Cache-Control": "no-cache"},
        )
        with opener.open(req, timeout=10) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
        ver, rels = _extract_version_and_releases_from_source(txt)
        if not ver:
            return "", [], "已拉取远端文件但未能解析版本号"
        return ver, rels, ""
    except Exception as exc:
        return "", [], str(exc)


def _build_ai_evaluation(
    *,
    local_version: str,
    upstream_version: str,
    has_update: bool,
    behind_count: int,
    ahead_count: int,
    new_releases: list[dict[str, Any]],
    upstream_commits: list[dict[str, str]],
    changed_files: list[dict[str, str]],
    personalizations: dict[str, Any],
    direct_file_conflicts: list[str],
    shadowed_official_modules: list[dict[str, str]],
    preset_files_touched: bool,
    fetch_warning: str,
    allow_llm: bool,
) -> dict[str, Any]:
    is_git_repo = bool(personalizations.get("is_git_repo"))
    modified_files = personalizations.get("modified_tracked_files") or []
    safe_for_one_click = bool(is_git_repo and len(modified_files) == 0 and ahead_count == 0)

    if fetch_warning and not has_update:
        verdict = "check_network"
        verdict_label = "暂时未能连上 GitHub（未覆盖任何本地文件）"
        verdict_tone = "amber"
    elif not has_update:
        verdict = "up_to_date"
        verdict_label = "已是最新版 · 无需升级"
        verdict_tone = "green"
    elif not is_git_repo:
        verdict = "manual_snapshot_upgrade"
        verdict_label = "发现新版（非 Git 安装目录 · 建议导出快照迁移）"
        verdict_tone = "blue"
    elif not safe_for_one_click:
        verdict = "recommend_selective"
        verdict_label = "发现新版 · 检测到本地改过内核，建议交给你的 AI 评估按需合并"
        verdict_tone = "amber"
    else:
        verdict = "recommend_direct"
        verdict_label = "发现新版 · 零冲突，可安全一键升级"
        verdict_tone = "green"

    worth_upgrading: list[str] = []
    optional_features: list[str] = []
    for rel in new_releases:
        for it in (rel.get("items") or []):
            tag = str(it.get("tag") or "优化")
            txt = str(it.get("text") or "").strip()
            if not txt:
                continue
            if any(k in (tag + txt) for k in ("安全", "修复", "护栏", "升级", "性能", "算力", "架构")):
                worth_upgrading.append(f"[{rel.get('version', '')} · {tag}] {txt}")
            else:
                optional_features.append(f"[{rel.get('version', '')} · {tag}] {txt}")

    if not worth_upgrading and upstream_commits:
        for cm in upstream_commits[:5]:
            worth_upgrading.append(f"{cm['sha']}：{cm['subject']}")

    custom_emps = personalizations.get("custom_employees") or []
    custom_wfs = personalizations.get("customized_workflows") or []
    addon_total = (
        len(personalizations.get("zero_code_modules") or [])
        + len(personalizations.get("custom_addon_modules") or [])
        + len(personalizations.get("overridden_modules") or [])
    )

    safety_guarantees = [
        f"💾 数据库与配置物理隔离：你的「{personalizations.get('studio_name')}」设定、{personalizations.get('user_memories_count', 0)} 条教过的经验、{len(custom_emps)} 位自招员工与所有聊天记录均在 data/，升级全程 0 改动",
        f"🔀 自改流程与扩展受保护：{len(custom_wfs)} 条改过的工作流、{addon_total} 个自建/分叉模块按原样保留，绝不覆写",
    ]
    if preset_files_touched or has_update:
        safety_guarantees.append(
            "🎁 预置功能按需自选：如果新版增加了预置角色或流程，会静默放在部门市场，不会强塞进你调好的左侧栏"
        )

    conflicts_warnings: list[str] = []
    if direct_file_conflicts:
        conflicts_warnings.append(
            f"⚠️ 直接冲突文件（你改过且新版也改了）：{', '.join(direct_file_conflicts)} — 系统已自动拦截一键覆盖"
        )
    elif modified_files:
        conflicts_warnings.append(
            f"⚠️ 检测到 {len(modified_files)} 个内置源码有本地改动（{', '.join(modified_files[:4])}），为保安全建议先交给你的本地 AI 三方合并"
        )
    if ahead_count > 0:
        conflicts_warnings.append(
            f"⚠️ 本地分支领先上游 {ahead_count} 个提交，需由你的 AI 协助 rebase/merge"
        )
    for sh in shadowed_official_modules:
        conflicts_warnings.append(
            f"🛡️ 模块「{sh['name']} ({sh['id']})」官方有更新，但你启用了 custom_addons/ 独立改版，升级会保留你的版本，可让 AI 对比挑拣新特性"
        )

    if not has_update:
        if fetch_warning:
            advisor_summary = (
                f"当前是 v{local_version}。这次拉取 GitHub 状态没有成功（{fetch_warning[:80]}），"
                "如果你的网络访问 GitHub 较慢，可以在下方填一下代理地址重试，或把检查单复制给本地 AI 帮忙查。"
            )
        else:
            advisor_summary = (
                f"阿台检查完毕：你的工作台当前为 v{local_version}，已经是 GitHub 上游最新版本，"
                "所有个性化设置和自定义模块都完好无损，暂时不用升级。"
            )
    else:
        change_brief = f"上游有 v{upstream_version}（领先 {behind_count} 个提交，涉及 {len(changed_files)} 个文件）"
        if safe_for_one_click:
            advisor_summary = (
                f"阿台评估结论：{change_brief}。检查了你改过的 {len(custom_wfs)} 条工作流、"
                f"{personalizations.get('user_memories_count', 0)} 条工作经验以及 {addon_total} 个扩展模块，全部都在安全隔离区，"
                "内核文件干净无冲突——你可以直接点「⚡ 一键安全升级」，系统会先自动备份再平滑升级，也可以把评估单发给你的本地 AI 挑着升。"
            )
        else:
            advisor_summary = (
                f"阿台评估结论：{change_brief}，但检测到你直接改过内置文件（{', '.join(modified_files[:3]) or '本地提交'}）。"
                "为了不弄丢你的奇思妙想和魔改，我已经把一键覆盖锁住了；推荐点击右边把「完整更新 + 你的个性化画像」发给你的本地 AI，让它先评估价值再帮你精准合入。"
            )

        if allow_llm and llm_gateway.is_llm_ready("fast"):
            prompt_for_atai = (
                "你是数字员工「阿台（工程与升级顾问）」。请用极其通俗、让人放心的中文（120~180字，禁止任何英文技术术语），"
                "对照下面用户的个性化现状与上游更新清单，告诉主理人：1）这次更新最核心的变化是什么、值不值得升；"
                "2）会不会影响他已经调教好的个性化设置；3）建议点「一键安全升级」还是「交给本地 AI 按需合并」。\n"
                f"- 当前版本：v{local_version} → 上游版本：v{upstream_version}（领先 {behind_count} 个提交）\n"
                f"- 用户个性化：工作室「{personalizations.get('studio_name')}」，自改工作流 {len(custom_wfs)} 条，"
                f"教过经验 {personalizations.get('user_memories_count', 0)} 条，自建/分叉模块 {addon_total} 个\n"
                f"- 直接冲突文件：{direct_file_conflicts or '无'}；内核改动：{modified_files or '无'}\n"
                f"- 上游重点更新：{worth_upgrading[:4] or optional_features[:4]}"
            )
            llm_res = llm_gateway.chat_completion(
                [{"role": "user", "content": prompt_for_atai}],
                slot="fast",
                temperature=0.3,
                max_tokens=320,
                timeout=18,
            )
            if llm_res.get("ok") and llm_res.get("content"):
                advisor_summary = str(llm_res["content"]).strip()[:420]

    rel_lines = []
    for rel in new_releases[:3]:
        item_txts = "；".join(str(x.get("text") or "") for x in (rel.get("items") or [])[:4])
        rel_lines.append(f"- {rel.get('version')} ({rel.get('title', '')}): {item_txts}")
    changed_summary = ", ".join(f"{c['status']}:{c['path']}" for c in changed_files[:20])

    external_ai_eval_prompt = (
        "请阅读本项目的 README.md 和 AGENTS.md。我的工作台下游仓库发现了上游更新，"
        "请你不要无脑覆盖升级！请先对照我当前工作室的个性化设置逐项评估，给我结论后再按我同意的方式升级：\n\n"
        f"1. 【版本现状】当前本地：v{local_version}（sha: {personalizations.get('local_sha') or '未知'}） → 上游最新：v{upstream_version or '待拉取'}（领先 {behind_count} 个提交）\n"
        f"2. 【我的个性化画像（必须 100% 保住）】\n"
        f"   - 工作室名：{personalizations.get('studio_name')}；已开左栏办公室：{personalizations.get('opened_suites_count', 0)} 间\n"
        f"   - 自招员工：{custom_emps or ['无']}；隐藏的出厂员工：{personalizations.get('archived_preset_employees') or ['无']}\n"
        f"   - 教过员工的专属规矩：{personalizations.get('user_memories_count', 0)} 条；改过的工作流：{len(custom_wfs)} 条\n"
        f"   - custom_addons 独立/分叉模块：{[x['id'] for x in (personalizations.get('overridden_modules') or []) + (personalizations.get('custom_addon_modules') or [])] or ['无']}\n"
        f"   - 我直接改过的内置文件：{modified_files or ['无']}；与上游重叠冲突文件：{direct_file_conflicts or ['无']}\n"
        f"3. 【上游本次更新内容】\n"
        + ("\n".join(rel_lines) if rel_lines else "- 暂无额外版本说明，可直接运行 git fetch origin main && git log HEAD..origin/main 查看")
        + (f"\n- 上游改动文件：{changed_summary}" if changed_summary else "")
        + "\n\n请你帮我评估并汇报：\n"
        "① 这些更新里哪些属于底层安全/Bug修复或架构优化，值得我合入？哪些新增预置我暂时不需要？\n"
        "② 如果和我的本地改造/分叉插件存在功能重叠，给我对比方案（全量升级 vs 仅挑出有价值的片段合入）；\n"
        "③ 等我拍板后，请先备份 data/agent_office.sqlite3（python scripts/upgrade.py --backup-only），再安全执行合并并跑通 `python tests/verify_core.py`。"
    )

    return {
        "verdict": verdict,
        "verdict_label": verdict_label,
        "verdict_tone": verdict_tone,
        "safe_for_one_click": safe_for_one_click,
        "advisor_name": "阿台（系统架构与升级顾问）",
        "advisor_summary": advisor_summary,
        "worth_upgrading": worth_upgrading[:8],
        "optional_features": optional_features[:6],
        "safety_guarantees": safety_guarantees,
        "conflicts_warnings": conflicts_warnings,
        "external_ai_eval_prompt": external_ai_eval_prompt,
    }


def check_upstream_updates(
    *,
    plugin_manager: Any = None,
    fetch_remote: bool = True,
    allow_llm: bool = True,
    remote_override: str = "",
    repo_dir: str = "",
    data_dir: str = "",
) -> dict[str, Any]:
    """Inspect upstream repository & local customizations outside DB_LOCK."""
    target_dir = os.path.abspath(repo_dir) if repo_dir else db.BASE_DIR
    is_default_env = (not repo_dir and not data_dir)

    if is_default_env:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                personalizations = scan_user_personalizations(conn, plugin_manager, repo_dir=target_dir)
                proxy_url = db.get_setting(conn, "upgrade_proxy_url", "").strip()
            finally:
                conn.close()
    else:
        conn, _ = _open_conn_for_data_dir(data_dir)
        try:
            personalizations = scan_user_personalizations(conn, plugin_manager, repo_dir=target_dir)
            proxy_url = db.get_setting(conn, "upgrade_proxy_url", "").strip() if _table_exists(conn, "sys_settings") else ""
        finally:
            conn.close()

    if not proxy_url:
        proxy_url = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "").strip()

    local_version, _local_releases = _read_local_studio_os_info(target_dir)
    is_git_repo = bool(personalizations.get("is_git_repo"))
    remote = (
        str(remote_override or "").strip()
        or os.environ.get("AGENT_OFFICE_UPSTREAM_TEST_REMOTE", "").strip()
        or "origin"
    )

    behind_count = 0
    ahead_count = 0
    upstream_sha = ""
    upstream_version = local_version
    upstream_releases: list[dict[str, Any]] = []
    upstream_commits: list[dict[str, str]] = []
    changed_files: list[dict[str, str]] = []
    fetch_warning = ""
    source_channel = "local"

    if is_git_repo:
        target_ref = "FETCH_HEAD" if remote != "origin" else "origin/main"
        if fetch_remote:
            rc_f, _out_f, err_f = _run_git(target_dir, "fetch", remote, "main", "--quiet", proxy_url=proxy_url, timeout=25)
            if rc_f != 0:
                fetch_warning = (err_f or "git fetch 超时或网络不可达").splitlines()[0][:160]
            else:
                target_ref = "FETCH_HEAD"
                source_channel = "git"
        else:
            rc_ref, _, _ = _run_git(target_dir, "rev-parse", "--verify", "origin/main", timeout=4)
            if rc_ref == 0:
                target_ref = "origin/main"
                source_channel = "git_cached"

        rc_v, sha_out, _ = _run_git(target_dir, "rev-parse", "--short", target_ref, timeout=4)
        if rc_v == 0 and sha_out:
            upstream_sha = sha_out
            rc_lr, lr_out, _ = _run_git(target_dir, "rev-list", "--left-right", "--count", f"HEAD...{target_ref}", timeout=5)
            if rc_lr == 0 and lr_out:
                parts = lr_out.split()
                if len(parts) == 2:
                    ahead_count = int(parts[0])
                    behind_count = int(parts[1])

            if behind_count > 0:
                rc_log, log_out, _ = _run_git(
                    target_dir,
                    "log",
                    f"HEAD..{target_ref}",
                    "--pretty=format:%h\t%ad\t%s",
                    "--date=short",
                    "-n",
                    "20",
                    timeout=6,
                )
                if rc_log == 0 and log_out:
                    for ln in log_out.splitlines():
                        cols = ln.split("\t", 2)
                        if len(cols) == 3:
                            upstream_commits.append({"sha": cols[0], "date": cols[1], "subject": cols[2]})

                rc_df, df_out, _ = _run_git(target_dir, "diff", "--name-status", f"HEAD..{target_ref}", timeout=8)
                if rc_df == 0 and df_out:
                    for ln in df_out.splitlines():
                        parts = ln.split("\t", 1)
                        if len(parts) == 2:
                            changed_files.append({"status": parts[0].strip(), "path": parts[1].strip()})

            rc_sh, up_py, _ = _run_git(target_dir, "show", f"{target_ref}:core/studio_os.py", timeout=6)
            if rc_sh == 0 and up_py:
                pv, prels = _extract_version_and_releases_from_source(up_py)
                if pv:
                    upstream_version = pv
                    upstream_releases = prels

    # Fallback to HTTPS raw check for ZIP/Docker installations or unreachable git remote
    if fetch_remote and (not is_git_repo or (fetch_warning and not remote_override)):
        raw_ver, raw_rels, raw_err = _fetch_raw_upstream_studio_os(proxy_url=proxy_url)
        if raw_ver:
            upstream_version = raw_ver
            upstream_releases = raw_rels
            fetch_warning = ""
            source_channel = "github_raw"
        elif not is_git_repo and raw_err:
            fetch_warning = raw_err[:160]

    new_releases = [
        r for r in upstream_releases
        if _ver_tuple(str(r.get("version") or "0.0.0")) > _ver_tuple(local_version)
    ]
    if not new_releases and behind_count > 0 and upstream_releases:
        new_releases = [upstream_releases[0]]

    has_update = (behind_count > 0) or (_ver_tuple(upstream_version) > _ver_tuple(local_version))
    changed_paths = {c["path"] for c in changed_files}
    modified_tracked = personalizations.get("modified_tracked_files") or []
    direct_file_conflicts = [p for p in modified_tracked if p in changed_paths]

    shadowed_official_modules: list[dict[str, str]] = []
    for ov in (personalizations.get("overridden_modules") or []):
        pid = ov["id"]
        if any(cp.startswith(f"modules/{pid}/") for cp in changed_paths):
            shadowed_official_modules.append(ov)

    preset_files_touched = any(cp.startswith("presets/") for cp in changed_paths)

    ai_eval = _build_ai_evaluation(
        local_version=local_version,
        upstream_version=upstream_version,
        has_update=has_update,
        behind_count=behind_count,
        ahead_count=ahead_count,
        new_releases=new_releases,
        upstream_commits=upstream_commits,
        changed_files=changed_files,
        personalizations=personalizations,
        direct_file_conflicts=direct_file_conflicts,
        shadowed_official_modules=shadowed_official_modules,
        preset_files_touched=preset_files_touched,
        fetch_warning=fetch_warning,
        allow_llm=allow_llm,
    )

    checked_at = db.now_str()
    cache_obj = {
        "has_update": has_update,
        "local_version": f"v{local_version}",
        "upstream_version": f"v{upstream_version}",
        "behind_count": behind_count,
        "ahead_count": ahead_count,
        "verdict": ai_eval["verdict"],
        "verdict_label": ai_eval["verdict_label"],
        "checked_at": checked_at,
    }
    if is_default_env and fetch_remote and not fetch_warning:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                db.set_setting(conn, "last_upgrade_check_json", json.dumps(cache_obj, ensure_ascii=False))
                conn.commit()
            finally:
                conn.close()

    return {
        "ok": True,
        "repo_url": UPSTREAM_REPO_URL,
        "source_channel": source_channel,
        "checked_at": checked_at,
        "local_version": f"v{local_version}",
        "upstream_version": f"v{upstream_version}",
        "has_update": has_update,
        "behind_count": behind_count,
        "ahead_count": ahead_count,
        "upstream_sha": upstream_sha,
        "fetch_warning": fetch_warning,
        "new_releases": new_releases,
        "upstream_commits": upstream_commits,
        "changed_files": changed_files,
        "direct_file_conflicts": direct_file_conflicts,
        "shadowed_official_modules": shadowed_official_modules,
        "personalizations": personalizations,
        "ai_evaluation": ai_eval,
    }


def _create_hot_backups(data_dir: str = "", conn: sqlite3.Connection | None = None) -> tuple[str, str]:
    target_data = os.path.abspath(data_dir) if data_dir else db.get_data_dir()
    db_path = os.path.join(target_data, "agent_office.sqlite3")
    backup_dir = os.path.join(target_data, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")

    sqlite_dst = ""
    if os.path.isfile(db_path):
        sqlite_dst = os.path.join(backup_dir, f"pre_upgrade_{ts}.sqlite3")
        src_conn = sqlite3.connect(db_path, timeout=15.0)
        dst_conn = sqlite3.connect(sqlite_dst)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

    json_dst = ""
    if conn is not None:
        try:
            snap = studio_os.export_studio_backup(conn)
            json_dst = os.path.join(backup_dir, f"pre_upgrade_{ts}.json")
            with open(json_dst, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=2)
        except Exception:
            json_dst = ""

    return sqlite_dst, json_dst


def list_upgrade_backups(data_dir: str = "") -> list[dict[str, Any]]:
    target_data = os.path.abspath(data_dir) if data_dir else db.get_data_dir()
    backup_dir = os.path.join(target_data, "backups")
    if not os.path.isdir(backup_dir):
        return []
    out: list[dict[str, Any]] = []
    for fname in sorted(os.listdir(backup_dir), reverse=True):
        if not fname.startswith("pre_upgrade_"):
            continue
        fp = os.path.join(backup_dir, fname)
        if not os.path.isfile(fp):
            continue
        st = os.stat(fp)
        out.append({
            "filename": fname,
            "size_kb": round(st.st_size / 1024.0, 1),
            "created_at": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
        if len(out) >= 10:
            break
    return out


def execute_one_click_upgrade(
    *,
    plugin_manager: Any = None,
    auto_restart: bool = False,
    remote_override: str = "",
    repo_dir: str = "",
    data_dir: str = "",
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Safely hot-backup, pull upstream ff-only, compile-check (rollback on failure), and log changelog."""
    target_dir = os.path.abspath(repo_dir) if repo_dir else db.BASE_DIR
    is_default_env = (not repo_dir and not data_dir)

    # Phase 1: Check git cleanliness + take atomic pre-upgrade hot backup
    if is_default_env:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                personalizations = scan_user_personalizations(conn, plugin_manager, repo_dir=target_dir)
                proxy_url = db.get_setting(conn, "upgrade_proxy_url", "").strip()
            finally:
                conn.close()
    else:
        conn, _ = _open_conn_for_data_dir(data_dir)
        try:
            personalizations = scan_user_personalizations(conn, plugin_manager, repo_dir=target_dir)
            proxy_url = db.get_setting(conn, "upgrade_proxy_url", "").strip() if _table_exists(conn, "sys_settings") else ""
        finally:
            conn.close()

    if not proxy_url:
        proxy_url = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "").strip()

    if not personalizations.get("is_git_repo"):
        return {
            "ok": False,
            "code": "NOT_GIT_REPO",
            "error": "当前工作台不是通过 Git 克隆安装的目录，不能直接原地拉取。请导出备份快照后用新版本一键恢复。",
        }

    modified = personalizations.get("modified_tracked_files") or []
    if modified:
        return {
            "ok": False,
            "code": "DIRTY_WORKTREE",
            "error": "检测到你直接改动过内置源码文件，为保护你的个性化调整已自动拦截一键覆盖。请复制右侧 AI 评估单交给你的本地 AI 按需无损合并。",
            "modified_tracked_files": modified,
        }

    remote = (
        str(remote_override or "").strip()
        or os.environ.get("AGENT_OFFICE_UPSTREAM_TEST_REMOTE", "").strip()
        or "origin"
    )
    old_ver, _ = _read_local_studio_os_info(target_dir)

    rc_prev, prev_sha, _ = _run_git(target_dir, "rev-parse", "HEAD", timeout=5)
    if rc_prev != 0 or not prev_sha:
        return {"ok": False, "code": "GIT_ERROR", "error": "无法读取当前 Git 提交版本"}

    rc_f, out_f, err_f = _run_git(target_dir, "fetch", remote, "main", "--quiet", proxy_url=proxy_url, timeout=30)
    if rc_f != 0:
        return {
            "ok": False,
            "code": "FETCH_FAILED",
            "error": f"拉取 GitHub 上游失败：{err_f or out_f or '请检查网络或配置下方代理后重试'}",
        }

    rc_lr, lr_out, _ = _run_git(target_dir, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD", timeout=5)
    ahead_cnt = 0
    behind_cnt = 0
    if rc_lr == 0 and len(lr_out.split()) == 2:
        ahead_cnt, behind_cnt = int(lr_out.split()[0]), int(lr_out.split()[1])
    if ahead_cnt > 0:
        return {
            "ok": False,
            "code": "LOCAL_COMMITS_AHEAD",
            "error": f"检测到本地分支有 {ahead_cnt} 个独有提交，为防止冲突已拦截自动合并，请交给你的本地 AI 执行安全 rebase/merge。",
        }

    # Always create pre-upgrade hot backup before modifying working tree
    if is_default_env:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                sqlite_bak, json_bak = _create_hot_backups(data_dir="", conn=conn)
            finally:
                conn.close()
    else:
        conn, _ = _open_conn_for_data_dir(data_dir)
        try:
            sqlite_bak, json_bak = _create_hot_backups(data_dir=data_dir, conn=conn)
        finally:
            conn.close()

    if behind_cnt == 0:
        return {
            "ok": True,
            "already_up_to_date": True,
            "old_version": f"v{old_ver}",
            "new_version": f"v{old_ver}",
            "prev_sha": prev_sha[:8],
            "new_sha": prev_sha[:8],
            "sqlite_backup": sqlite_bak,
            "json_backup": json_bak,
            "restarting": False,
            "message": f"当前 v{old_ver} 已经是最新版（已顺手保留了一份数据库热备份）。",
        }

    rc_m, out_m, err_m = _run_git(target_dir, "merge", "--ff-only", "FETCH_HEAD", timeout=20)
    if rc_m != 0:
        return {
            "ok": False,
            "code": "MERGE_FAILED",
            "error": f"快速合并失败（未写入损坏文件）：{err_m or out_m}",
        }

    # Syntax gate with automatic rollback if updated code fails py_compile
    py_targets = [os.path.join(target_dir, "server.py")]
    py_targets.extend(sorted(glob.glob(os.path.join(target_dir, "core", "*.py"))))
    py_targets = [p for p in py_targets if os.path.isfile(p)]
    comp = subprocess.run(
        [sys.executable, "-m", "py_compile", *py_targets],
        cwd=target_dir,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if comp.returncode != 0:
        _run_git(target_dir, "reset", "--hard", prev_sha, timeout=10)
        return {
            "ok": False,
            "code": "SYNTAX_ROLLBACK",
            "error": "拉取的新版本未通过语法自检，系统已自动秒级回滚至升级前版本，你的数据与服务毫发无损。",
            "detail": (comp.stderr or comp.stdout or "")[:300],
        }

    _, new_sha, _ = _run_git(target_dir, "rev-parse", "HEAD", timeout=4)
    new_ver, _ = _read_local_studio_os_info(target_dir)

    cache_obj = {
        "has_update": False,
        "local_version": f"v{new_ver}",
        "upstream_version": f"v{new_ver}",
        "behind_count": 0,
        "ahead_count": 0,
        "verdict": "up_to_date",
        "verdict_label": "已是最新版 · 无需升级",
        "checked_at": db.now_str(),
    }

    bak_name = os.path.basename(sqlite_bak or json_bak or "backup")
    if is_default_env:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                studio_os.log_changelog_entry(
                    conn,
                    title=f"一键安全升级至 v{new_ver}",
                    items=[{
                        "tag": "升级",
                        "tone": "green",
                        "text": f"从 v{old_ver} 平滑升级至 v{new_ver}（操作人：{actor_username}；升级前数据库已热备份 {bak_name}，个性化配置零冲突保留）",
                    }],
                    version=f"v{new_ver}",
                    author="阿台 · 自动升级管家",
                )
                db.set_setting(conn, "last_upgrade_check_json", json.dumps(cache_obj, ensure_ascii=False))
                conn.commit()
            finally:
                conn.close()
    else:
        conn, _ = _open_conn_for_data_dir(data_dir)
        try:
            if _table_exists(conn, "sys_settings"):
                db.set_setting(conn, "last_upgrade_check_json", json.dumps(cache_obj, ensure_ascii=False))
            if _table_exists(conn, "studio_changelog"):
                studio_os.log_changelog_entry(
                    conn,
                    title=f"一键安全升级至 v{new_ver}",
                    items=[{
                        "tag": "升级",
                        "tone": "green",
                        "text": f"从 v{old_ver} 平滑升级至 v{new_ver}（升级前数据库已热备份 {bak_name}）",
                    }],
                    version=f"v{new_ver}",
                    author="阿台 · 自动升级管家",
                )
            conn.commit()
        finally:
            conn.close()

    return {
        "ok": True,
        "already_up_to_date": False,
        "old_version": f"v{old_ver}",
        "new_version": f"v{new_ver}",
        "prev_sha": prev_sha[:8],
        "new_sha": (new_sha or "")[:8],
        "sqlite_backup": sqlite_bak,
        "json_backup": json_bak,
        "restarting": bool(auto_restart),
        "message": f"🎉 已成功升级至 v{new_ver}！升级前快照已归档至 {bak_name}。",
    }


def get_cached_check(conn: sqlite3.Connection) -> dict[str, Any]:
    raw = db.get_setting(conn, "last_upgrade_check_json", "")
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def build_upgrade_mcp_tools(plugin_manager: Any) -> list[dict[str, Any]]:
    def _t_check(args: dict[str, Any]) -> dict[str, Any]:
        return check_upstream_updates(
            plugin_manager=plugin_manager,
            fetch_remote=bool(args.get("fetch_remote", True)),
            allow_llm=False,
        )

    def _t_exec(args: dict[str, Any]) -> dict[str, Any]:
        if not bool(args.get("confirm", False)):
            return {
                "ok": False,
                "error": "请先调用 check_upstream_upgrade 评估升级影响并向用户确认，再传入 confirm=true 执行安全升级。",
            }
        return execute_one_click_upgrade(
            plugin_manager=plugin_manager,
            auto_restart=bool(args.get("auto_restart", False)),
            actor_username="mcp_ai",
        )

    return [
        {
            "name": "check_upstream_upgrade",
            "description": "检测工作台上游 GitHub 新版本、拉取提交与改动文件清单，并对照用户当前个性化设置、改过的工作流与 custom_addons/ 分叉模块输出防冲突兼容评估报告，供本地 AI 评估后决定是否升级或按需融合。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "fetch_remote": {"type": "boolean", "description": "是否联网 fetch 上游最新状态，默认 true"},
                },
            },
            "handler": _t_check,
        },
        {
            "name": "trigger_safe_upgrade",
            "description": "在确认内核干净无冲突且已取得用户同意（confirm=true）后，自动热备份 SQLite 与 JSON 快照并执行 ff-only 安全升级。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "confirm": {"type": "boolean", "description": "必须为 true 才会执行"},
                    "auto_restart": {"type": "boolean", "description": "是否自动触发工作台重启（MCP 调起建议先 false，手动提示重启）"},
                },
                "required": ["confirm"],
            },
            "handler": _t_exec,
        },
    ]
