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
    assert 'data-tab="work"' in sb_block and 'data-tab="plugins"' not in sb_block and 'data-tab="byoa"' not in sb_block, "Sidebar should keep only 5 core entries + settings"
    assert 'id="mobileTabbar"' in idx_html and 'id="sidebarBackdrop"' in idx_html and "viewport-fit=cover" in idx_html, "Missing mobile bottom tabbar, backdrop, or viewport-fit=cover"
    with open(os.path.join(ROOT, "web/static/app.js"), "r", encoding="utf-8") as f:
        app_js = f.read()
    assert "chgAddForm" not in app_js, "Changelog modal should remain strictly AI-maintained without manual input form"
    print("[PASS] UI beginner de-jargoning & v3.0.1 responsive 5-item sidebar/changelog clean check OK")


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
        assert "work_counts" in boot0 and boot0["work_counts"]["waiting_you"] == 0, f"Expected clean work_counts in bootstrap: {boot0.get('work_counts')}"
        en_wfs0 = [w["id"] for w in (boot0.get("workflows") or []) if w.get("enabled")]
        assert en_wfs0 == ["wf_meeting_closed_loop"], f"Expected only wf_meeting_closed_loop enabled on fresh DB, got {en_wfs0}"
        print("[PASS] Initial onboarding progress 0/4, clean zero-office & generic wf_meeting_closed_loop preset default OK")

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
        assert wf_run.get("run") and wf_run.get("work_item"), f"Expected run & work_item in run_workflow_dispatch: {wf_run}"
        wk_wf_id = wf_run["work_item"]["id"]
        st_wklist, wk_list = c.req("GET", "/api/work-items")
        assert st_wklist == 200 and any(x["id"] == wk_wf_id for x in wk_list["items"])
        st_wkapp, wk_app = c.req("POST", f"/api/work-items/{wk_wf_id}/action", {"action": "approve", "note": "核对无误放行"})
        assert st_wkapp == 200 and wk_app["ok"]
        if wf_run.get("handoff_ticket"):
            st_tkchk, tk_chk = c.req("GET", "/api/tickets")
            linked_tk = next((t for t in tk_chk["tickets"] if t["id"] == wf_run["handoff_ticket"]["id"]), None)
            assert linked_tk and linked_tk["status"] == "completed", f"Expected linked ticket completed, got {linked_tk}"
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

        # v2.4.0 - v3.0.1 Checks
        st, hlth = c.req("GET", "/api/health")
        assert st == 200 and hlth["version"] == "3.0.1", f"Expected v3.0.1, got {hlth}"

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

        # v2.6.0 Checks: Scoped MCP Keys + Audit Logs, BYOA Nodes + Pull Worker + Guardrails, Drop Box, 24h Auto-Review & Collaborator Accounts
        st_k, sk_res = c.req("POST", "/api/mcp/keys", {"name": "只读测试钥匙", "scopes": ["read"]})
        assert st_k == 200 and sk_res["ok"] and sk_res["raw_token"].startswith("aock_")
        ro_tok = sk_res["raw_token"]
        ro_kid = sk_res["key"]["id"]
        st_r1, r1 = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 31, "method": "tools/call", "params": {"name": "list_digital_employees", "arguments": {}}}, extra_headers={"Authorization": f"Bearer {ro_tok}"})
        assert st_r1 == 200 and "result" in r1
        st_r2, r2 = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 32, "method": "tools/call", "params": {"name": "schedule_add_quick", "arguments": {"text": "不应允许"}}}, extra_headers={"Authorization": f"Bearer {ro_tok}"})
        assert st_r2 == 200 and r2.get("error", {}).get("code") == -32003
        st_ov, mcp_ov = c.req("GET", "/api/mcp/overview")
        assert st_ov == 200 and len(mcp_ov["logs"]) >= 2 and any(lg["status"] == "denied" for lg in mcp_ov["logs"])
        c.req("POST", f"/api/mcp/keys/{ro_kid}/revoke", {})
        st_rev, _ = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 33, "method": "tools/list", "params": {}}, extra_headers={"Authorization": f"Bearer {ro_tok}"})
        assert st_rev == 401
        print("[PASS] Scoped MCP Sub-Keys, Permission Enforcement, Audit Logs & Revoke OK")

        # BYOA Node Registration + Worker Pull + High-Risk Gate + Offline Failover + v2.9.1 Detect & Script Delivery
        det_res = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "byoa_agent.py"), "--detect"],
            check=True,
            capture_output=True,
            text=True,
        )
        det_json = json.loads(det_res.stdout)
        assert det_json["ok"] is True and "recommended_runner" in det_json

        # Unauthenticated /api/byoa/script must return 401; Bearer token must return script source
        try:
            urllib.request.urlopen(f"{BASE_URL}/api/byoa/script", timeout=5)
            raise AssertionError("Unauthenticated /api/byoa/script unexpectedly succeeded")
        except urllib.error.HTTPError as e:
            assert e.code == 401
        scr_req = urllib.request.Request(f"{BASE_URL}/api/byoa/script", headers={"Authorization": f"Bearer {mcp_tok}"})
        with urllib.request.urlopen(scr_req, timeout=5) as sr:
            assert sr.status == 200 and "detect_local_runners" in sr.read().decode("utf-8")

        byoa_cmd_base = [
            sys.executable, os.path.join(ROOT, "scripts", "byoa_agent.py"),
            "--server", BASE_URL, "--token", mcp_tok, "--device-id", "test-mac", "--name", "测试MacMini",
            "--workspace", ROOT, "--runner", "builtin", "--once",
        ]
        subprocess.run(byoa_cmd_base, check=True, capture_output=True, text=True)

        st_d1, d1 = c.req("POST", "/api/byoa/dispatch", {"target_device": "test-mac", "employee": "阿台", "task": "盘点一下根目录脚本文件", "permission_mode": "safe"})
        assert st_d1 == 200 and d1["status"] == "queued"
        subprocess.run(byoa_cmd_base, check=True, capture_output=True, text=True)
        st_bov, bov = c.req("GET", "/api/byoa/overview")
        assert st_bov == 200 and any(x["device_id"] == "test-mac" and x["online"] for x in bov["devices"])
        assert "/api/byoa/script" in bov.get("byoa_ai_setup_prompt", "") and mcp_tok in bov.get("byoa_ai_setup_prompt", "")
        done_dp = next(x for x in bov["dispatches"] if x["id"] == d1["dispatch"]["id"])
        assert done_dp["status"] == "done" and "测试MacMini" in done_dp["output_text"]

        st_d2, d2 = c.req("POST", "/api/byoa/dispatch", {"target_device": "test-mac", "employee": "阿台", "task": "rm -rf 清空数据库"})
        assert st_d2 == 200 and d2["status"] == "pending_approval" and d2["risk_reason"]
        subprocess.run(byoa_cmd_base, check=True, capture_output=True, text=True)
        c.req("POST", f"/api/byoa/dispatches/{d2['dispatch']['id']}/decide", {"approve": True})
        subprocess.run(byoa_cmd_base, check=True, capture_output=True, text=True)
        st_bov2, bov2 = c.req("GET", "/api/byoa/overview")
        done_dp2 = next(x for x in bov2["dispatches"] if x["id"] == d2["dispatch"]["id"])
        assert done_dp2["status"] == "done"

        st_d3, d3 = c.req("POST", "/api/byoa/dispatch", {"target_device": "offline-ghost-pc", "employee": "阿秘", "task": "总结本周重要工作", "allow_failover": True})
        assert st_d3 == 200 and d3["status"] == "done" and d3["actual_route"] == "cloud_failover"
        print("[PASS] BYOA Node Pull-Worker, High-Risk Approval Gate & Cloud Failover OK")

        # Cross-Device File Drop Box (Binary upload + download + MCP tool)
        raw_payload = "# 跨端测试文档\nHello AgentOffice v2.6!".encode("utf-8")
        up_req = urllib.request.Request(
            f"{BASE_URL}/api/inbox/upload?filename=test_note.md&ttl_days=7",
            data=raw_payload,
            headers={"Content-Type": "application/octet-stream", "X-Filename": "test_note.md"},
            method="POST",
        )
        with c.opener.open(up_req, timeout=10) as ur:
            up_res = json.loads(ur.read().decode("utf-8"))
        assert up_res["ok"] and up_res["item"]["filename"] == "test_note.md"
        with c.opener.open(BASE_URL + up_res["item"]["download_url"], timeout=10) as dr:
            assert dr.read() == raw_payload
        st_pull, m_pull = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 34, "method": "tools/call", "params": {"name": "pull_delivered_file", "arguments": {"item_id": up_res["item"]["id"]}}}, extra_headers={"Authorization": f"Bearer {mcp_tok}"})
        assert st_pull == 200 and "Hello AgentOffice v2.6!" in m_pull["result"]["content"][0]["text"]
        print("[PASS] Cross-Device File Drop Box Binary Upload/Download & MCP Tools OK")

        # 24h Event-Gated Auto-Review & Morning Briefing
        st_rev1, rev1 = c.req("POST", "/api/reviews/run", {})
        assert st_rev1 == 200 and rev1["status"] == "completed" and rev1["approved_count"] >= 1
        rvi_id = rev1["items"][0]["id"]
        st_rb, rb_res = c.req("POST", f"/api/reviews/items/{rvi_id}/rollback", {})
        assert st_rb == 200 and rb_res["status"] == "rolled_back"
        st_rev2, rev2 = c.req("POST", "/api/reviews/run", {})
        assert st_rev2 == 200 and rev2["status"] == "skipped_idle"
        st_br, br = c.req("GET", "/api/briefing/morning")
        assert st_br == 200 and br["ok"] and br["speak_text"] and br["inbox_count"] >= 1
        print("[PASS] 24h Event-Gated Auto-Review, Rollback & Morning Voice Briefing OK")

        # Multi-Member Collaborator Account
        st_u1, u1 = c.req("POST", "/api/users", {"username": "partner1", "display_name": "合作同事小张", "password": "pass1234", "role": "member"})
        assert st_u1 == 200 and u1["ok"]
        c2 = Client(BASE_URL)
        st_ul, _ = c2.req("POST", "/api/auth/login", {"username": "partner1", "password": "pass1234"})
        st_um, um = c2.req("GET", "/api/mcp/client-config")
        assert st_ul == 200 and st_um == 200 and um["mcp_token"].startswith("aoc_u_") and um["mcp_token"] != mcp_tok
        print("[PASS] Multi-Member Collaborator Account & Isolated Personal MCP Token OK")

        # v2.7.0 Checks: Upgrade Status, Read-Only MCP Upgrade Assessment & Isolated Git One-Click Upgrade + Conflict Protection
        st_us, us_res = c.req("GET", "/api/upgrade/status")
        assert st_us == 200 and us_res["app_version"] == "v3.0.1" and us_res["personalizations"]["user_memories_count"] >= 1
        st_mc, mc_res = c.req(
            "POST",
            "/mcp",
            {"jsonrpc": "2.0", "id": 35, "method": "tools/call", "params": {"name": "check_upstream_upgrade", "arguments": {"fetch_remote": False}}},
            extra_headers={"Authorization": f"Bearer {mcp_tok}"},
        )
        assert st_mc == 200 and "ai_evaluation" in mc_res["result"]["content"][0]["text"]
        st_up_chk, up_chk = c.req("POST", "/api/upgrade/check", {"fetch_remote": False, "allow_llm": False})
        assert st_up_chk == 200 and up_chk["ok"] and "external_ai_eval_prompt" in up_chk["ai_evaluation"]

        # v2.8.0 Checks: Natural Colleague Dialogue & Ruichi-Style Workflow Edges / SOP / Runs + Loopback Memory
        assert "已启用配套技能" not in d3["output_text"] and "[跨端派活自动兜底]" not in d3["output_text"]
        st_w2, w2_res = c.req("GET", "/api/workflows")
        maker_wf = next(w for w in w2_res["workflows"] if w["id"] == "wf_maker_to_shelf")
        assert len(maker_wf["edges"]) >= 3 and maker_wf["has_loops"] and "## 2." in maker_wf["sop_markdown"]
        st_sop, sop_res = c.req("POST", "/api/workflows/wf_maker_to_shelf/sop", {"sop_markdown": "# 《3D打印改装件》SOP\n\n- 耐温默认 PETG", "change_note": "精简红线"})
        assert st_sop == 200 and sop_res["ok"] and "PETG" in sop_res["workflow"]["sop_markdown"]
        st_run1, run1 = c.req("POST", "/api/workflow-runs", {"workflow_id": "wf_maker_to_shelf", "title": "杯架测试单", "context_note": "PETG小批试产"})
        assert st_run1 == 200 and run1["ok"] and run1["run"]["current_step_index"] == 0
        rid_run = run1["run"]["id"]
        st_adv1, adv1 = c.req("POST", f"/api/workflow-runs/{rid_run}/advance", {"action": "complete"})
        assert st_adv1 == 200 and adv1["run"]["current_step_index"] == 1
        st_rej, rej1 = c.req("POST", f"/api/workflow-runs/{rid_run}/advance", {"action": "reject", "note": "壁厚再加厚 0.5mm"})
        assert st_rej == 200 and rej1["run"]["current_step_index"] == 0 and rej1["captured_encounter"] is not None
        st_mwf, mwf = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 36, "method": "tools/call", "params": {"name": "list_workflow_runs", "arguments": {}}}, extra_headers={"Authorization": f"Bearer {mcp_tok}"})
        assert st_mwf == 200 and "杯架测试单" in mwf["result"]["content"][0]["text"]
        print("[PASS] v2.8.0 Natural Colleague Dialogue, Workflow Canvas Edges/SOP & Runs Loopback OK")

        # v2.9.0 Checks: AI Provider Key Balance Query, Low-Balance Warning, Token Usage Ledger, Cache Invalidation & MCP Tool
        import threading as _th
        from http.server import BaseHTTPRequestHandler as _MockHandler, ThreadingHTTPServer as _MockSrv

        class _MockAiProviderHandler(_MockHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code, obj):
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                auth = self.headers.get("Authorization") or ""
                if self.path == "/deepseek/user/balance":
                    if "lowbalance" in auth:
                        return self._send(200, {"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "5.20", "topped_up_balance": "5.20", "granted_balance": "0.00"}]})
                    return self._send(200, {"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "126.80", "topped_up_balance": "106.80", "granted_balance": "20.00"}]})
                if self.path == "/kimi/v1/users/me/balance":
                    return self._send(200, {"code": 0, "data": {"available_balance": 68.5, "cash_balance": 48.5, "voucher_balance": 20.0}})
                if self.path == "/silicon/v1/user/info":
                    return self._send(200, {"code": 20000, "data": {"totalBalance": "42.00", "chargeBalance": "30.00", "giftBalance": "12.00"}})
                if self.path == "/doubao/api/v3/models":
                    return self._send(200, {"object": "list", "data": [{"id": "doubao-1-5-pro"}, {"id": "doubao-1-5-lite"}]})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length > 0:
                    self.rfile.read(length)
                if self.path == "/deepseek/v1/chat/completions":
                    return self._send(200, {"id": "cmpl_mock", "model": "deepseek-chat", "choices": [{"message": {"role": "assistant", "content": "OK"}}], "usage": {"prompt_tokens": 80, "completion_tokens": 120, "total_tokens": 200}})
                return self._send(404, {"error": "not found"})

        mock_srv = _MockSrv(("127.0.0.1", 0), _MockAiProviderHandler)
        mock_port = mock_srv.server_address[1]
        mock_th = _th.Thread(target=mock_srv.serve_forever, daemon=True)
        mock_th.start()
        try:
            mock_base = f"http://127.0.0.1:{mock_port}"
            st_sv, _ = c.req("POST", "/api/llm/config", {
                "primary_slot": {"provider": "deepseek", "model": "deepseek-chat"},
                "providers": {
                    "deepseek": {"base_url": f"{mock_base}/deepseek/v1", "api_key": "sk-mockok1234567890", "low_balance_cny": "20.00"},
                    "kimi": {"base_url": f"{mock_base}/kimi/v1", "api_key": "sk-kimiok1234567890", "low_balance_cny": "20.00"},
                    "siliconflow": {"base_url": f"{mock_base}/silicon/v1", "api_key": "sk-silok1234567890", "low_balance_cny": "20.00"},
                    "doubao": {"base_url": f"{mock_base}/doubao/api/v3", "api_key": "sk-doubaook12345678", "manual_balance_cny": "15.00", "low_balance_cny": "30.00"},
                },
            })
            assert st_sv == 200
            st_bal, bal_res = c.req("GET", "/api/llm/balances?refresh=1")
            assert st_bal == 200 and bal_res["ok"] and bal_res["configured_count"] >= 4
            by_pid = {it["id"]: it for it in bal_res["items"]}
            assert by_pid["deepseek"]["primary_value"] == "¥126.80" and by_pid["deepseek"]["status"] == "ok"
            assert by_pid["kimi"]["primary_value"] == "¥68.50" and by_pid["kimi"]["status"] == "ok"
            assert by_pid["siliconflow"]["primary_value"] == "¥42.00" and by_pid["siliconflow"]["status"] == "ok"
            assert by_pid["doubao"]["primary_value"] == "参考 ¥15.00" and by_pid["doubao"]["status"] == "low"
            assert bal_res["low_count"] == 1

            st_tst, tst_res = c.req("POST", "/api/llm/test", {"provider": "deepseek"})
            assert st_tst == 200 and tst_res["ok"] and tst_res["balance_preview"]["primary_value"] == "¥126.80"
            st_bal2, bal_res2 = c.req("GET", "/api/llm/balances")
            by_pid2 = {it["id"]: it for it in bal_res2["items"]}
            assert by_pid2["deepseek"]["usage_tokens_total"] >= 200 and "200 Tokens" in by_pid2["deepseek"]["secondary"]

            # Switching DeepSeek key invalidates cache immediately and surfaces low-balance warning
            st_low, _ = c.req("POST", "/api/llm/config", {"providers": {"deepseek": {"api_key": "sk-lowbalance123456"}}})
            assert st_low == 200
            st_bal3, bal_res3 = c.req("GET", "/api/llm/balances")
            by_pid3 = {it["id"]: it for it in bal_res3["items"]}
            assert by_pid3["deepseek"]["primary_value"] == "¥5.20" and by_pid3["deepseek"]["status"] == "low"
            assert bal_res3["primary_balance"]["id"] == "deepseek" and bal_res3["low_count"] == 2

            # Read-only MCP tool check for get_ai_provider_balances
            _, ro_bal_k = c.req("POST", "/api/mcp/keys", {"name": "余额只读", "scopes": ["read"]})
            st_mbal, mbal = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 37, "method": "tools/call", "params": {"name": "get_ai_provider_balances", "arguments": {"refresh": False}}}, extra_headers={"Authorization": f"Bearer {ro_bal_k['raw_token']}"})
            assert st_mbal == 200 and "¥5.20" in mbal["result"]["content"][0]["text"]
            c.req("POST", f"/api/mcp/keys/{ro_bal_k['key']['id']}/revoke", {})

            # v2.10.0 Checks: Unified Chat Engine Catalog, Explicit Cloud Model Override & Offline BYOA Failover
            st_eng, eng_res = c.req("GET", "/api/chat/engines")
            assert st_eng == 200 and eng_res["ok"] and any(d["device_id"] == "test-mac" and d["online"] for d in eng_res["byoa_devices"])
            assert any(m["provider"] == "deepseek" and m["configured"] for m in eng_res["cloud_models"])
            st_cld, cld_res = c.req("POST", "/api/im/send", {"room_id": "grp:all-team", "content": "@阿秘 测试指定云端模型", "engine_mode": "cloud", "provider": "deepseek", "model": "deepseek-chat"})
            assert st_cld == 200 and cld_res["ok"] and cld_res["replies"][0]["meta"]["mode"] == "llm" and "deepseek-chat" in cld_res["replies"][0]["meta"]["engine_label"]
            st_fb, fb_res = c.req("POST", "/api/chat/dispatch", {"content": "@阿秘 测试离线BYOA切云端兜底", "engine_mode": "byoa", "byoa_device_id": "offline-ghost-pc"})
            assert st_fb == 200 and fb_res["ok"] and fb_res["replies"][0]["meta"].get("fallback_reason")
            print("[PASS] v2.10.0 Unified Chat Engine Catalog, Explicit Cloud Model & BYOA Failover OK")

            # v3.0.0 Checks: Work Items Lifecycle, Role-Key Decoupling & Alias Rename, Generic Categories, MCP list_work_items
            st_wc, wc_res = c.req("POST", "/api/work-items", {"title": "核对合同终稿", "brief": "跟进客户盖章回传", "source": "manual"})
            assert st_wc == 200 and wc_res["ok"] and wc_res["work_item"]["status"] == "running"
            wk_man_id = wc_res["work_item"]["id"]
            st_wcmp, wcmp_res = c.req("POST", f"/api/work-items/{wk_man_id}/action", {"action": "complete", "note": "客户已盖章"})
            assert st_wcmp == 200 and wcmp_res["work_item"]["status"] == "done" and wcmp_res["counts"]["done"] >= 1
            st_warc, warc_res = c.req("POST", f"/api/work-items/{wk_man_id}/action", {"action": "archive"})
            assert st_warc == 200 and warc_res["work_item"]["status"] == "archived" and warc_res["counts"]["archived"] >= 1

            st_bt, bt_now = c.req("GET", "/api/bootstrap")
            sec_emp = next((e for e in bt_now["employees"] if e.get("role_key") == "secretary"), None)
            assert sec_emp is not None, "Expected role_key == 'secretary' in bootstrap employees"
            st_ren, ren_res = c.req("PUT", f"/api/employees/{sec_emp['id']}", {"alias": "小林"})
            assert st_ren == 200 and ren_res["ok"] and ren_res["employee"]["alias"] == "小林"
            st_arch_blk, arch_blk = c.req("POST", f"/api/employees/{sec_emp['id']}/archive", {})
            assert st_arch_blk == 400 and not arch_blk["ok"], "Expected core secretary archive blocked even after rename"
            st_bt2, bt_after_ren = c.req("GET", "/api/bootstrap")
            sec_after = next((e for e in bt_after_ren["employees"] if e["id"] == sec_emp["id"]), None)
            assert sec_after and sec_after["role_key"] == "secretary" and sec_after["alias"] == "小林"
            st_ren_bk, _ = c.req("PUT", f"/api/employees/{sec_emp['id']}", {"alias": "阿秘"})
            assert st_ren_bk == 200

            sys.path.insert(0, ROOT)
            from modules.schedule_todos import backend as _sched_be
            assert _sched_be._infer_category("3D打印零件打样") != "造物", "Schedule category must not infer domain-specific 造物"

            st_wftog, wftog = c.req("POST", "/api/workflows/wf_edu_paper/toggle", {"enabled": True})
            assert st_wftog == 200 and wftog["workflow"]["enabled"] is True
            st_wftog2, wftog2 = c.req("POST", "/api/workflows/wf_edu_paper/toggle", {"enabled": False})
            assert st_wftog2 == 200 and wftog2["workflow"]["enabled"] is False

            st_mwk, mwk_res = c.req(
                "POST",
                "/mcp",
                {"jsonrpc": "2.0", "id": 39, "method": "tools/call", "params": {"name": "list_work_items", "arguments": {"status": "done"}}},
                extra_headers={"Authorization": f"Bearer {mcp_tok}"},
            )
            assert st_mwk == 200
            mwk_payload = json.loads(mwk_res["result"]["content"][0]["text"])
            assert mwk_payload["ok"] is True and isinstance(mwk_payload["items"], list)
            print("[PASS] v3.0.0 Work Items Center, Role-Key Decoupling, Generic Categories & MCP list_work_items OK")

            # Clean clear key endpoint restores unconfigured state
            for p_clr in ("deepseek", "kimi", "siliconflow", "doubao"):
                st_clr, clr_res = c.req("POST", "/api/llm/provider/clear-key", {"provider": p_clr})
                assert st_clr == 200 and clr_res["ok"]
            st_bal4, bal_res4 = c.req("GET", "/api/llm/balances")
            assert st_bal4 == 200 and bal_res4["configured_count"] == 0 and bal_res4["low_count"] == 0
        finally:
            mock_srv.shutdown()
            mock_srv.server_close()
        print("[PASS] v2.9.0 AI Provider Balance Query, Token Ledger, Low-Balance Alert & MCP Tool OK")

        # Real isolated temporary git upstream -> downstream clone upgrade simulation
        sys.path.insert(0, ROOT)
        import sqlite3 as _sq
        from core import upgrade_manager as _um

        tmp_git_root = tempfile.mkdtemp(prefix="aoc_upg_git_")
        try:
            up_repo = os.path.join(tmp_git_root, "upstream")
            dn_repo = os.path.join(tmp_git_root, "downstream")
            dn_data = os.path.join(tmp_git_root, "downstream_data")
            os.makedirs(dn_data, exist_ok=True)

            subprocess.run(["git", "clone", "--quiet", ROOT, up_repo], check=True)
            subprocess.run(["git", "-C", up_repo, "checkout", "-B", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", up_repo, "config", "user.email", "ci@example.com"], check=True)
            subprocess.run(["git", "-C", up_repo, "config", "user.name", "CI"], check=True)

            subprocess.run(["git", "clone", "--quiet", up_repo, dn_repo], check=True)
            subprocess.run(["git", "-C", dn_repo, "checkout", "-B", "main"], check=True, capture_output=True)

            # Seed personalized SQLite state in downstream (studio_name + custom workflow + custom memory)
            dn_db_path = os.path.join(dn_data, "agent_office.sqlite3")
            sconn = _sq.connect(dn_db_path)
            sconn.executescript(
                """
                CREATE TABLE sys_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE digital_employees(id TEXT PRIMARY KEY, alias TEXT NOT NULL, template_key TEXT NOT NULL, status TEXT NOT NULL);
                CREATE TABLE cog_memories(id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, active INTEGER NOT NULL, origin TEXT NOT NULL);
                CREATE TABLE emp_skills(id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, origin TEXT NOT NULL);
                CREATE TABLE org_workflows(id TEXT PRIMARY KEY, suite_id TEXT, name TEXT, icon TEXT, summary TEXT, trigger_hint TEXT, steps_json TEXT, enabled INTEGER, version INTEGER, run_count INTEGER, updated_by TEXT, created_at TEXT, updated_at TEXT);
                CREATE TABLE custom_department_suites(id TEXT PRIMARY KEY);
                CREATE TABLE custom_modules(id TEXT PRIMARY KEY, name TEXT, icon TEXT);
                CREATE TABLE studio_changelog(id TEXT PRIMARY KEY, version TEXT, title TEXT, items_json TEXT, author TEXT, created_at TEXT);
                INSERT INTO sys_settings VALUES('studio_name', '老王改装车工作室', '2026-12-15 10:00:00');
                INSERT INTO digital_employees VALUES('emp_1', '阿雕', '', 'active');
                INSERT INTO cog_memories VALUES('mem_1', 'emp_1', 1, 'instance_learned');
                INSERT INTO org_workflows VALUES('wf_custom', 'suite_hq', '老王独门定价流程', '🔀', '', '', '[]', 1, 2, 3, 'user', '2026-12-15 10:00:00', '2026-12-15 10:00:00');
                """
            )
            sconn.commit()
            sconn.close()

            # Simulate upstream releasing v3.9.9
            up_studio_py = os.path.join(up_repo, "core", "studio_os.py")
            with open(up_studio_py, "r", encoding="utf-8") as f:
                src_txt = f.read()
            import re as _re
            src_txt = _re.sub(r'APP_VERSION\s*=\s*"[^"]+"', 'APP_VERSION = "3.9.9"', src_txt, count=1)
            src_txt = src_txt.replace(
                "BUILTIN_RELEASES: list[dict[str, Any]] = [",
                'BUILTIN_RELEASES: list[dict[str, Any]] = [\n    {"version": "v3.9.9", "title": "安全护栏与性能优化", "date": "2026-12-16", "author": "系统内置", "items": [{"tag": "安全", "tone": "green", "text": "优化远端连接稳定性"}]},',
                1,
            )
            with open(up_studio_py, "w", encoding="utf-8") as f:
                f.write(src_txt)
            subprocess.run(["git", "-C", up_repo, "add", "core/studio_os.py"], check=True)
            subprocess.run(["git", "-C", up_repo, "commit", "-m", "chore: simulated upstream v3.9.9"], check=True, capture_output=True)

            # 1) Check upstream detects update + personalization awareness
            sim_chk = _um.check_upstream_updates(fetch_remote=True, allow_llm=False, remote_override=up_repo, repo_dir=dn_repo, data_dir=dn_data)
            assert sim_chk["has_update"] and sim_chk["upstream_version"] == "v3.9.9" and sim_chk["behind_count"] == 1
            assert sim_chk["ai_evaluation"]["verdict"] == "recommend_direct"
            assert "老王改装车工作室" in sim_chk["ai_evaluation"]["external_ai_eval_prompt"]

            # 2) Dirty tracked file blocks blind overwrite
            with open(os.path.join(dn_repo, "README.md"), "a", encoding="utf-8") as f:
                f.write("\n<!-- user tweak -->\n")
            blk_chk = _um.check_upstream_updates(fetch_remote=True, allow_llm=False, remote_override=up_repo, repo_dir=dn_repo, data_dir=dn_data)
            assert blk_chk["ai_evaluation"]["verdict"] == "recommend_selective" and not blk_chk["ai_evaluation"]["safe_for_one_click"]
            blk_exec = _um.execute_one_click_upgrade(auto_restart=False, remote_override=up_repo, repo_dir=dn_repo, data_dir=dn_data)
            assert not blk_exec["ok"] and blk_exec["code"] == "DIRTY_WORKTREE"

            # 3) Clean worktree executes hot backup + ff-only upgrade preserving custom DB rows
            subprocess.run(["git", "-C", dn_repo, "checkout", "--", "README.md"], check=True)
            ok_exec = _um.execute_one_click_upgrade(auto_restart=False, remote_override=up_repo, repo_dir=dn_repo, data_dir=dn_data)
            assert ok_exec["ok"] and ok_exec["new_version"] == "v3.9.9"
            assert os.path.isfile(ok_exec["sqlite_backup"])
            check_conn = _sq.connect(dn_db_path)
            try:
                sname_row = check_conn.execute("SELECT value FROM sys_settings WHERE key='studio_name'").fetchone()
                wf_row = check_conn.execute("SELECT version, name FROM org_workflows WHERE id='wf_custom'").fetchone()
                mem_row = check_conn.execute("SELECT COUNT(*) FROM cog_memories WHERE id='mem_1'").fetchone()
                assert sname_row[0] == "老王改装车工作室" and wf_row[0] == 2 and mem_row[0] == 1
            finally:
                check_conn.close()
        finally:
            shutil.rmtree(tmp_git_root, ignore_errors=True)
        print("[PASS] v2.7.0 Smart Upgrade Assessment, Conflict Protection & Atomic Backup Upgrade OK")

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
