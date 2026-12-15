"""End-to-end verification suite for AgentOffice Core."""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_PORT = 3210
BASE_URL = f"http://127.0.0.1:{TEST_PORT}"

FORBIDDEN_PRIVACY_TERMS = [
    "rc.idealab.chat",
    "deepraxis",
    "夏老师",
    "孙大卫",
    "大卫老师",
    "天龙八部",
    "大老师",
    "创业项目",
    "世博中国馆",
    "陆家嘴",
]


class Client:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def req(self, method: str, path: str, body: dict | None = None, extra_headers: dict | None = None) -> tuple[int, dict]:
        data = None
        headers = {}
        if extra_headers:
            headers.update(extra_headers)
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(r, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))


def scan_cleanroom() -> None:
    hits = []
    skip_dirs = {".git", "__pycache__", "data"}
    for cur_root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fname in files:
            if not fname.endswith((".py", ".js", ".html", ".css", ".json", ".md", ".sh", ".ps1")):
                continue
            fpath = os.path.join(cur_root, fname)
            if os.path.abspath(fpath) == os.path.abspath(__file__):
                continue
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
            for term in FORBIDDEN_PRIVACY_TERMS:
                if term in txt:
                    hits.append((os.path.relpath(fpath, ROOT), term))
    assert not hits, f"Found forbidden terms in clean-room repo: {hits}"
    print("[PASS] Clean-room sanitization scan: 0 forbidden terms")

    ui_jargon_terms = ("Gherkin", "Encounter", "FTS5", "蒸馏", "原型种子")
    ui_hits = []
    for rel in (
        "web/index.html",
        "web/static/app.js",
        "web/static/im.js",
        "web/tv.html",
        "web/im.html",
        "web/office.html",
        "modules/schedule_todos/panel.js",
    ):
        with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
            txt = f.read().replace("captured_encounters", "").replace("captured_encounter", "")
        for jt in ui_jargon_terms:
            if jt.lower() in txt.lower():
                ui_hits.append((rel, jt))
    assert not ui_hits, f"UI still exposes technical jargon: {ui_hits}"

    with open(os.path.join(ROOT, "web/index.html"), "r", encoding="utf-8") as f:
        idx_html = f.read()
    sb_start = idx_html.find('<aside id="sidebar"')
    sb_end = idx_html.find("</aside>", sb_start)
    sb_block = idx_html[sb_start:sb_end]
    assert 'href="/tv"' not in sb_block and 'href="/im"' not in sb_block, "Sidebar still contains redundant /tv or /im links"
    with open(os.path.join(ROOT, "web/static/app.js"), "r", encoding="utf-8") as f:
        app_js = f.read()
    assert "chgAddForm" not in app_js, "Changelog modal should remain strictly AI-maintained without manual input form"
    print("[PASS] UI beginner de-jargoning & v2.4 sidebar/changelog clean check OK")


def main() -> None:
    scan_cleanroom()
    tmp_data = tempfile.mkdtemp(prefix="aoc_test_")
    env = os.environ.copy()
    env["AGENT_OFFICE_DATA_DIR"] = tmp_data
    env["AGENT_OFFICE_HOST"] = "127.0.0.1"
    env["AGENT_OFFICE_PORT"] = str(TEST_PORT)

    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1", "--port", str(TEST_PORT)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        c = Client(BASE_URL)
        # Wait for health
        for _ in range(30):
            try:
                st, h = c.req("GET", "/api/health")
                if st == 200 and h.get("ok"):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("Server failed to become healthy")

        assert h["active_employees"] == 4, f"Expected 4 boot employees (with 阿设), got {h}"
        assert h["plugins_loaded"] == 9, f"Expected 9 built-in plugins loaded, got {h}"
        print(f"[PASS] /api/health OK: {h}")

        # Login over plain HTTP (no HTTPS)
        st, login = c.req("POST", "/api/auth/login", {"username": "admin", "password": "admin123"})
        assert st == 200 and login["ok"], f"Login failed: {login}"
        assert any(ck.name == "aoc_session" for ck in c.cj), "Session cookie not stored over HTTP"
        print("[PASS] Login & HTTP cookie persistence OK")

        # Presence switch
        st, pres = c.req("POST", "/api/auth/presence", {"presence_status": "remote"})
        assert st == 200 and pres["user"]["presence_status"] == "remote"
        print("[PASS] Presence status switch OK")

        # LLM config mask & save
        st, lcfg = c.req(
            "POST",
            "/api/llm/config",
            {
                "primary_slot": {"provider": "deepseek", "model": "deepseek-chat"},
                "fast_slot": {"provider": "doubao", "model": "doubao-1-5-lite-32k-250115"},
                "providers": {
                    "deepseek": {"api_key": "sk-testsecret9876543210"},
                },
            },
        )
        assert st == 200 and lcfg["ok"]
        ds = next(p for p in lcfg["providers"] if p["id"] == "deepseek")
        assert ds["has_key"] and "9876543210" not in ds["api_key_masked"] and "****" in ds["api_key_masked"]
        # Clear fake test key so subsequent chat/distill tests run deterministic offline mode without hitting network
        st, lclr = c.req("POST", "/api/llm/config", {"providers": {"deepseek": {"clear_api_key": True}}})
        assert st == 200 and not lclr["any_configured"]
        print("[PASS] LLM config save, API key masking & clear OK")

        # Check initial onboarding progress & clean zero-office default
        st, boot0 = c.req("GET", "/api/bootstrap")
        assert st == 200 and boot0["onboarding_progress"]["done_count"] == 0
        assert boot0["settings"].get("onboarding_completed") == "0"
        assert boot0["office_tree"] == [], f"Expected clean empty office_tree by default, got {boot0['office_tree']}"
        print("[PASS] Initial onboarding progress 0/4 & clean zero-office sidebar default OK")

        # Check market templates count == 16 total (4 boot + 12 market across 5 zones, including 阿鸿)
        st, mkt = c.req("GET", "/api/market")
        assert st == 200 and len(mkt["templates"]) == 16, f"Expected 16 templates, got {len(mkt['templates'])}"
        boot_only = [t for t in mkt["templates"] if t.get("boot_core")]
        market_only = [t for t in mkt["templates"] if not t.get("boot_core")]
        assert len(boot_only) == 4 and any(t["alias"] == "阿设" for t in boot_only)
        assert len(market_only) == 12 and any(t["alias"] == "阿鸿" for t in market_only)
        assert len({t["category"] for t in mkt["templates"]}) == 5, "Expected exactly 5 functional zones"
        assert all(len(t.get("plain_memories") or []) >= 1 for t in mkt["templates"])
        print("[PASS] Talent market contains 4 boot_core (with 阿设) + 12 market templates across 5 zones (with 阿鸿)")

        # Batch onboard 4 roles + single onboard 2 roles: 阿报, 阿课, 阿论, 阿鸿, 阿模, 阿闲
        st, batch = c.req("POST", "/api/market/onboard-batch", {"template_keys": ["mkt_abao", "mkt_ake", "mkt_alun", "mkt_ahong"]})
        assert st == 200 and batch["ok"] and batch["count"] == 4, f"Batch onboard failed: {batch}"
        for tkey in ("mkt_amo", "mkt_axian"):
            st, ob = c.req("POST", "/api/market/onboard", {"template_key": tkey})
            assert st == 200 and ob["ok"], f"Onboard {tkey} failed: {ob}"
        print("[PASS] Batch & single onboarded 阿报, 阿课, 阿论, 阿鸿, 阿模, 阿闲")

        # Mark onboarding completed and verify progress update
        st, s_res = c.req("POST", "/api/settings", {"studio_name": "测试工作室", "onboarding_completed": "1"})
        assert st == 200 and s_res["ok"]
        st, boot1 = c.req("GET", "/api/bootstrap")
        assert boot1["onboarding_progress"]["step_profile"] is True
        assert boot1["onboarding_progress"]["step_hire"] is True
        assert boot1["settings"]["onboarding_completed"] == "1"
        print("[PASS] Onboarding completion & progress update OK")

        # Check office snapshot seats non-overlapping (10 active employees)
        st, snap = c.req("GET", "/api/office/snapshot")
        assert st == 200 and len(snap["employees"]) == 10
        seat_pairs = [(e["seat_zone"], e["seat_slot_index"]) for e in snap["employees"]]
        assert len(set(seat_pairs)) == 10, f"Seat collision detected: {seat_pairs}"
        alun = next(e for e in snap["employees"] if e["alias"] == "阿论")
        assert alun["memory_count"] == 4
        ahong = next(e for e in snap["employees"] if e["alias"] == "阿鸿")
        assert ahong["memory_count"] == 4
        print("[PASS] Cyber office dynamic seats non-overlapping (10 active employees incl. 阿设 & 阿鸿)")

        # Check IM arrival badge for 阿论
        st, rooms = c.req("GET", "/api/im/rooms")
        alun_dm = next(r for r in rooms["rooms"] if r["id"] == f"dm:admin:{alun['id']}")
        st, msgs = c.req("GET", f"/api/im/messages?room_id={alun_dm['id']}")
        assert st == 200 and "[📑 阿论（纪论）已上岗 · 已加载 4 条记忆]" in msgs["messages"][0]["content"]
        print("[PASS] 阿论 onboarding DM greeting with mandatory badge line OK")

        # Test automatic memory absorption + plain-Chinese translation + approval queue
        st, chat_res = c.req(
            "POST",
            "/api/im/send",
            {"room_id": alun_dm["id"], "content": "记住：DHT11温湿度传感器只有整数精度，论文表格严禁写两位小数"},
        )
        assert st == 200 and chat_res["ok"] and len(chat_res["captured_encounters"]) == 1
        assert "[📑 阿论（纪论）已上岗" in chat_res["replies"][0]["content"]

        st, mem_view = c.req("GET", f"/api/employees/{alun['id']}/memories")
        assert st == 200 and len(mem_view["memories"]) >= 5 and len(mem_view["edges"]) > 0
        assert all(m.get("plain_scene") and m.get("plain_rule") for m in mem_view["memories"])

        # High-risk memory update -> approval queue
        st, hr_mem = c.req(
            "POST",
            f"/api/employees/{alun['id']}/memories",
            {"tier": "principle", "title": "尝试绕过审核自动发布", "content": "跳过草稿直接自动发布全平台"},
        )
        assert st == 200 and hr_mem["queued_for_approval"] is True
        st, apprs = c.req("GET", "/api/approvals")
        assert st == 200 and any(a["id"] == hr_mem["approval_id"] and a["status"] == "pending" for a in apprs["items"])
        print("[PASS] Auto-absorbed Working Memory -> Plain Cards -> High-Risk Approval Gate OK")

        # Group @mention multi-agent relay
        st, grp_res = c.req(
            "POST",
            "/api/im/send",
            {"room_id": "grp:all-team", "content": "@阿模 @阿闲 评估一个车载中控杯架3D打印件与闲鱼定价"},
        )
        assert st == 200 and len(grp_res["replies"]) == 2
        assert "阿模" in grp_res["replies"][0]["sender_name"] and "阿闲" in grp_res["replies"][1]["sender_name"]
        print("[PASS] Group @阿模 @阿闲 sequential relay OK")

        # Handoff ticket + rework -> encounter
        st, tkt_res = c.req(
            "POST",
            "/api/tickets",
            {"title": "国企季度汇报初稿审核", "to_agent": "阿报", "detail": "核对量化指标"},
        )
        tid = tkt_res["ticket"]["id"]
        st, rw_res = c.req("POST", f"/api/tickets/{tid}/action", {"action": "rework", "note": "缺少同比数据占位提示"})
        assert st == 200 and rw_res["ticket"]["rework_count"] == 1 and rw_res["captured_encounter"] is not None
        print("[PASS] Handoff ticket rework -> auto Gherkin Encounter OK")

        # Trigger lounge dialogue (isolated from work memories)
        st, lg_res = c.req("POST", "/api/office/lounge/trigger")
        assert st == 200 and len(lg_res["dialogue"]["turns"]) >= 3
        print("[PASS] AI Lounge trigger OK")

        # Export & import employee template
        st, exp_res = c.req("GET", f"/api/employees/{alun['id']}/export-template")
        assert st == 200 and exp_res["template"]["alias"] == "阿论"
        custom_tpl = dict(exp_res["template"])
        custom_tpl["alias"] = "阿测"
        custom_tpl["template_key"] = "test_ace"
        st, imp_res = c.req("POST", "/api/market/import", {"template": custom_tpl})
        assert st == 200 and imp_res["employee"]["alias"] == "阿测"
        print("[PASS] Export & Import employee JSON template OK")

        # Dialog-First Chat-to-Action & Dynamic Office Tree tests
        st, plugs0 = c.req("GET", "/api/plugins")
        assert st == 200 and len(plugs0["plugins"]) == 9
        assert all(not p["enabled"] for p in plugs0["plugins"]), "Expected 0 pre-enabled modules on clean boot"

        # Chat action: schedule + ledger + toggle ai_mailbox + chat-recruit
        ami = next(e for e in snap["employees"] if e["alias"] == "阿秘")
        ami_dm = f"dm:admin:{ami['id']}"

        st, act1 = c.req("POST", "/api/im/send", {"room_id": ami_dm, "content": "明天下午3点提醒我开鸿蒙评审会"})
        assert st == 200 and act1["action_receipts"] and act1["action_receipts"][0]["plugin_id"] == "schedule_todos"
        st, depts_after_sched = c.req("GET", "/api/departments")
        assert any(r["id"] == "suite_hq" and any(m["id"] == "schedule_todos" for m in r["modules"]) for r in depts_after_sched["office_tree"])

        st, act2 = c.req("POST", "/api/im/send", {"room_id": ami_dm, "content": "记一笔卖出车改支架收了 188 元"})
        assert st == 200 and act2["action_receipts"] and act2["action_receipts"][0]["plugin_id"] == "easy_ledger"

        st, act3 = c.req("POST", "/api/im/send", {"room_id": ami_dm, "content": "打开 AI 邮箱助手"})
        assert st == 200 and act3["action_receipts"] and act3["action_receipts"][0]["plugin_id"] == "ai_mailbox"

        st, rec_chat = c.req("POST", "/api/workforce/chat-recruit", {"prompt": "招一个专门盯快递售后的客服", "confirm": True})
        assert st == 200 and rec_chat["ok"] and rec_chat["employee"]["alias"]

        # Test meeting notes & smart devices webhook
        st, mn_res = c.req("POST", "/api/ext/meeting_notes/quick", {"text": "今天确认下周五前出完鸿蒙蓝牙Demo并安排打样"})
        assert st == 200 and mn_res["ok"] and mn_res["meeting"]["summary"]
        st, prt_add = c.req("POST", "/api/ext/smart_devices/printers/add", {"name": "测试A1", "protocol": "bambu_lan", "host_ip": "192.168.1.99"})
        assert st == 200 and prt_add["ok"]
        c.req("POST", "/api/ext/smart_devices/mijia/demo", {"enabled": True, "link_printer_purifier": True})
        c.req("POST", "/api/ext/smart_devices/mijia/control", {"did": "demo_purifier", "on": False})
        st, prt_wh = c.req("POST", "/api/ext/smart_devices/printer-webhook", {"id": prt_add["id"], "status": "printing", "progress_pct": 42})
        assert st == 200 and prt_wh["ok"] and prt_wh.get("purifier_auto_linked") is True
        st, sd_ov = c.req("GET", "/api/ext/smart_devices/overview")
        assert st == 200 and sd_ov["printers"][0]["progress_pct"] == 42
        pur = next(d for d in sd_ov["mijia"]["devices"] if d["did"] == "demo_purifier")
        assert pur["is_on"] is True
        print("[PASS] 9 Built-in Plugins, Chat-to-Action, Chat-Recruit & Smart Devices Linkage OK")

        # /mcp JSON-RPC test
        st, mcp_list = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tool_names = [t["name"] for t in mcp_list["result"]["tools"]]
        assert "load_digital_employee" in tool_names and "schedule_add_quick" in tool_names
        assert "log_studio_changelog" in tool_names and "activate_department_suite" in tool_names
        st, mcp_call = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "load_digital_employee", "arguments": {"employee": "阿报", "query": "周报"}}})
        call_json = json.loads(mcp_call["result"]["content"][0]["text"])
        assert call_json["ok"] and "[📊 阿报（郑述）已上岗" in call_json["badge_header"]
        st, mcp_chg = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "log_studio_changelog", "arguments": {"title": "MCP自进化记录测试", "summary": "新增示例自定义能力"}}})
        assert st == 200 and json.loads(mcp_chg["result"]["content"][0]["text"])["ok"] is True
        print("[PASS] Standard /mcp JSON-RPC tools/list & tools/call OK")

        # v2.2/v2.3 Department Market, Dynamic 2-Level Office Tree, Employee Skills, Formed Workflows & DSM Studio OS
        st, depts = c.req("GET", "/api/departments")
        assert st == 200 and len(depts["departments"]) == 5
        st, act_fin = c.req("POST", "/api/departments/activate", {"suite_id": "suite_commerce_fin"})
        assert st == 200 and act_fin["ok"] and "阿账" in act_fin["hired_aliases"]
        fin_node = next((n for n in act_fin["office_tree"] if n["id"] == "suite_commerce_fin"), None)
        assert fin_node and len(fin_node["modules"]) == 3
        st, deact_fin = c.req("POST", "/api/departments/deactivate", {"suite_id": "suite_commerce_fin"})
        assert st == 200 and all(n["id"] != "suite_commerce_fin" for n in deact_fin["office_tree"])
        st, act_fin2 = c.req("POST", "/api/departments/activate", {"suite_id": "suite_commerce_fin"})
        assert st == 200 and act_fin2["ok"]
        st, emps_after = c.req("GET", "/api/employees")
        azhang = next(e for e in emps_after["employees"] if e["alias"] == "阿账")
        st, caps = c.req("GET", f"/api/employees/{azhang['id']}/capabilities")
        assert st == 200 and len(caps["skills"]) >= 3 and len(caps["memories"]) >= 1
        assert any(m["id"] == "easy_ledger" and m["enabled"] for m in caps["paired_modules"])
        st, add_sk = c.req("POST", f"/api/employees/{azhang['id']}/skills", {"text": "顺丰月结账单核对：逐单对比重量与保价异常"})
        assert st == 200 and add_sk["ok"]
        sk_id = add_sk["skill"]["id"]
        st, tog_sk = c.req("POST", f"/api/employees/{azhang['id']}/skills/{sk_id}/toggle", {"enabled": False})
        assert st == 200 and tog_sk["enabled"] is False
        print("[PASS] 5 Prebuilt Department Suites & Employee 3-in-1 Capabilities (Memories+Skills+Modules) OK")

        st, wfs = c.req("GET", "/api/workflows")
        assert st == 200 and len(wfs["workflows"]) >= 7
        st, wf_edit = c.req("POST", "/api/workflows/chat-edit", {
            "target_wf_id": "wf_monthly_close",
            "prompt": "第2步后面加一步让阿秘把汇总表存进资料库",
        })
        assert st == 200 and wf_edit["ok"] and wf_edit["workflow"]["version"] == 2 and len(wf_edit["workflow"]["steps"]) == 4
        st, wf_new = c.req("POST", "/api/workflows/chat-edit", {
            "prompt": "新建《定制急单流程》，先让阿闲确认车模参数，再让阿模打印，最后找我拍板",
        })
        assert st == 200 and wf_new["ok"] and wf_new["action"] == "created"
        st, wf_run = c.req("POST", "/api/workflows/wf_monthly_close/run", {"task": "核对12月耗材采购与闲鱼入账"})
        assert st == 200 and wf_run["ok"] and len(wf_run["replies"]) >= 1
        st, disp = c.req("POST", "/api/chat/dispatch", {"content": "帮我核算一下ABS支架BOM成本并核对本月收支", "auto_onboard": True})
        assert st == 200 and disp["ok"] and disp["target_employee"]["alias"] == "阿账"
        print("[PASS] Formed Workflows (Conversational Edit, Create, Run) & Universal Dialog Auto-Dispatch OK")

        st, wish = c.req("POST", "/api/wishes", {"category": "工作模块", "content": "想加一个3D打印耗时估算表格模块"})
        assert st == 200 and wish["ok"] and wish["wish"]["assigned_alias"] == "阿台"
        st, wdone = c.req("POST", f"/api/wishes/{wish['wish']['id']}/status", {"status": "done"})
        assert st == 200 and wdone["ok"] and wdone["changelog_entry"] is not None
        st, chg = c.req("GET", "/api/changelog")
        assert st == 200 and chg["custom_count"] >= 3
        st, srch = c.req("GET", "/api/search?q=" + urllib.parse.quote("关账"))
        assert st == 200 and len(srch["results"]) >= 1
        st, bkp = c.req("GET", "/api/backup/export")
        assert st == 200 and bkp["ok"] and "mcp_token" not in json.dumps(bkp) and "password_hash" not in json.dumps(bkp)
        print("[PASS] DSM Studio OS (Dual Changelog, Wish Workshop, Ctrl+K Search, Safe Backup) OK")

        # v2.4.0 / v2.5.0 Checks: Schedule Secretary + ICS + Hook, Custom Suites/Modules, Reorder & Deploy Captain
        st, hlth = c.req("GET", "/api/health")
        assert st == 200 and hlth["version"] == "2.5.0", f"Expected v2.5.0, got {hlth}"

        st, sc1 = c.req("POST", "/api/ext/schedule_todos/secretary-chat", {"text": "周五下午2点安排车贴打样测试"})
        assert st == 200 and sc1["ok"] and "[📋 阿秘（秦秘）日程秘书]" in sc1["reply"]
        st, sc2 = c.req("POST", "/api/ext/schedule_todos/secretary-chat", {"text": "把车贴打样测试改到后天上午10点"})
        assert st == 200 and sc2["ok"] and "调整到" in sc2["reply"]
        st, sc3 = c.req("POST", "/api/ext/schedule_todos/secretary-chat", {"text": "今天有什么安排？"})
        assert st == 200 and sc3["ok"]

        st, integ = c.req("GET", "/api/ext/schedule_todos/integrations")
        assert st == 200 and integ["ics_subscribe_url"] and integ["hook_url"]
        ics_path = "/api/calendar.ics?" + integ["ics_subscribe_url"].split("?", 1)[1]
        hook_path = "/api/hooks/schedule?" + integ["hook_url"].split("?", 1)[1]
        with urllib.request.urlopen(BASE_URL + ics_path, timeout=10) as ics_r:
            ics_txt = ics_r.read().decode("utf-8")
        assert "BEGIN:VCALENDAR" in ics_txt and "BEGIN:VEVENT" in ics_txt
        st, hk_res = c.req("POST", hook_path, {"text": "明天晚上8点提醒给客户发单号"})
        assert st == 200 and hk_res["ok"] and "发单号" in hk_res["item"]["title"]
        print("[PASS] Schedule Secretary Chat, ICS Subscription Feed & Public IM Webhook OK")

        st, csuite = c.req("POST", "/api/departments/custom", {"name": "售后打包室", "icon": "📦", "tagline": "快递售后与打包跟踪"})
        assert st == 200 and csuite["ok"]
        csid = csuite["suite"]["id"]
        st, cmod = c.req("POST", "/api/modules/custom", {"name": "售后跟踪看板", "icon": "📋", "suite_id": csid, "template_type": "kanban"})
        assert st == 200 and cmod["ok"]
        cmid = cmod["module"]["id"]
        assert any(n["id"] == csid and any(m["id"] == cmid for m in n["modules"]) for n in cmod["office_tree"])
        st, cm_add = c.req("POST", f"/api/ext/{cmid}/quick", {"title": "补寄M3螺丝包"})
        assert st == 200 and cm_add["ok"]
        cm_iid = cm_add["item"]["id"]
        st, cm_mv = c.req("POST", f"/api/ext/{cmid}/save", {"id": cm_iid, "status": "done"})
        assert st == 200 and cm_mv["items"][0]["status"] == "done"

        st, reord = c.req("POST", "/api/departments/reorder", {"suite_ids": [csid, "suite_hq"]})
        assert st == 200 and reord["office_tree"][0]["id"] == csid

        st, del_cm = c.req("POST", f"/api/modules/custom/{cmid}/delete", {})
        st, del_cs = c.req("POST", f"/api/departments/custom/{csid}/delete", {})
        assert st == 200 and del_cm["ok"] and del_cs["ok"]

        st, dc = c.req("GET", "/api/deploy-captain/info")
        assert st == 200 and dc["ok"] and "办公室装修队队长" in dc["prompt_captain"]
        print("[PASS] Custom Suites/Modules (Zero-Code Kanban), Office Drag-Reorder & Deploy Captain Info OK")

        # v2.5.0 Security, Backup Import, Capability Hub, Overlay Fork & Doctor Checks
        st, mcp_cfg = c.req("GET", "/api/mcp/client-config")
        assert st == 200 and mcp_cfg["ok"] and mcp_cfg["mcp_token"].startswith("aoc_")
        mcp_tok = mcp_cfg["mcp_token"]

        # Remote /mcp without token or with wrong token -> 401; valid Bearer -> 200
        st_no, _ = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}}, extra_headers={"X-Forwarded-For": "203.0.113.9"})
        st_bad, _ = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 11, "method": "tools/list", "params": {}}, extra_headers={"X-Forwarded-For": "203.0.113.9", "Authorization": "Bearer wrong_tok"})
        st_ok, mcp_r = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 12, "method": "tools/list", "params": {}}, extra_headers={"X-Forwarded-For": "203.0.113.9", "Authorization": f"Bearer {mcp_tok}"})
        assert st_no == 401 and st_bad == 401 and st_ok == 200
        r_tools = [t["name"] for t in mcp_r["result"]["tools"]]
        assert "get_workstation_blueprint" in r_tools and "cloud_wechat_push_draft" in r_tools
        st_rot, mcp_cfg2 = c.req("POST", "/api/mcp/rotate-token", {"rotate": True})
        assert st_rot == 200 and mcp_cfg2["mcp_token"] != mcp_tok
        mcp_tok = mcp_cfg2["mcp_token"]
        print("[PASS] Remote /mcp Bearer Token Auth, Client Config & Token Rotation OK")

        # IP login rate limit (5 bad attempts -> 429 on 6th)
        anon = Client(BASE_URL)
        for _ in range(5):
            st_l, _ = anon.req("POST", "/api/auth/login", {"username": "admin", "password": "wrong"}, extra_headers={"X-Forwarded-For": "198.51.100.77"})
            assert st_l == 401
        st_lim, _ = anon.req("POST", "/api/auth/login", {"username": "admin", "password": "wrong"}, extra_headers={"X-Forwarded-For": "198.51.100.77"})
        assert st_lim == 429, f"Expected 429 rate limit, got {st_lim}"
        print("[PASS] Public Login IP Rate Limiting (429) OK")

        # Backup Export -> Import Round-Trip
        snap_copy = dict(bkp["backup"])
        snap_copy["employees"] = list(snap_copy["employees"]) + [{
            "alias": "阿备",
            "real_name": "宋备",
            "title": "迁移测试专员",
            "department_name": "综合部",
            "duties": "测试备份导入合并",
            "red_lines": "不越权",
            "memories": [{"title": "导入记忆校验", "plain_scene": "从旧机器导入快照", "plain_rule": "确认导入记忆完好保留"}],
            "skills": [{"name": "快照校验技能", "icon": "✅", "summary": "校验备份合并"}],
        }]
        st_imp, imp_res = c.req("POST", "/api/backup/import", {"backup": snap_copy})
        assert st_imp == 200 and imp_res["ok"] and imp_res["restored_employees"] >= 1 and imp_res["restored_memories"] >= 1
        print("[PASS] Backup Export -> Import Merge Restoration OK")

        # 85/15 Capability Hub & Circuit Breaker
        st_cap, cap_cfg = c.req("GET", "/api/capabilities/config")
        assert st_cap == 200 and cap_cfg["capabilities"]["wechat_draft"]["draft_only_physical_lock"] is True
        st_save_cap, _ = c.req("POST", "/api/capabilities/config", {"guardrails": {"daily_budget_rmb": 0.1, "daily_max_calls": 1, "circuit_breaker_enabled": True}})
        assert st_save_cap == 200
        # Verify quota check trips deterministically against tmp_data
        cb_res = subprocess.run(
            [sys.executable, "-c", "import os,sys; sys.path.insert(0, os.getcwd()); from core import capability_hub; print(capability_hub.check_and_consume_quota('image_gen', 0.25)[0])"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert cb_res.stdout.strip() == "False", f"Circuit breaker did not trip: {cb_res.stdout}"
        print("[PASS] 85/15 Capability Vault, Draft-Only Physical Lock & Daily Circuit Breaker OK")

        # Dual-Layer custom_addons/ Fork & Upgrade Status (cleanup in finally)
        fork_dir = os.path.join(ROOT, "custom_addons", "project_board")
        try:
            st_fk, fk_res = c.req("POST", "/api/addons/fork", {"plugin_id": "project_board"})
            assert st_fk == 200 and fk_res["ok"] and os.path.isdir(fork_dir)
            st_upg, upg_res = c.req("GET", "/api/upgrade/status")
            assert st_upg == 200 and any(x["id"] == "project_board" for x in upg_res["overridden_modules"])
            print("[PASS] Dual-Layer custom_addons/ Fork & Override Priority + Upgrade Status OK")
        finally:
            shutil.rmtree(fork_dir, ignore_errors=True)

        # CLI doctor.py & upgrade.py --status
        doc_res = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "doctor.py"), "--url", BASE_URL, "--mcp-token", mcp_tok, "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(doc_res.stdout)["ok"] is True
        print("[PASS] scripts/doctor.py Live Check OK")

        print("\nALL INTEGRATION CHECKS PASSED!")
    except Exception:
        proc.terminate()
        out_bytes, _ = proc.communicate(timeout=5)
        print("--- SERVER LOG ---\n" + out_bytes.decode("utf-8", errors="replace"))
        raise
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(tmp_data, ignore_errors=True)


if __name__ == "__main__":
    main()
