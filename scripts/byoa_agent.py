#!/usr/bin/env python3
"""BYOA Local Compute Node Pull-Worker (runs on Mac mini / Windows / Linux without opening public ports)."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request


def _api(base_url: str, token: str, path: str, payload: dict) -> tuple[int, dict]:
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token}",
            "User-Agent": "AgentOffice-BYOA-Agent/2.6",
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


def execute_local_job(job_payload: dict, *, runner: str, device_name: str, workspace: str, ollama_model: str) -> tuple[bool, str]:
    disp = job_payload.get("dispatch") or {}
    emp = job_payload.get("employee") or {}
    task_text = str(disp.get("task_text") or "").strip()
    alias = emp.get("alias") or disp.get("agent_alias") or "阿台"
    real_name = emp.get("real_name") or ""
    mems = "\n".join(f"- {m.get('title')}: {m.get('plain_rule')}" for m in (emp.get("memories") or []))
    sys_prompt = (
        f"你是运行在本机算力节点「{device_name}」上的「{alias}（{real_name}）」· {emp.get('title','')}\n"
        f"工作职责：{emp.get('duties','')}\n红线：{emp.get('red_lines','')}\n记忆：\n{mems}"
    )

    # 1. Custom CLI agent runner via BYOA_AGENT_CMD
    custom_cmd = os.environ.get("BYOA_AGENT_CMD", "").strip()
    if runner in ("auto", "cmd") and custom_cmd:
        try:
            proc = subprocess.run(
                [custom_cmd, task_text],
                cwd=workspace if workspace and os.path.isdir(workspace) else None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0 and out:
                return True, out
            return False, out or f"本地命令返回错误码 {proc.returncode}"
        except Exception as exc:
            if runner == "cmd":
                return False, str(exc)

    # 2. Local BYOA OpenAI-compatible env
    if runner in ("auto", "openai_env") and os.environ.get("BYOA_LLM_API_KEY"):
        try:
            ans = _call_openai_env(sys_prompt, task_text)
            if ans:
                return True, ans
        except Exception as exc:
            if runner == "openai_env":
                return False, str(exc)

    # 3. Local Ollama
    if runner in ("auto", "ollama"):
        try:
            ans = _call_ollama(ollama_model, sys_prompt, task_text)
            if ans:
                return True, ans
        except Exception as exc:
            if runner == "ollama":
                return False, f"Ollama 调用失败: {exc}"

    # 4. Built-in safe local workspace inspect fallback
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
        f"• 下一步说明：当前节点以内置轻量执行器完成受理回执；如需让本机直接运行本地大模型或 AI CLI，启动时加上 `--runner ollama` 或配置 `BYOA_LLM_API_KEY` / `BYOA_AGENT_CMD` 即可。"
    )
    return True, out


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentOffice Core BYOA 本机算力连接器")
    parser.add_argument("--server", required=True, help="工作台地址，例如 http://127.0.0.1:3100 或 https://你的域名")
    parser.add_argument("--token", required=True, help="你的个人 MCP 密钥或带 byoa 权限的子钥匙")
    parser.add_argument("--device-id", required=True, help="本机英文代号，如 home-macmini")
    parser.add_argument("--name", default="", help="显示名称，如 家里MacMini")
    parser.add_argument("--workspace", default=os.getcwd(), help="允许本机协作的工作目录")
    parser.add_argument("--runner", default="auto", choices=["auto", "ollama", "openai_env", "cmd", "builtin"])
    parser.add_argument("--ollama-model", default="qwen2.5:7b")
    parser.add_argument("--interval", type=int, default=8, help="轮询间隔秒数")
    parser.add_argument("--once", action="store_true", help="注册心跳并拉取执行一次后退出（适合测试）")
    args = parser.parse_args()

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
        },
    )
    if st != 200 or not reg.get("ok"):
        print(f"注册 BYOA 节点失败 ({st}): {reg}", file=sys.stderr)
        return 1
    print(f"✅ BYOA 节点已上线：{dname} ({args.device_id}) -> {args.server}", flush=True)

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
