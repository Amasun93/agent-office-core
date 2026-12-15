"""Parallel AI provider balance, quota probe, 5-minute disk cache, and token usage ledger."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from core.db import get_data_dir

CACHE_TTL_SEC = 300.0
_CACHE_LOCK = threading.Lock()
_USAGE_LOCK = threading.Lock()

PROVIDER_CONSOLE_META: dict[str, dict[str, str]] = {
    "deepseek": {
        "console_url": "https://platform.deepseek.com/top_up",
        "balance_mode": "api_wallet",
    },
    "doubao": {
        "console_url": "https://console.volcengine.com/finance/fund/account",
        "balance_mode": "probe_and_manual",
    },
    "qwen": {
        "console_url": "https://billing-cost.console.aliyun.com/home",
        "balance_mode": "probe_and_manual",
    },
    "kimi": {
        "console_url": "https://platform.moonshot.cn/console/pay",
        "balance_mode": "api_wallet",
    },
    "glm": {
        "console_url": "https://open.bigmodel.cn/finance/overview",
        "balance_mode": "probe_and_manual",
    },
    "siliconflow": {
        "console_url": "https://cloud.siliconflow.cn/expensebill",
        "balance_mode": "api_wallet",
    },
    "custom": {
        "console_url": "",
        "balance_mode": "hybrid_custom",
    },
}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _safe_dec(val: Any, default: str = "0") -> Decimal:
    s = str(val if val is not None else "").strip()
    if not s:
        s = default
    try:
        return Decimal(s)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _fmt_dec(d: Decimal, places: int = 2) -> str:
    q = Decimal("1") if places <= 0 else Decimal("1." + "0" * places)
    return str(d.quantize(q, rounding=ROUND_HALF_UP))


def _fmt_tokens(n: int) -> str:
    val = max(0, int(n or 0))
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if val >= 1_000:
        return f"{val / 1_000:.1f}k"
    return str(val)


def _currency_sym(currency: str) -> str:
    c = str(currency or "CNY").strip().upper()
    return "$" if c == "USD" else "¥"


def _atomic_write_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _get_cache_path() -> str:
    return os.path.join(get_data_dir(), "llm_balances_cache.json")


def _get_usage_path() -> str:
    return os.path.join(get_data_dir(), "llm_usage_stats.json")


def _read_json_safe(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def get_usage_stats() -> dict[str, dict[str, Any]]:
    with _USAGE_LOCK:
        raw = _read_json_safe(_get_usage_path())
    provs = raw.get("providers")
    return provs if isinstance(provs, dict) else {}


def record_llm_usage(provider_id: str, model: str, usage: dict[str, Any] | None) -> None:
    pid = str(provider_id or "").strip()
    if not pid:
        return
    u = usage if isinstance(usage, dict) else {}
    p_tok = int(u.get("prompt_tokens") or 0)
    c_tok = int(u.get("completion_tokens") or 0)
    t_tok = int(u.get("total_tokens") or (p_tok + c_tok) or 0)
    today = _today_str()
    now_s = _now_str()

    with _USAGE_LOCK:
        path = _get_usage_path()
        raw = _read_json_safe(path)
        provs = raw.get("providers")
        if not isinstance(provs, dict):
            provs = {}
        entry = provs.get(pid)
        if not isinstance(entry, dict):
            entry = {
                "calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "today_date": today,
                "today_tokens": 0,
                "last_model": "",
                "last_used_at": "",
            }
        entry["calls"] = int(entry.get("calls") or 0) + 1
        entry["prompt_tokens"] = int(entry.get("prompt_tokens") or 0) + max(0, p_tok)
        entry["completion_tokens"] = int(entry.get("completion_tokens") or 0) + max(0, c_tok)
        entry["total_tokens"] = int(entry.get("total_tokens") or 0) + max(0, t_tok)
        if entry.get("today_date") == today:
            entry["today_tokens"] = int(entry.get("today_tokens") or 0) + max(0, t_tok)
        else:
            entry["today_date"] = today
            entry["today_tokens"] = max(0, t_tok)
        if model:
            entry["last_model"] = str(model)
        entry["last_used_at"] = now_s
        provs[pid] = entry
        raw["providers"] = provs
        raw["updated_at"] = now_s
        try:
            _atomic_write_json(path, raw)
        except Exception:
            pass


def invalidate_balance_cache(provider_ids: list[str] | None = None) -> None:
    with _CACHE_LOCK:
        path = _get_cache_path()
        if provider_ids is None:
            if os.path.isfile(path):
                try:
                    os.remove(path)
                except Exception:
                    pass
            return
        raw = _read_json_safe(path)
        entries = raw.get("entries")
        if not isinstance(entries, dict):
            return
        changed = False
        for pid in provider_ids:
            if pid in entries:
                entries.pop(pid, None)
                changed = True
        if changed:
            raw["entries"] = entries
            try:
                _atomic_write_json(path, raw)
            except Exception:
                pass


def _http_get_json(url: str, api_key: str = "", timeout: float = 7.0) -> tuple[int, dict[str, Any] | None, str]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "AgentOfficeCore/2.9",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body.strip() else {}
            return code, parsed if isinstance(parsed, dict) else {"raw": parsed}, ""
        except Exception:
            return code, None, "接口返回非 JSON 数据"
    except urllib.error.HTTPError as e:
        err_txt = ""
        try:
            raw_err = e.read().decode("utf-8", errors="replace")[:260]
            j_err = json.loads(raw_err)
            if isinstance(j_err, dict):
                err_obj = j_err.get("error")
                if isinstance(err_obj, dict):
                    err_txt = str(err_obj.get("message") or raw_err)
                else:
                    err_txt = str(j_err.get("message") or j_err.get("msg") or raw_err)
            else:
                err_txt = raw_err
        except Exception:
            err_txt = str(e.reason or "")
        return int(e.code), None, f"HTTP {e.code}: {err_txt or e.reason}"
    except Exception as e:
        return 0, None, str(e)


def _derive_root_url(base_url: str) -> str:
    b = str(base_url or "").strip().rstrip("/")
    for suffix in ("/v1", "/beta", "/api/v3"):
        if b.endswith(suffix):
            return b[: -len(suffix)]
    return b


def _normalize_v1_url(base_url: str, sub_path: str) -> str:
    b = str(base_url or "").strip().rstrip("/")
    if b.endswith("/v1"):
        return f"{b}{sub_path}"
    return f"{b}/v1{sub_path}"


def _parse_deepseek_payload(data: dict[str, Any]) -> dict[str, Any] | None:
    infos = data.get("balance_infos")
    if not isinstance(infos, list) or not infos:
        return None
    picked = None
    for item in infos:
        if isinstance(item, dict) and str(item.get("currency") or "").upper() == "CNY":
            picked = item
            break
    if picked is None:
        picked = infos[0] if isinstance(infos[0], dict) else {}
    currency = str(picked.get("currency") or "CNY").upper()
    total = _safe_dec(picked.get("total_balance"), "0")
    topped = _safe_dec(picked.get("topped_up_balance"), "0")
    granted = _safe_dec(picked.get("granted_balance"), "0")
    return {
        "ok": True,
        "mode": "wallet",
        "is_available": bool(data.get("is_available", True)),
        "currency": currency,
        "total_balance": _fmt_dec(total, 2),
        "cash_balance": _fmt_dec(topped, 2),
        "gift_balance": _fmt_dec(granted, 2),
        "checked_at": _now_str(),
    }


def _parse_kimi_payload(data: dict[str, Any]) -> dict[str, Any] | None:
    d = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(d, dict) or "available_balance" not in d:
        return None
    avail = _safe_dec(d.get("available_balance"), "0")
    cash = _safe_dec(d.get("cash_balance"), "0")
    voucher = _safe_dec(d.get("voucher_balance"), "0")
    return {
        "ok": True,
        "mode": "wallet",
        "is_available": avail > 0,
        "currency": "CNY",
        "total_balance": _fmt_dec(avail, 2),
        "cash_balance": _fmt_dec(cash, 2),
        "gift_balance": _fmt_dec(voucher, 2),
        "checked_at": _now_str(),
    }


def _parse_siliconflow_payload(data: dict[str, Any]) -> dict[str, Any] | None:
    d = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(d, dict):
        return None
    if not any(k in d for k in ("totalBalance", "balance", "chargeBalance")):
        return None
    total = _safe_dec(d.get("totalBalance") if d.get("totalBalance") is not None else d.get("balance"), "0")
    charge = _safe_dec(d.get("chargeBalance") if d.get("chargeBalance") is not None else d.get("balance"), "0")
    gift = _safe_dec(d.get("giftBalance"), "") if d.get("giftBalance") is not None else max(Decimal("0"), total - charge)
    return {
        "ok": True,
        "mode": "wallet",
        "is_available": total > 0,
        "currency": "CNY",
        "total_balance": _fmt_dec(total, 2),
        "cash_balance": _fmt_dec(charge, 2),
        "gift_balance": _fmt_dec(gift, 2),
        "checked_at": _now_str(),
    }


def _probe_models_endpoint(base_url: str, api_key: str, *, timeout: float = 7.0) -> dict[str, Any]:
    url = str(base_url or "").strip().rstrip("/") + "/models"
    code, data, err = _http_get_json(url, api_key=api_key, timeout=timeout)
    if code == 200 and isinstance(data, dict):
        models = data.get("data") if isinstance(data.get("data"), list) else data.get("models")
        cnt = len(models) if isinstance(models, list) else 0
        return {
            "ok": True,
            "mode": "probe",
            "model_count": cnt,
            "checked_at": _now_str(),
        }
    if code in (401, 403):
        return {
            "ok": False,
            "mode": "probe",
            "error": err or f"密钥无效或无权限 (HTTP {code})",
            "checked_at": _now_str(),
        }
    if code == 404:
        return {
            "ok": True,
            "mode": "probe",
            "model_count": 0,
            "note": "接口鉴权已配置",
            "checked_at": _now_str(),
        }
    return {
        "ok": False,
        "mode": "probe",
        "error": err or "模型列表接口不可达",
        "checked_at": _now_str(),
    }


def probe_single_provider(
    provider_id: str,
    base_url: str,
    api_key: str,
    *,
    enabled: bool = True,
) -> dict[str, Any]:
    """Query real-time wallet balance or endpoint health for a single provider (outside DB_LOCK)."""
    pid = str(provider_id or "").strip()
    burl = str(base_url or "").strip().rstrip("/")
    key = str(api_key or "").strip()

    if pid == "deepseek":
        root = _derive_root_url(burl)
        code, data, err = _http_get_json(f"{root}/user/balance", api_key=key, timeout=7.0)
        if code == 200 and isinstance(data, dict):
            parsed = _parse_deepseek_payload(data)
            if parsed:
                return parsed
        return {"ok": False, "mode": "wallet", "error": err or "未能解析 DeepSeek 余额响应", "checked_at": _now_str()}

    if pid == "kimi":
        url = _normalize_v1_url(burl, "/users/me/balance")
        code, data, err = _http_get_json(url, api_key=key, timeout=7.0)
        if code == 200 and isinstance(data, dict):
            parsed = _parse_kimi_payload(data)
            if parsed:
                return parsed
        return {"ok": False, "mode": "wallet", "error": err or "未能解析 Kimi 余额响应", "checked_at": _now_str()}

    if pid == "siliconflow":
        url = _normalize_v1_url(burl, "/user/info")
        code, data, err = _http_get_json(url, api_key=key, timeout=7.0)
        if code == 200 and isinstance(data, dict):
            parsed = _parse_siliconflow_payload(data)
            if parsed:
                return parsed
        return {"ok": False, "mode": "wallet", "error": err or "未能解析硅基流动余额响应", "checked_at": _now_str()}

    if pid in ("doubao", "qwen", "glm"):
        return _probe_models_endpoint(burl, key, timeout=7.0)

    if pid == "custom":
        is_ollama = "11434" in burl
        if is_ollama:
            probe = _probe_models_endpoint(burl, key, timeout=2.5)
            probe["mode"] = "ollama"
            if not probe.get("ok"):
                probe["error"] = "本机 Ollama 服务暂未启动（不影响云端模型）"
            return probe

        # Try DeepSeek/Kimi/OneAPI style wallet endpoints before falling back to /models probe
        root = _derive_root_url(burl)
        for wallet_url in (f"{root}/user/balance", f"{burl}/user/balance"):
            code, data, _ = _http_get_json(wallet_url, api_key=key, timeout=4.5)
            if code == 200 and isinstance(data, dict):
                parsed = _parse_deepseek_payload(data) or _parse_kimi_payload(data) or _parse_siliconflow_payload(data)
                if parsed:
                    return parsed

        code_g, data_g, _ = _http_get_json(f"{burl}/dashboard/billing/credit_grants", api_key=key, timeout=4.5)
        if code_g == 200 and isinstance(data_g, dict) and data_g.get("total_available") is not None:
            avail = _safe_dec(data_g.get("total_available"), "0")
            return {
                "ok": True,
                "mode": "wallet",
                "is_available": avail > 0,
                "currency": str(data_g.get("currency") or "USD").upper(),
                "total_balance": _fmt_dec(avail, 2),
                "cash_balance": _fmt_dec(_safe_dec(data_g.get("total_granted"), "0"), 2),
                "gift_balance": "0.00",
                "checked_at": _now_str(),
            }

        return _probe_models_endpoint(burl, key, timeout=6.0)

    return _probe_models_endpoint(burl, key, timeout=6.0)


def _build_item_view(
    meta: dict[str, Any],
    p_cfg: dict[str, Any],
    probe: dict[str, Any] | None,
    usage_entry: dict[str, Any] | None,
    *,
    is_primary: bool,
    is_fast: bool,
) -> dict[str, Any]:
    pid = str(meta["id"])
    cmeta = PROVIDER_CONSOLE_META.get(pid, {"console_url": "", "balance_mode": "probe_and_manual"})
    burl = str(p_cfg.get("base_url") or meta["base_url"]).strip().rstrip("/")
    raw_key = str(p_cfg.get("api_key") or "").strip()
    is_ollama = pid == "custom" and "11434" in burl
    configured = bool(raw_key) or (bool(p_cfg.get("enabled")) and is_ollama)

    low_thresh = _safe_dec(p_cfg.get("low_balance_cny") or "20.00", "20.00")
    manual_bal_raw = str(p_cfg.get("manual_balance_cny") or "").strip()
    bal_note = str(p_cfg.get("balance_note") or "").strip()

    u = usage_entry if isinstance(usage_entry, dict) else {}
    tok_total = int(u.get("total_tokens") or 0)
    tok_today = int(u.get("today_tokens") or 0) if u.get("today_date") == _today_str() else 0
    calls_cnt = int(u.get("calls") or 0)
    tok_suffix = f" · 本台已用 {_fmt_tokens(tok_total)} Tokens" if tok_total > 0 else ""

    base_item = {
        "id": pid,
        "name": meta["name"],
        "badge": meta["badge"],
        "configured": configured,
        "has_key": bool(raw_key),
        "is_primary": is_primary,
        "is_fast": is_fast,
        "balance_mode": cmeta["balance_mode"],
        "console_url": cmeta["console_url"],
        "low_balance_cny": _fmt_dec(low_thresh, 2),
        "manual_balance_cny": manual_bal_raw,
        "balance_note": bal_note,
        "usage_tokens_total": tok_total,
        "usage_tokens_today": tok_today,
        "usage_calls": calls_cnt,
        "checked_at": str((probe or {}).get("checked_at") or ""),
        "numeric_balance": None,
        "currency_symbol": "¥",
    }

    if not configured:
        base_item.update(
            {
                "status": "unconfigured",
                "status_label": "未配置",
                "primary_value": "未绑定 Key",
                "secondary": f"填入密钥保存后自动查余额{tok_suffix}",
                "action_label": "申请 / 充值 ↗" if cmeta["console_url"] else "",
            }
        )
        return base_item

    if is_ollama:
        if probe and probe.get("ok"):
            mcnt = int(probe.get("model_count") or 0)
            base_item.update(
                {
                    "status": "ok",
                    "status_label": "本机在线",
                    "primary_value": "本机免费 · ∞",
                    "secondary": f"检测到本机 Ollama 已加载 {mcnt} 个模型 · 无额度消耗{tok_suffix}",
                    "action_label": "",
                }
            )
        else:
            base_item.update(
                {
                    "status": "error",
                    "status_label": "未启动",
                    "primary_value": "本机待启动",
                    "secondary": str((probe or {}).get("error") or "本机 11434 端口暂未响应") + tok_suffix,
                    "action_label": "",
                }
            )
        return base_item

    if probe and probe.get("ok") and probe.get("mode") == "wallet":
        sym = _currency_sym(str(probe.get("currency") or "CNY"))
        total_d = _safe_dec(probe.get("total_balance"), "0")
        cash_d = _safe_dec(probe.get("cash_balance"), "0")
        gift_d = _safe_dec(probe.get("gift_balance"), "0")
        is_avail = bool(probe.get("is_available", total_d > 0))
        if not is_avail or total_d <= Decimal("0"):
            st_code, st_lbl = "depleted", "额度已用完"
        elif total_d < low_thresh:
            st_code, st_lbl = "low", "余额偏低"
        else:
            st_code, st_lbl = "ok", "余额充足"
        base_item.update(
            {
                "status": st_code,
                "status_label": st_lbl,
                "primary_value": f"{sym}{_fmt_dec(total_d, 2)}",
                "secondary": f"充值 {sym}{_fmt_dec(cash_d, 2)} · 赠金 {sym}{_fmt_dec(gift_d, 2)} · 预警线 {sym}{_fmt_dec(low_thresh, 2)}{tok_suffix}",
                "numeric_balance": float(total_d),
                "currency_symbol": sym,
                "action_label": "去充值 ↗" if cmeta["console_url"] else "",
            }
        )
        return base_item

    if probe and probe.get("ok"):
        mcnt = int(probe.get("model_count") or 0)
        model_txt = f"可用 {mcnt} 款模型" if mcnt > 0 else (str(probe.get("note") or "接口在线"))
        note_prefix = f"{bal_note} · " if bal_note else ""
        if manual_bal_raw != "":
            m_d = _safe_dec(manual_bal_raw, "0")
            if m_d <= Decimal("0"):
                st_code, st_lbl = "depleted", "参考余额为 0"
            elif m_d < low_thresh:
                st_code, st_lbl = "low", "参考余额偏低"
            else:
                st_code, st_lbl = "ok", "密钥在线"
            primary_val = f"参考 ¥{_fmt_dec(m_d, 2)}"
            num_bal: float | None = float(m_d)
        else:
            st_code, st_lbl = "ok", "密钥在线"
            primary_val = f"已连通 · {mcnt} 模型" if mcnt > 0 else "密钥有效 · 在线"
            num_bal = None
        base_item.update(
            {
                "status": st_code,
                "status_label": st_lbl,
                "primary_value": primary_val,
                "secondary": f"鉴权正常（{model_txt}）· {note_prefix}官方费用中心按量计费{tok_suffix}",
                "numeric_balance": num_bal,
                "action_label": "查官网账单 ↗" if cmeta["console_url"] else "",
            }
        )
        return base_item

    # Probe error or not yet fetched
    err_msg = str((probe or {}).get("error") or "点击刷新即可实时查验余额与连通状态")
    base_item.update(
        {
            "status": "error",
            "status_label": "查询异常" if probe else "待查询",
            "primary_value": "暂未读取" if not probe else "读取失败",
            "secondary": err_msg + tok_suffix,
            "action_label": "查官网账单 ↗" if cmeta["console_url"] else "",
        }
    )
    return base_item


def format_live_probe_preview(
    provider_id: str,
    base_url: str,
    api_key: str,
    p_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Quick single-provider balance/probe check after test connection or single key update."""
    from core import llm_gateway

    meta = next((m for m in llm_gateway.PROVIDER_CATALOG if m["id"] == provider_id), None)
    if not meta:
        return {}
    probe = probe_single_provider(provider_id, base_url, api_key, enabled=True)
    # Persist into cache if we tested the currently saved key
    cfg_merged = dict(p_cfg or {})
    if api_key and cfg_merged.get("api_key") == api_key:
        with _CACHE_LOCK:
            path = _get_cache_path()
            cache = _read_json_safe(path)
            entries = cache.get("entries")
            if not isinstance(entries, dict):
                entries = {}
            entries[provider_id] = {"ts": time.time(), "probe": probe}
            cache["entries"] = entries
            try:
                _atomic_write_json(path, cache)
            except Exception:
                pass
    usage = get_usage_stats().get(provider_id)
    return _build_item_view(meta, cfg_merged, probe, usage, is_primary=False, is_fast=False)


def get_llm_balances(force_refresh: bool = False) -> dict[str, Any]:
    """Return cached or freshly probed balance overview for all providers (outside DB_LOCK)."""
    from core import llm_gateway

    cfg = llm_gateway.load_llm_config()
    p_slot = str(cfg.get("primary_slot", {}).get("provider") or "")
    f_slot = str(cfg.get("fast_slot", {}).get("provider") or "")
    usage_map = get_usage_stats()

    with _CACHE_LOCK:
        cache_raw = _read_json_safe(_get_cache_path())
    entries = cache_raw.get("entries")
    if not isinstance(entries, dict):
        entries = {}

    now_ts = time.time()
    to_probe: list[tuple[str, str, str, bool]] = []
    cached_probes: dict[str, dict[str, Any]] = {}

    for meta in llm_gateway.PROVIDER_CATALOG:
        pid = meta["id"]
        st = cfg["providers"].get(pid, {})
        burl = str(st.get("base_url") or meta["base_url"]).strip().rstrip("/")
        raw_key = str(st.get("api_key") or "").strip()
        is_ollama = pid == "custom" and "11434" in burl
        configured = bool(raw_key) or (bool(st.get("enabled")) and is_ollama)
        if not configured:
            continue
        ent = entries.get(pid)
        ent_ok = (
            not force_refresh
            and isinstance(ent, dict)
            and isinstance(ent.get("probe"), dict)
            and (now_ts - float(ent.get("ts") or 0)) < CACHE_TTL_SEC
        )
        if ent_ok:
            cached_probes[pid] = ent["probe"]
        else:
            to_probe.append((pid, burl, raw_key, bool(st.get("enabled"))))

    if to_probe:
        with ThreadPoolExecutor(max_workers=min(6, len(to_probe))) as ex:
            fut_map = {
                ex.submit(probe_single_provider, pid, burl, key, enabled=en): pid
                for pid, burl, key, en in to_probe
            }
            fresh_entries: dict[str, dict[str, Any]] = {}
            for fut in as_completed(fut_map):
                pid = fut_map[fut]
                try:
                    res = fut.result()
                except Exception as e:
                    res = {"ok": False, "mode": "probe", "error": str(e), "checked_at": _now_str()}
                cached_probes[pid] = res
                fresh_entries[pid] = {"ts": time.time(), "probe": res}

        with _CACHE_LOCK:
            path = _get_cache_path()
            latest = _read_json_safe(path)
            latest_entries = latest.get("entries")
            if not isinstance(latest_entries, dict):
                latest_entries = {}
            latest_entries.update(fresh_entries)
            latest["entries"] = latest_entries
            try:
                _atomic_write_json(path, latest)
            except Exception:
                pass

    items: list[dict[str, Any]] = []
    for meta in llm_gateway.PROVIDER_CATALOG:
        pid = meta["id"]
        st = cfg["providers"].get(pid, {})
        items.append(
            _build_item_view(
                meta,
                st,
                cached_probes.get(pid),
                usage_map.get(pid),
                is_primary=(pid == p_slot),
                is_fast=(pid == f_slot),
            )
        )

    configured_items = [it for it in items if it["configured"]]
    low_items = [it for it in configured_items if it["status"] in ("low", "depleted")]
    error_items = [it for it in configured_items if it["status"] == "error"]
    primary_item = next((it for it in configured_items if it["is_primary"]), None)
    if primary_item is None and configured_items:
        primary_item = configured_items[0]

    total_tokens = sum(int(it.get("usage_tokens_total") or 0) for it in items)
    today_tokens = sum(int(it.get("usage_tokens_today") or 0) for it in items)

    return {
        "ok": True,
        "items": items,
        "configured_count": len(configured_items),
        "low_count": len(low_items),
        "error_count": len(error_items),
        "low_items": [{"id": it["id"], "name": it["name"], "primary_value": it["primary_value"], "status": it["status"]} for it in low_items],
        "primary_balance": primary_item,
        "total_tokens": total_tokens,
        "today_tokens": today_tokens,
        "updated_at": _now_str(),
    }
