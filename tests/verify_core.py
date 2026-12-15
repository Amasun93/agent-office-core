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

    def req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = None
        headers = {}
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

        assert h["active_employees"] == 3, f"Expected 3 boot employees, got {h}"
        assert h["plugins_loaded"] >= 1, "Expected quick_notes plugin loaded"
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

        # Check initial onboarding progress
        st, boot0 = c.req("GET", "/api/bootstrap")
        assert st == 200 and boot0["onboarding_progress"]["done_count"] == 0
        assert boot0["settings"].get("onboarding_completed") == "0"
        print("[PASS] Initial onboarding progress 0/4 OK")

        # Check market templates count == 14 total (3 boot + 11 market)
        st, mkt = c.req("GET", "/api/market")
        assert st == 200 and len(mkt["templates"]) == 14, f"Expected 14 templates, got {len(mkt['templates'])}"
        market_only = [t for t in mkt["templates"] if not t.get("boot_core")]
        assert len(market_only) == 11
        print("[PASS] Talent market contains 3 boot_core + 11 market templates")

        # Batch onboard 3 roles + single onboard 2 roles: 阿报, 阿课, 阿论, 阿模, 阿闲
        st, batch = c.req("POST", "/api/market/onboard-batch", {"template_keys": ["mkt_abao", "mkt_ake", "mkt_alun"]})
        assert st == 200 and batch["ok"] and batch["count"] == 3, f"Batch onboard failed: {batch}"
        for tkey in ("mkt_amo", "mkt_axian"):
            st, ob = c.req("POST", "/api/market/onboard", {"template_key": tkey})
            assert st == 200 and ob["ok"], f"Onboard {tkey} failed: {ob}"
        print("[PASS] Batch & single onboarded 阿报, 阿课, 阿论, 阿模, 阿闲")

        # Mark onboarding completed and verify progress update
        st, s_res = c.req("POST", "/api/settings", {"studio_name": "测试工作室", "onboarding_completed": "1"})
        assert st == 200 and s_res["ok"]
        st, boot1 = c.req("GET", "/api/bootstrap")
        assert boot1["onboarding_progress"]["step_profile"] is True
        assert boot1["onboarding_progress"]["step_hire"] is True
        assert boot1["settings"]["onboarding_completed"] == "1"
        print("[PASS] Onboarding completion & progress update OK")

        # Check office snapshot seats non-overlapping
        st, snap = c.req("GET", "/api/office/snapshot")
        assert st == 200 and len(snap["employees"]) == 8
        seat_pairs = [(e["seat_zone"], e["seat_slot_index"]) for e in snap["employees"]]
        assert len(set(seat_pairs)) == 8, f"Seat collision detected: {seat_pairs}"
        alun = next(e for e in snap["employees"] if e["alias"] == "阿论")
        assert alun["memory_count"] == 4
        print("[PASS] Cyber office dynamic seats non-overlapping (8 active employees)")

        # Check IM arrival badge for 阿论
        st, rooms = c.req("GET", "/api/im/rooms")
        alun_dm = next(r for r in rooms["rooms"] if r["id"] == f"dm:admin:{alun['id']}")
        st, msgs = c.req("GET", f"/api/im/messages?room_id={alun_dm['id']}")
        assert st == 200 and "[📑 阿论（纪论）已上岗 · 已加载 4 条记忆]" in msgs["messages"][0]["content"]
        print("[PASS] 阿论 onboarding DM greeting with mandatory badge line OK")

        # Test Gherkin capture -> distill -> recall -> approval queue
        st, chat_res = c.req(
            "POST",
            "/api/im/send",
            {"room_id": alun_dm["id"], "content": "记住：DHT11温湿度传感器只有整数精度，论文表格严禁写两位小数"},
        )
        assert st == 200 and chat_res["ok"] and len(chat_res["captured_encounters"]) == 1
        assert "[📑 阿论（纪论）已上岗" in chat_res["replies"][0]["content"]

        st, ref_res = c.req("POST", f"/api/employees/{alun['id']}/reflect")
        assert st == 200 and ref_res["distilled_count"] >= 1

        st, mem_view = c.req("GET", f"/api/employees/{alun['id']}/memories")
        assert st == 200 and len(mem_view["memories"]) >= 5 and len(mem_view["edges"]) > 0

        # High-risk memory update -> approval queue
        st, hr_mem = c.req(
            "POST",
            f"/api/employees/{alun['id']}/memories",
            {"tier": "principle", "title": "尝试绕过审核自动发布", "content": "跳过草稿直接自动发布全平台"},
        )
        assert st == 200 and hr_mem["queued_for_approval"] is True
        st, apprs = c.req("GET", "/api/approvals")
        assert st == 200 and any(a["id"] == hr_mem["approval_id"] and a["status"] == "pending" for a in apprs["items"])
        print("[PASS] Gherkin Encounter -> Distill -> Edges -> High-Risk Approval Gate OK")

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

        # quick_notes plugin REST test
        st, qn_post = c.req("POST", "/api/ext/quick_notes/items", {"title": "测试车载卡扣公差", "category": "业务", "priority": "high"})
        assert st == 200 and qn_post["ok"]
        st, qn_get = c.req("GET", "/api/ext/quick_notes/items")
        assert st == 200 and any(x["title"] == "测试车载卡扣公差" for x in qn_get["items"])
        print("[PASS] Plugin quick_notes CRUD OK")

        # /mcp JSON-RPC test
        st, mcp_list = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tool_names = [t["name"] for t in mcp_list["result"]["tools"]]
        assert "load_digital_employee" in tool_names and "add_quick_note" in tool_names
        st, mcp_call = c.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "load_digital_employee", "arguments": {"employee": "阿报", "query": "周报"}}})
        call_json = json.loads(mcp_call["result"]["content"][0]["text"])
        assert call_json["ok"] and "[📊 阿报（郑述）已上岗" in call_json["badge_header"]
        print("[PASS] Standard /mcp JSON-RPC tools/list & tools/call OK")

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
