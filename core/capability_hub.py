"""85/15 Extended Cloud Capabilities Vault, Daily Circuit Breaker & MCP Tools."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from core.db import get_data_dir, now_str

_CAP_LOCK = threading.RLock()

BLUEPRINT_85_15: dict[str, Any] = {
    "title": "85/15 云端共享 vs 本机隔离分工指南",
    "cloud_shared_85": [
        {"name": "对话大模型 & 语音转写 / 生图 Key", "desc": "一次填进工作台云端秘密仓，手机/家里 Mac mini/公司电脑通过同一 MCP 密钥共用，不再逐台配环境"},
        {"name": "公众号推草稿箱（固定出口 IP）", "desc": "服务器固定 IP 加一次白名单即可稳定推送草稿箱，代码中物理锁死仅限草稿箱（严禁群发发布）"},
        {"name": "数字员工记忆、日程（.ics）与自建模块", "desc": "放在受保护的 data/ 数据库内，与代码升级完全隔离"},
    ],
    "local_isolated_15": [
        {"name": "小红书 / 抖音 / 闲鱼个人账号登录态", "desc": "社交平台 Cookie 严禁放云服务器共用，防止异地 IP 登录触发风控封号，始终留在个人电脑本地登录"},
        {"name": "局域网 3D 打印机（如拓竹 Access Code）/ 米家局域网", "desc": "留在家里局域网主机或通过安全 Webhook 桥接，不将局域网直连口裸暴露到公网"},
        {"name": "个人私有盘 / 未脱敏私人笔记库", "desc": "保留在个人设备本地，不自动并入云端共享知识库"},
    ],
}


def _secrets_path() -> str:
    return os.path.join(get_data_dir(), "cloud_capabilities_secrets.json")


def _usage_path() -> str:
    return os.path.join(get_data_dir(), "capability_daily_usage.json")


def _default_secrets() -> dict[str, Any]:
    return {
        "voice_asr": {
            "enabled": False,
            "label": "语音转写 ASR（兼容 OpenAI/SiliconFlow/火山接口）",
            "base_url": "https://api.siliconflow.cn/v1",
            "api_key": "",
            "model": "FunAudioLLM/SenseVoiceSmall",
            "est_cost_rmb": 0.10,
        },
        "image_gen": {
            "enabled": False,
            "label": "AI 生图与封面配图（兼容 Ark/Seedream/OpenAI）",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3",
            "api_key": "",
            "model": "doubao-seedream-3-0-t2i-250415",
            "est_cost_rmb": 0.25,
        },
        "wechat_draft": {
            "enabled": False,
            "label": "微信公众号草稿箱（物理锁死仅存草稿）",
            "app_id": "",
            "app_secret": "",
            "est_cost_rmb": 0.0,
            "draft_only_physical_lock": True,
        },
        "guardrails": {
            "circuit_breaker_enabled": True,
            "daily_budget_rmb": 30.0,
            "daily_max_calls": 50,
        },
    }


def _mask_secret(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return s[:4] + "****" + s[-4:]


def _write_private_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
    except Exception:
        pass


def _load_secrets_unlocked() -> dict[str, Any]:
    cfg = _default_secrets()
    p = _secrets_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for k, base in cfg.items():
                    if isinstance(saved.get(k), dict):
                        base.update(saved[k])
                cfg["wechat_draft"]["draft_only_physical_lock"] = True
        except Exception:
            pass
    return cfg


def _load_usage_unlocked() -> dict[str, Any]:
    today = dt.date.today().strftime("%Y-%m-%d")
    empty = {"date": today, "calls_count": 0, "estimated_cost_rmb": 0.0, "by_capability": {}, "updated_at": now_str()}
    p = _usage_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("date") == today:
                return data
        except Exception:
            pass
    return empty


def get_public_capabilities_config(include_usage: bool = True) -> dict[str, Any]:
    with _CAP_LOCK:
        cfg = _load_secrets_unlocked()
        usage = _load_usage_unlocked() if include_usage else {}

    out_caps = {}
    for k in ("voice_asr", "image_gen"):
        c = dict(cfg[k])
        has_key = bool(str(c.get("api_key") or "").strip())
        c["has_key"] = has_key
        c["api_key_masked"] = _mask_secret(c.get("api_key", ""))
        c.pop("api_key", None)
        out_caps[k] = c

    wd = dict(cfg["wechat_draft"])
    has_wx = bool(str(wd.get("app_id") or "").strip() and str(wd.get("app_secret") or "").strip())
    wd["has_key"] = has_wx
    wd["app_secret_masked"] = _mask_secret(wd.get("app_secret", ""))
    wd["draft_only_physical_lock"] = True
    wd.pop("app_secret", None)
    out_caps["wechat_draft"] = wd

    return {
        "ok": True,
        "capabilities": out_caps,
        "guardrails": dict(cfg["guardrails"]),
        "usage_today": usage,
        "blueprint": BLUEPRINT_85_15,
    }


def save_capabilities_config(payload: dict[str, Any]) -> dict[str, Any]:
    b = payload or {}
    with _CAP_LOCK:
        cfg = _load_secrets_unlocked()
        caps_in = b.get("capabilities") if isinstance(b.get("capabilities"), dict) else b
        for k in ("voice_asr", "image_gen"):
            if isinstance(caps_in.get(k), dict):
                src = caps_in[k]
                if "enabled" in src:
                    cfg[k]["enabled"] = bool(src["enabled"])
                for fld in ("base_url", "model"):
                    if fld in src and src[fld] is not None:
                        cfg[k][fld] = str(src[fld]).strip()
                if "est_cost_rmb" in src and src["est_cost_rmb"] is not None:
                    try:
                        cfg[k]["est_cost_rmb"] = max(0.0, float(src["est_cost_rmb"]))
                    except Exception:
                        pass
                if src.get("clear_key"):
                    cfg[k]["api_key"] = ""
                    cfg[k]["enabled"] = False
                elif str(src.get("api_key") or "").strip():
                    cfg[k]["api_key"] = str(src["api_key"]).strip()
                    if "enabled" not in src:
                        cfg[k]["enabled"] = True

        if isinstance(caps_in.get("wechat_draft"), dict):
            src = caps_in["wechat_draft"]
            if "enabled" in src:
                cfg["wechat_draft"]["enabled"] = bool(src["enabled"])
            if "app_id" in src and src["app_id"] is not None:
                cfg["wechat_draft"]["app_id"] = str(src["app_id"]).strip()
            if src.get("clear_key"):
                cfg["wechat_draft"]["app_secret"] = ""
                cfg["wechat_draft"]["enabled"] = False
            elif str(src.get("app_secret") or "").strip():
                cfg["wechat_draft"]["app_secret"] = str(src["app_secret"]).strip()
                if "enabled" not in src:
                    cfg["wechat_draft"]["enabled"] = True
            cfg["wechat_draft"]["draft_only_physical_lock"] = True

        gr_in = b.get("guardrails") if isinstance(b.get("guardrails"), dict) else {}
        if "circuit_breaker_enabled" in gr_in:
            cfg["guardrails"]["circuit_breaker_enabled"] = bool(gr_in["circuit_breaker_enabled"])
        if "daily_budget_rmb" in gr_in and gr_in["daily_budget_rmb"] is not None:
            try:
                cfg["guardrails"]["daily_budget_rmb"] = max(0.0, float(gr_in["daily_budget_rmb"]))
            except Exception:
                pass
        if "daily_max_calls" in gr_in and gr_in["daily_max_calls"] is not None:
            try:
                cfg["guardrails"]["daily_max_calls"] = max(1, int(gr_in["daily_max_calls"]))
            except Exception:
                pass

        _write_private_json(_secrets_path(), cfg)
    return get_public_capabilities_config()


def reset_daily_usage() -> dict[str, Any]:
    with _CAP_LOCK:
        today = dt.date.today().strftime("%Y-%m-%d")
        fresh = {"date": today, "calls_count": 0, "estimated_cost_rmb": 0.0, "by_capability": {}, "updated_at": now_str()}
        _write_private_json(_usage_path(), fresh)
    return {"ok": True, "usage_today": fresh}


def check_and_consume_quota(cap_key: str, est_cost: float | None = None, *, dry_run: bool = False) -> tuple[bool, str, dict[str, Any]]:
    with _CAP_LOCK:
        cfg = _load_secrets_unlocked()
        usage = _load_usage_unlocked()
        gr = cfg["guardrails"]
        cost = float(est_cost if est_cost is not None else cfg.get(cap_key, {}).get("est_cost_rmb", 0.0))

        if gr.get("circuit_breaker_enabled", True):
            max_calls = int(gr.get("daily_max_calls") or 50)
            budget = float(gr.get("daily_budget_rmb") or 30.0)
            if usage["calls_count"] >= max_calls:
                return False, f"已触发今日次数熔断上限（{usage['calls_count']}/{max_calls} 次），防误刷保护已自动暂停。", usage
            if round(usage["estimated_cost_rmb"] + cost, 4) > budget:
                return False, f"已触发今日费用熔断上限（¥{usage['estimated_cost_rmb']:.2f} + ¥{cost:.2f} > ¥{budget:.2f}），可在设置里调高预算。", usage

        if not dry_run:
            usage["calls_count"] += 1
            usage["estimated_cost_rmb"] = round(usage["estimated_cost_rmb"] + cost, 4)
            by_c = usage.setdefault("by_capability", {})
            by_c[cap_key] = int(by_c.get(cap_key, 0)) + 1
            usage["updated_at"] = now_str()
            _write_private_json(_usage_path(), usage)
        return True, "", copy.deepcopy(usage)


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    hdrs = {"Accept": "application/json", "User-Agent": "AgentOffice-Core/2.5"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(txt) if txt else {}
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(txt) if txt else {"error": str(e)}
        except Exception:
            return e.code, {"error": txt or str(e)}
    except Exception as exc:
        return 0, {"error": str(exc)}


def run_image_generation(prompt: str, size: str = "1024x1024") -> dict[str, Any]:
    clean = str(prompt or "").strip()
    if not clean:
        return {"ok": False, "error": "请提供生图描述 prompt"}
    with _CAP_LOCK:
        slot = dict(_load_secrets_unlocked()["image_gen"])
    if not slot.get("enabled") or not slot.get("api_key"):
        return {"ok": False, "error": "尚未在设置页启用并填入 AI 生图密钥"}
    ok, msg, usage = check_and_consume_quota("image_gen", slot.get("est_cost_rmb", 0.25))
    if not ok:
        return {"ok": False, "error": msg, "circuit_broken": True, "usage_today": usage}
    url = str(slot["base_url"]).rstrip("/") + "/images/generations"
    st, res = _http_json(
        "POST",
        url,
        payload={"model": slot["model"], "prompt": clean, "size": size},
        headers={"Authorization": f"Bearer {slot['api_key']}"},
    )
    if st in (200, 201) and isinstance(res, dict):
        return {"ok": True, "result": res, "usage_today": usage}
    return {"ok": False, "error": f"生图接口返回 HTTP {st}: {res}", "usage_today": usage}


def run_transcribe_audio_url(media_url: str) -> dict[str, Any]:
    clean = str(media_url or "").strip()
    if not clean.startswith(("http://", "https://")):
        return {"ok": False, "error": "请提供有效的公网音视频链接 (http/https)"}
    with _CAP_LOCK:
        slot = dict(_load_secrets_unlocked()["voice_asr"])
    if not slot.get("enabled") or not slot.get("api_key"):
        return {"ok": False, "error": "尚未在设置页启用并填入语音转写 ASR 密钥"}
    ok, msg, usage = check_and_consume_quota("voice_asr", slot.get("est_cost_rmb", 0.10))
    if not ok:
        return {"ok": False, "error": msg, "circuit_broken": True, "usage_today": usage}
    url = str(slot["base_url"]).rstrip("/") + "/audio/transcriptions"
    st, res = _http_json(
        "POST",
        url,
        payload={"model": slot["model"], "file": clean, "response_format": "json"},
        headers={"Authorization": f"Bearer {slot['api_key']}"},
    )
    if st in (200, 201):
        return {"ok": True, "result": res, "usage_today": usage}
    return {"ok": False, "error": f"语音转写接口返回 HTTP {st}: {res}", "usage_today": usage}


def run_wechat_push_draft(title: str, content_html: str, thumb_media_id: str, author: str = "") -> dict[str, Any]:
    """Physically locked to WeChat Official Account draft box ONLY (/cgi-bin/draft/add)."""
    if not str(title or "").strip() or not str(content_html or "").strip():
        return {"ok": False, "error": "推入草稿箱需要标题与 HTML 正文"}
    with _CAP_LOCK:
        slot = dict(_load_secrets_unlocked()["wechat_draft"])
    if not slot.get("enabled") or not slot.get("app_id") or not slot.get("app_secret"):
        return {"ok": False, "error": "尚未在设置页配置微信公众号 AppID 与 AppSecret"}
    ok, msg, usage = check_and_consume_quota("wechat_draft", 0.0)
    if not ok:
        return {"ok": False, "error": msg, "circuit_broken": True, "usage_today": usage}

    tok_qs = urllib.parse.urlencode({
        "grant_type": "client_credential",
        "appid": slot["app_id"],
        "secret": slot["app_secret"],
    })
    st_t, res_t = _http_json("GET", f"https://api.weixin.qq.com/cgi-bin/token?{tok_qs}")
    access_tok = str((res_t or {}).get("access_token") or "")
    if st_t != 200 or not access_tok:
        return {"ok": False, "error": f"获取公众号 Token 失败：{res_t}", "usage_today": usage}

    article = {
        "title": str(title).strip()[:64],
        "author": str(author or "")[:16],
        "content": str(content_html),
        "thumb_media_id": str(thumb_media_id or ""),
    }
    st_d, res_d = _http_json(
        "POST",
        f"https://api.weixin.qq.com/cgi-bin/draft/add?access_token={urllib.parse.quote(access_tok)}",
        payload={"articles": [article]},
    )
    if st_d == 200 and isinstance(res_d, dict) and res_d.get("media_id"):
        return {"ok": True, "draft_media_id": res_d["media_id"], "draft_only": True, "usage_today": usage}
    return {"ok": False, "error": f"推入草稿箱失败：{res_d}", "usage_today": usage}


def build_capability_mcp_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "get_workstation_blueprint",
            "description": "获取工作室 85/15 云地协同分工蓝图与当前可用的公共扩展能力状态（只读，不含密钥）。",
            "inputSchema": {"type": "object", "properties": {}},
            "handler": lambda args: get_public_capabilities_config(include_usage=True),
        },
        {
            "name": "cloud_generate_image",
            "description": "调用云端配置的 AI 生图接口生成封面或配图（带每日费用熔断护栏）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "画面描述词"},
                    "size": {"type": "string", "description": "尺寸，默认 1024x1024"},
                },
                "required": ["prompt"],
            },
            "handler": lambda args: run_image_generation(str((args or {}).get("prompt") or ""), str((args or {}).get("size") or "1024x1024")),
        },
        {
            "name": "cloud_transcribe_audio_url",
            "description": "使用云端语音转写密钥解析公网音视频链接（带每日次数/费用熔断护栏）。",
            "inputSchema": {
                "type": "object",
                "properties": {"media_url": {"type": "string", "description": "公网可访问的音视频 URL"}},
                "required": ["media_url"],
            },
            "handler": lambda args: run_transcribe_audio_url(str((args or {}).get("media_url") or "")),
        },
        {
            "name": "cloud_wechat_push_draft",
            "description": "将公众号文章推送至公众号草稿箱（物理锁死仅保存草稿，绝不直接发布群发）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "content_html": {"type": "string"},
                    "thumb_media_id": {"type": "string"},
                    "author": {"type": "string"},
                },
                "required": ["title", "content_html"],
            },
            "handler": lambda args: run_wechat_push_draft(
                str((args or {}).get("title") or ""),
                str((args or {}).get("content_html") or ""),
                str((args or {}).get("thumb_media_id") or ""),
                str((args or {}).get("author") or ""),
            ),
        },
    ]
