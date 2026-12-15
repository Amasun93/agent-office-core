#!/usr/bin/env python3
"""BYOA Local Compute Node Pull-Worker (runs on Mac mini / Windows / Linux without opening public ports)."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def _api(base_url: str, token: str, path: str, payload: dict) -> tuple[int, dict]:
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token}",
            "User-Agent": "AgentOffice-BYOA-Agent/2.9",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, {"ok": False, "error": txt or str(e)}
    except Exception as exc:
        return 0, {"ok": False, "error": str(exc)}


def _probe_ollama_online() -> tuple[bool, list[str]]:
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [str(m.get("name") or "") for m in (data.get("models") or []) if isinstance(m, dict) and m.get("name")]
        return True, models
    except Exception:
        return False, []


def detect_local_runners(ollama_model: str = "qwen2.5:7b") -> dict[str, Any]:
    """Inspect local CLI tools, Ollama, and OpenAI-compatible env vars."""
    cli_candidates = ("codex", "claude", "vecli", "opencode")
    clis = [name for name in cli_candidates if shutil.which(name)]
    ollama_on, ollama_models = _probe_ollama_online()
    custom_cmd_ready = bool(os.environ.get("BYOA_AGENT_CMD", "").strip())
    openai_env_ready = bool(
        os.environ.get("BYOA_LLM_API_KEY", "").strip() and os.environ.get("BYOA_LLM_BASE_URL", "").strip()
    )

    rec = "builtin"
    if custom_cmd_ready:
        rec = "cmd"
    elif "codex" in clis:
        rec = "codex"
    elif "claude" in clis:
        rec = "claude"
    elif "vecli" in clis:
        rec = "vecli"
    elif openai_env_ready:
        rec = "openai_env"
    elif ollama_on:
        rec = "ollama"

    return {
        "ok": True,
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "clis": clis,
        "ollama_online": ollama_on,
        "ollama_models": ollama_models,
        "ollama_target_model": ollama_model,
        "openai_env_ready": openai_env_ready,
        "custom_cmd_ready": custom_cmd_ready,
        "recommended_runner": rec,
    }


def _call_ollama(model: str, system_prompt: str, user_prompt: str) -> str:
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(((data.get("message") or {}).get("content")) or "").strip()


def _call_openai_env(system_prompt: str, user_prompt: str) -> str:
    base = os.environ.get("BYOA_LLM_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("BYOA_LLM_API_KEY", "").strip()
    model = os.environ.get("BYOA_LLM_MODEL", "deepseek-chat").strip()
    if not base or not key:
        return ""
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.4,
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str((((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()


def _run_cli_subprocess(cmd: list[str], workspace: str, timeout: int = 180) -> tuple[bool, str]:
    proc = subprocess.run(
        cmd,
        cwd=workspace if workspace and os.path.isdir(workspace) else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    out = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode == 0 and out:
        return True, out
    return False, out or f"本地 CLI 返回错误码 {proc.returncode}"


def execute_local_job(
    job_payload: dict,
    *,
    runner: str,
    device_name: str,
    workspace: str,
    ollama_model: str,
) -> tuple[bool, str]:
    disp = job_payload.get("dispatch") or {}
    emp = job_payload.get("employee") or {}
    task_text = str(disp.get("task_text") or "").strip()
    perm = str(disp.get("permission_mode") or "safe").strip().lower()
    alias = emp.get("alias") or disp.get("agent_alias") or "阿台"
    real_name = emp.get("real_name") or ""
    mems = "\n".join(f"- {m.get('title')}: {m.get('plain_rule')}" for m in (emp.get("memories") or []))
    sys_prompt = (
        f"你是运行在本机算力节点「{device_name}」上的「{alias}（{real_name}）」· {emp.get('title','')}\n"
        f"工作职责：{emp.get('duties','')}\n红线：{emp.get('red_lines','')}\n记忆：\n{mems}"
    )
    full_prompt = f"{sys_prompt}\n\n---\n用户任务：\n{task_text}"

    # 1. Custom CLI agent runner via BYOA_AGENT_CMD (supports multi-word args & {prompt} placeholder)
    custom_cmd = os.environ.get("BYOA_AGENT_CMD", "").strip()
    if runner in ("auto", "cmd") and custom_cmd:
        try:
            tokens = shlex.split(custom_cmd, posix=(os.name != "nt"))
            if any("{prompt}" in t for t in tokens):
                cmd_args = [t.replace("{prompt}", full_prompt) for t in tokens]
            else:
                cmd_args = tokens + [full_prompt]
            ok, out = _run_cli_subprocess(cmd_args, workspace)
            if ok or runner == "cmd":
                return ok, out
        except Exception as exc:
            if runner == "cmd":
                return False, str(exc)

    # 2. Codex CLI
    codex_bin = shutil.which("codex")
    if runner in ("auto", "codex"):
        if codex_bin:
            try:
                sandbox_mode = "read-only" if perm == "safe" else "workspace-write"
                ok, out = _run_cli_subprocess(
                    [codex_bin, "exec", "--skip-git-repo-check", "-s", sandbox_mode, full_prompt],
                    workspace,
                )
                if ok or runner == "codex":
                    return ok, out
            except Exception as exc:
                if runner == "codex":
                    return False, f"Codex CLI 调用失败: {exc}"
        elif runner == "codex":
            return False, "未在本机 PATH 中找到 `codex` 命令，请先安装并登录 Codex CLI"

    # 3. Claude Code CLI
    claude_bin = shutil.which("claude")
    if runner in ("auto", "claude"):
        if claude_bin:
            try:
                ok, out = _run_cli_subprocess(
                    [claude_bin, "-p", full_prompt, "--output-format", "text"],
                    workspace,
                )
                if ok or runner == "claude":
                    return ok, out
            except Exception as exc:
                if runner == "claude":
                    return False, f"Claude Code CLI 调用失败: {exc}"
        elif runner == "claude":
            return False, "未在本机 PATH 中找到 `claude` 命令"

    # 4. Volcengine veCLI
    vecli_bin = shutil.which("vecli")
    if runner in ("auto", "vecli"):
        if vecli_bin:
            try:
                ok, out = _run_cli_subprocess([vecli_bin, "-p", full_prompt], workspace)
                if ok or runner == "vecli":
                    return ok, out
            except Exception as exc:
                if runner == "vecli":
                    return False, f"veCLI 调用失败: {exc}"
        elif runner == "vecli":
            return False, "未在本机 PATH 中找到 `vecli` 命令"

    # 5. Local BYOA OpenAI-compatible env
    if runner in ("auto", "openai_env") and os.environ.get("BYOA_LLM_API_KEY"):
        try:
            ans = _call_openai_env(sys_prompt, task_text)
            if ans:
                return True, ans
        except Exception as exc:
            if runner == "openai_env":
                return False, str(exc)

    # 6. Local Ollama
    if runner in ("auto", "ollama"):
        try:
            ans = _call_ollama(ollama_model, sys_prompt, task_text)
            if ans:
                return True, ans
        except Exception as exc:
            if runner == "ollama":
                return False, f"Ollama 调用失败: {exc}"

    # 7. Built-in safe local workspace inspect fallback
    ws_info = "未指定本机目录"
    if workspace and os.path.isdir(workspace):
        try:
            entries = sorted(os.listdir(workspace))[:12]
            ws_info = f"目录 {workspace}（前 {len(entries)} 项）：{', '.join(entries) if entries else '空目录'}"
        except Exception as exc:
            ws_info = f"目录读取异常：{exc}"

    out = (
        f"[{alias}已上岗 · 本机算力节点 {device_name}]\n"
        f"已收到跨端任务：「{task_text}」\n"
        f"• 执行环境：{platform.system()} {platform.release()} · 权限模式 {disp.get('permission_mode', 'safe')}\n"
        f"• 本机工作区状态：{ws_info}\n"
        f"• 下一步说明：当前节点以内置轻量执行器完成受理回执；如需让本机直接跑大模型或 CLI，请先执行 `--detect` 查看本机可用引擎（支持 codex / claude / vecli / ollama / openai_env / cmd）。"
    )
    return True, out


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentOffice Core BYOA 本机算力连接器")
    parser.add_argument("--detect", action="store_true", help="仅检测本机可用的 CLI / Ollama / 环境变量引擎并退出")
    parser.add_argument("--server", default="", help="工作台地址，例如 http://127.0.0.1:3100 或 https://你的域名")
    parser.add_argument("--token", default="", help="你的个人 MCP 密钥或带 byoa 权限的子钥匙")
    parser.add_argument("--device-id", default="", help="本机英文代号，如 home-macmini")
    parser.add_argument("--name", default="", help="显示名称，如 家里MacMini")
    parser.add_argument("--workspace", default=os.getcwd(), help="允许本机协作的工作目录")
    parser.add_argument(
        "--runner",
        default="auto",
        choices=["auto", "codex", "claude", "vecli", "ollama", "openai_env", "cmd", "builtin"],
    )
    parser.add_argument("--ollama-model", default="qwen2.5:7b")
    parser.add_argument("--interval", type=int, default=8, help="轮询间隔秒数")
    parser.add_argument("--once", action="store_true", help="注册心跳并拉取执行一次后退出（适合测试）")
    args = parser.parse_args()

    det = detect_local_runners(args.ollama_model)
    if args.detect:
        print(json.dumps(det, ensure_ascii=False, indent=2))
        return 0

    if not args.server or not args.token or not args.device_id:
        parser.error("运行节点时必须提供 --server、--token 与 --device-id（或使用 --detect 做本机体检）")

    caps = list(det.get("clis") or [])
    if det.get("ollama_online"):
        caps.append("ollama")
    if det.get("openai_env_ready"):
        caps.append("openai_env")
    if det.get("custom_cmd_ready"):
        caps.append("cmd")
    caps.append("builtin")

    os_info = f"{platform.system()} {platform.release()}"
    dname = args.name or args.device_id
    st, reg = _api(
        args.server,
        args.token,
        "/api/byoa/register",
        {
            "device_id": args.device_id,
            "device_name": dname,
            "os_info": os_info,
            "workspace_path": args.workspace,
            "runner_mode": args.runner,
            "capabilities": caps,
        },
    )
    if st != 200 or not reg.get("ok"):
        print(f"注册 BYOA 节点失败 ({st}): {reg}", file=sys.stderr)
        return 1
    print(f"✅ BYOA 节点已上线：{dname} ({args.device_id}) -> {args.server} [caps={','.join(caps)}]", flush=True)

    while True:
        st_p, job = _api(
            args.server,
            args.token,
            "/api/byoa/poll",
            {
                "device_id": args.device_id,
                "device_name": dname,
                "os_info": os_info,
                "workspace_path": args.workspace,
                "runner_mode": args.runner,
                "capabilities": caps,
            },
        )
        if st_p == 200 and job.get("has_job"):
            did = job["dispatch"]["id"]
            print(f"⚡ 接到任务 {did}: {job['dispatch']['task_text'][:60]}", flush=True)
            ok, out_txt = execute_local_job(
                job,
                runner=args.runner,
                device_name=dname,
                workspace=args.workspace,
                ollama_model=args.ollama_model,
            )
            _api(
                args.server,
                args.token,
                "/api/byoa/complete",
                {
                    "dispatch_id": did,
                    "device_id": args.device_id,
                    "ok": ok,
                    "output_text": out_txt,
                    "error_text": "" if ok else out_txt,
                },
            )
            print(f"✓ 已回传结果给工作台 ({did}, ok={ok})", flush=True)
        if args.once:
            break
        time.sleep(max(3, args.interval))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
