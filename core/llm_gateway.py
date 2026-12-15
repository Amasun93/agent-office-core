"""Unified OpenAI-compatible Domestic LLM Gateway & Key Configuration Center."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from core.db import get_data_dir

PROVIDER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek（深度求索）",
        "badge": "主力推荐",
        "base_url": "https://api.deepseek.com/v1",
        "default_primary_model": "deepseek-chat",
        "default_fast_model": "deepseek-chat",
        "suggested_models": ["deepseek-chat", "deepseek-reasoner"],
        "console_url": "https://platform.deepseek.com/top_up",
        "balance_mode": "api_wallet",
        "doc_hint": "填 DeepSeek 官网 API Key，deepseek-chat 性价比极高，保存后可自动查询实时余额。",
    },
    {
        "id": "doubao",
        "name": "火山方舟 · 豆包 (Doubao)",
        "badge": "字节生态",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_primary_model": "doubao-1-5-pro-32k-250115",
        "default_fast_model": "doubao-1-5-lite-32k-250115",
        "suggested_models": ["doubao-1-5-pro-32k-250115", "doubao-1-5-lite-32k-250115"],
        "console_url": "https://console.volcengine.com/finance/fund/account",
        "balance_mode": "probe_and_manual",
        "doc_hint": "火山方舟可直接填模型名称或您在控制台创建的推理接入点 ID（如 ep-xxxxxxxx）。",
    },
    {
        "id": "qwen",
        "name": "阿里云百炼 · 通义千问",
        "badge": "稳定常用",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_primary_model": "qwen-plus",
        "default_fast_model": "qwen-turbo",
        "suggested_models": ["qwen-max", "qwen-plus", "qwen-turbo"],
        "console_url": "https://billing-cost.console.aliyun.com/home",
        "balance_mode": "probe_and_manual",
        "doc_hint": "阿里云百炼 DashScope OpenAI 兼容接口。",
    },
    {
        "id": "kimi",
        "name": "月之暗面 · Kimi",
        "badge": "长文本",
        "base_url": "https://api.moonshot.cn/v1",
        "default_primary_model": "moonshot-v1-32k",
        "default_fast_model": "moonshot-v1-8k",
        "suggested_models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "console_url": "https://platform.moonshot.cn/console/pay",
        "balance_mode": "api_wallet",
        "doc_hint": "适合超长项目档案、论文初稿或公文材料处理，保存 Key 后自动同步账户余额。",
    },
    {
        "id": "glm",
        "name": "智谱清言 · GLM",
        "badge": "轻量免费档",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_primary_model": "glm-4-plus",
        "default_fast_model": "glm-4-flash",
        "suggested_models": ["glm-4-plus", "glm-4-flash", "glm-4-air"],
        "console_url": "https://open.bigmodel.cn/finance/overview",
        "balance_mode": "probe_and_manual",
        "doc_hint": "glm-4-flash 适合放在轻量槽位跑茶水间与记忆整理。",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 (SiliconFlow)",
        "badge": "聚合多模型",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_primary_model": "deepseek-ai/DeepSeek-V3",
        "default_fast_model": "Qwen/Qwen2.5-7B-Instruct",
        "suggested_models": ["deepseek-ai/DeepSeek-V3", "deepseek-ai/DeepSeek-R1", "Qwen/Qwen2.5-7B-Instruct"],
        "console_url": "https://cloud.siliconflow.cn/expensebill",
        "balance_mode": "api_wallet",
        "doc_hint": "一个 Key 切换多种开源模型，保存后支持自动查询现金与赠金余额。",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容 / 本地 Ollama",
        "badge": "Mac 本地可接",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_primary_model": "qwen2.5:7b",
        "default_fast_model": "qwen2.5:7b",
        "suggested_models": ["qwen2.5:7b", "deepseek-r1:8b"],
        "console_url": "",
        "balance_mode": "hybrid_custom",
        "doc_hint": "支持 Mac mini 本地 Ollama（免费算力）或任意自建 OpenAI 兼容网关。",
    },
]

_PROVIDER_BY_ID = {p["id"]: p for p in PROVIDER_CATALOG}


def get_llm_config_path() -> str:
    return os.path.join(get_data_dir(), "llm_config.json")


def mask_api_key(key: str) -> str:
    s = str(key or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return s[:2] + "****"
    return s[:4] + "****" + s[-4:]


def _default_config() -> dict[str, Any]:
    providers = {}
    for p in PROVIDER_CATALOG:
        providers[p["id"]] = {
            "enabled": p["id"] in ("deepseek", "doubao"),
            "base_url": p["base_url"],
            "api_key": "",
            "primary_model": p["default_primary_model"],
            "fast_model": p["default_fast_model"],
            "low_balance_cny": "20.00",
            "manual_balance_cny": "",
            "balance_note": "",
        }
    return {
        "primary_slot": {"provider": "deepseek", "model": "deepseek-chat"},
        "fast_slot": {"provider": "deepseek", "model": "deepseek-chat"},
        "providers": providers,
    }


def load_llm_config() -> dict[str, Any]:
    cfg = _default_config()
    path = get_llm_config_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                if isinstance(raw.get("primary_slot"), dict):
                    cfg["primary_slot"]["provider"] = str(raw["primary_slot"].get("provider") or "deepseek")
                    cfg["primary_slot"]["model"] = str(raw["primary_slot"].get("model") or "deepseek-chat")
                if isinstance(raw.get("fast_slot"), dict):
                    cfg["fast_slot"]["provider"] = str(raw["fast_slot"].get("provider") or "deepseek")
                    cfg["fast_slot"]["model"] = str(raw["fast_slot"].get("model") or "deepseek-chat")
                raw_provs = raw.get("providers") or {}
                if isinstance(raw_provs, dict):
                    for pid, defaults in cfg["providers"].items():
                        item = raw_provs.get(pid)
                        if isinstance(item, dict):
                            defaults["enabled"] = bool(item.get("enabled", defaults["enabled"]))
                            if str(item.get("base_url") or "").strip():
                                defaults["base_url"] = str(item["base_url"]).strip().rstrip("/")
                            defaults["api_key"] = str(item.get("api_key") or "").strip()
                            if str(item.get("primary_model") or "").strip():
                                defaults["primary_model"] = str(item["primary_model"]).strip()
                            if str(item.get("fast_model") or "").strip():
                                defaults["fast_model"] = str(item["fast_model"]).strip()
                            if item.get("low_balance_cny") not in (None, ""):
                                defaults["low_balance_cny"] = str(item.get("low_balance_cny")).strip()
                            if item.get("manual_balance_cny") is not None:
                                defaults["manual_balance_cny"] = str(item.get("manual_balance_cny")).strip()
                            if item.get("balance_note") is not None:
                                defaults["balance_note"] = str(item.get("balance_note")).strip()
        except Exception:
            pass
    return cfg


def save_llm_config(payload: dict[str, Any]) -> dict[str, Any]:
    cur = load_llm_config()
    if isinstance(payload.get("primary_slot"), dict):
        p = str(payload["primary_slot"].get("provider") or cur["primary_slot"]["provider"]).strip()
        m = str(payload["primary_slot"].get("model") or "").strip()
        if p in cur["providers"]:
            cur["primary_slot"]["provider"] = p
            cur["primary_slot"]["model"] = m or cur["providers"][p]["primary_model"]
    if isinstance(payload.get("fast_slot"), dict):
        p = str(payload["fast_slot"].get("provider") or cur["fast_slot"]["provider"]).strip()
        m = str(payload["fast_slot"].get("model") or "").strip()
        if p in cur["providers"]:
            cur["fast_slot"]["provider"] = p
            cur["fast_slot"]["model"] = m or cur["providers"][p]["fast_model"]

    changed_cache_pids: list[str] = []
    incoming_provs = payload.get("providers")
    if isinstance(incoming_provs, dict):
        for pid, item in incoming_provs.items():
            if pid not in cur["providers"] or not isinstance(item, dict):
                continue
            target = cur["providers"][pid]
            old_snapshot = (
                target.get("api_key"),
                target.get("base_url"),
                target.get("enabled"),
                target.get("low_balance_cny"),
                target.get("manual_balance_cny"),
            )
            if "enabled" in item:
                target["enabled"] = bool(item["enabled"])
            if "base_url" in item and str(item["base_url"]).strip():
                target["base_url"] = str(item["base_url"]).strip().rstrip("/")
            if "primary_model" in item and str(item["primary_model"]).strip():
                target["primary_model"] = str(item["primary_model"]).strip()
            if "fast_model" in item and str(item["fast_model"]).strip():
                target["fast_model"] = str(item["fast_model"]).strip()
            if "low_balance_cny" in item:
                lv = str(item.get("low_balance_cny") or "").strip()
                target["low_balance_cny"] = lv or "20.00"
            if "manual_balance_cny" in item:
                target["manual_balance_cny"] = str(item.get("manual_balance_cny") or "").strip()
            if "balance_note" in item:
                target["balance_note"] = str(item.get("balance_note") or "").strip()
            if item.get("clear_api_key"):
                target["api_key"] = ""
            elif "api_key" in item:
                new_k = str(item["api_key"] or "").strip()
                if new_k and "****" not in new_k:
                    target["api_key"] = new_k
            new_snapshot = (
                target.get("api_key"),
                target.get("base_url"),
                target.get("enabled"),
                target.get("low_balance_cny"),
                target.get("manual_balance_cny"),
            )
            if new_snapshot != old_snapshot:
                changed_cache_pids.append(pid)

    # Keep slot model synced if caller changed provider primary_model/fast_model without explicit slot override
    for slot_key, model_field in (("primary_slot", "primary_model"), ("fast_slot", "fast_model")):
        sp = cur[slot_key]["provider"]
        if sp in cur["providers"] and not cur[slot_key]["model"]:
            cur[slot_key]["model"] = cur["providers"][sp][model_field]

    path = get_llm_config_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    if changed_cache_pids:
        try:
            from core import llm_balances
            llm_balances.invalidate_balance_cache(changed_cache_pids)
        except Exception:
            pass
    return get_public_llm_config()


def get_public_llm_config() -> dict[str, Any]:
    cfg = load_llm_config()
    out_providers: list[dict[str, Any]] = []
    any_configured = False
    for meta in PROVIDER_CATALOG:
        pid = meta["id"]
        st = cfg["providers"].get(pid, {})
        raw_key = str(st.get("api_key") or "").strip()
        is_ollama = pid == "custom" and "11434" in str(st.get("base_url") or "")
        configured = bool(raw_key) or (bool(st.get("enabled")) and is_ollama)
        if raw_key:
            any_configured = True
        out_providers.append(
            {
                "id": pid,
                "name": meta["name"],
                "badge": meta["badge"],
                "doc_hint": meta["doc_hint"],
                "console_url": meta.get("console_url", ""),
                "balance_mode": meta.get("balance_mode", "probe_and_manual"),
                "suggested_models": meta["suggested_models"],
                "enabled": bool(st.get("enabled")),
                "base_url": str(st.get("base_url") or meta["base_url"]),
                "primary_model": str(st.get("primary_model") or meta["default_primary_model"]),
                "fast_model": str(st.get("fast_model") or meta["default_fast_model"]),
                "low_balance_cny": str(st.get("low_balance_cny") or "20.00"),
                "manual_balance_cny": str(st.get("manual_balance_cny") or ""),
                "balance_note": str(st.get("balance_note") or ""),
                "has_key": bool(raw_key),
                "api_key_masked": mask_api_key(raw_key),
                "configured": configured,
            }
        )
    return {
        "any_configured": any_configured,
        "primary_slot": dict(cfg["primary_slot"]),
        "fast_slot": dict(cfg["fast_slot"]),
        "providers": out_providers,
    }


def _resolve_active_endpoint(
    slot: str = "primary",
    provider_override: str = "",
    model_override: str = "",
) -> tuple[str, str, str, str]:
    cfg = load_llm_config()
    slot_cfg = cfg["fast_slot"] if slot == "fast" else cfg["primary_slot"]
    pid = str(provider_override or slot_cfg.get("provider") or "deepseek").strip()
    p_cfg = cfg["providers"].get(pid) or cfg["providers"]["deepseek"]
    model = str(model_override or slot_cfg.get("model") or p_cfg.get("primary_model") or "").strip()
    api_key = str(p_cfg.get("api_key") or "").strip()
    base_url = str(p_cfg.get("base_url") or "").strip().rstrip("/")

    # Fallback to any configured provider if selected slot has no key yet
    if not api_key and not provider_override and not (pid == "custom" and "11434" in base_url):
        for cand_id, cand in cfg["providers"].items():
            ck = str(cand.get("api_key") or "").strip()
            if ck and cand.get("enabled", True):
                pid = cand_id
                api_key = ck
                base_url = str(cand.get("base_url") or "").strip().rstrip("/")
                model = str(cand.get("fast_model" if slot == "fast" else "primary_model") or "").strip()
                break

    return pid, base_url, api_key, model


def is_llm_ready(slot: str = "primary") -> bool:
    pid, base_url, api_key, _ = _resolve_active_endpoint(slot=slot)
    if api_key:
        return True
    if pid == "custom" and "11434" in base_url:
        return True
    return False


def chat_completion(
    messages: list[dict[str, str]],
    *,
    slot: str = "primary",
    provider_override: str = "",
    model_override: str = "",
    temperature: float = 0.6,
    max_tokens: int = 2048,
    timeout: int = 45,
) -> dict[str, Any]:
    """Call OpenAI-compatible chat completions outside DB_LOCK."""
    pid, base_url, api_key, model = _resolve_active_endpoint(
        slot=slot,
        provider_override=provider_override,
        model_override=model_override,
    )
    if not base_url or not model:
        return {"ok": False, "reason": "not_configured", "error": "未配置可用的模型网关地址或模型名", "provider": pid}
    if not api_key and not (pid == "custom" and "11434" in base_url):
        return {"ok": False, "reason": "no_api_key", "error": "尚未填写 API Key", "provider": pid, "model": model}

    url = base_url + "/chat/completions"
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    headers = {"Content-Type": "application/json", "User-Agent": "AgentOfficeCore/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_text = resp.read().decode("utf-8", errors="replace")
        latency_ms = int((time.monotonic() - t0) * 1000)
        parsed = json.loads(raw_text)
        choices = parsed.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        content = str((msg or {}).get("content") or "").strip()
        if not content and (msg or {}).get("reasoning_content"):
            content = str(msg.get("reasoning_content") or "").strip()
        usage_obj = parsed.get("usage") or {}
        if content:
            try:
                from core import llm_balances
                llm_balances.record_llm_usage(pid, str(parsed.get("model") or model), usage_obj)
            except Exception:
                pass
        return {
            "ok": bool(content),
            "content": content,
            "provider": pid,
            "model": str(parsed.get("model") or model),
            "latency_ms": latency_ms,
            "usage": usage_obj,
            "error": "" if content else "模型返回内容为空",
        }
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        return {
            "ok": False,
            "reason": f"http_{e.code}",
            "provider": pid,
            "model": model,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": f"HTTP {e.code}: {err_body or e.reason}",
        }
    except Exception as e:
        return {
            "ok": False,
            "reason": "network_error",
            "provider": pid,
            "model": model,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": str(e),
        }


def test_provider_connection(
    provider_id: str,
    *,
    api_key_override: str = "",
    base_url_override: str = "",
    model_override: str = "",
) -> dict[str, Any]:
    cfg = load_llm_config()
    p_cfg = cfg["providers"].get(provider_id)
    if not p_cfg:
        return {"ok": False, "error": f"未知模型提供商: {provider_id}"}
    base_url = str(base_url_override or p_cfg.get("base_url") or "").strip().rstrip("/")
    raw_override = str(api_key_override or "").strip()
    api_key = raw_override if (raw_override and "****" not in raw_override) else str(p_cfg.get("api_key") or "").strip()
    model = str(model_override or p_cfg.get("primary_model") or "").strip()
    if not api_key and not (provider_id == "custom" and "11434" in base_url):
        return {"ok": False, "error": "请先输入有效的 API Key 再测试连通性", "provider": provider_id}

    url = base_url + "/chat/completions"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "请仅回复 OK"}],
        "temperature": 0.1,
        "max_tokens": 32,
        "stream": False,
    }
    headers = {"Content-Type": "application/json", "User-Agent": "AgentOfficeCore/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        latency_ms = int((time.monotonic() - t0) * 1000)
        choices = raw.get("choices") or []
        reply = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            reply = str(msg.get("content") or msg.get("reasoning_content") or "").strip()
        used_model = str(raw.get("model") or model)
        balance_preview: dict[str, Any] = {}
        try:
            from core import llm_balances
            llm_balances.record_llm_usage(provider_id, used_model, raw.get("usage") or {})
            balance_preview = llm_balances.format_live_probe_preview(provider_id, base_url, api_key, p_cfg)
        except Exception:
            pass
        return {
            "ok": True,
            "provider": provider_id,
            "model": used_model,
            "latency_ms": latency_ms,
            "reply": reply[:80] or "OK",
            "balance_preview": balance_preview,
        }
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:260]
        except Exception:
            pass
        return {
            "ok": False,
            "provider": provider_id,
            "model": model,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": f"HTTP {e.code}: {err_body or e.reason}",
        }
    except Exception as e:
        return {
            "ok": False,
            "provider": provider_id,
            "model": model,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "error": str(e),
        }
